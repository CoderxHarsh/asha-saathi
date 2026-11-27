"""HTTP API tests. No API keys needed: providers are faked, DB is a temp file."""

import json
import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

import app.db as db
import app.stt as stt
from app.main import app

client = TestClient(app)
AUDIO = {"audio": ("clip.webm", b"abc", "audio/webm")}


def _create(entry_id=None, **data):
    entry_id = entry_id or str(uuid.uuid4())
    return client.post("/entries", files=AUDIO, data={"id": entry_id, **data})


def _events(res):
    """POST /entries streams newline-delimited JSON events."""
    assert res.status_code == 200, res.text
    return [json.loads(line) for line in res.text.splitlines() if line]


def _created(res):
    """The saved entry from a POST /entries stream (always the last event)."""
    last = _events(res)[-1]
    assert last["type"] == "entry", last
    return last["entry"]


@pytest.fixture
def fakes(fake_stt, fake_llm, fake_domain):
    return {"stt": fake_stt, "llm": fake_llm}


# ---------- /transcribe and /process ----------

def test_transcribe(fakes):
    res = client.post("/transcribe", files=AUDIO, data={"language": "hi"})
    assert res.status_code == 200
    assert res.json()["text"].startswith("Sunita")
    assert fakes["stt"]["prompt"] == "test words"  # domain.STT_PROMPT is passed through


def test_transcribe_missing_key_is_500(monkeypatch):
    monkeypatch.setenv("STT_PROVIDER", "groq")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    res = client.post("/transcribe", files=AUDIO)
    assert res.status_code == 500
    assert "GROQ_API_KEY" in res.json()["detail"]


def test_transcribe_oversized_is_413(fakes, monkeypatch):
    monkeypatch.setattr(stt, "MAX_AUDIO_BYTES", 2)
    res = client.post("/transcribe", files={"audio": ("clip.webm", b"abcdef", "audio/webm")})
    assert res.status_code == 413


def test_process(fakes):
    res = client.post("/process", json={"transcript": "Sunita BP 140/90"})
    assert res.status_code == 200
    assert res.json()["result"]["patient_name"] == "Sunita"


def test_process_empty_transcript_is_422(fakes):
    assert client.post("/process", json={"transcript": ""}).status_code == 422


# ---------- /entries ----------

def test_create_entry_streams_transcript_then_entry(fakes):
    fakes["stt"]["flag"] = ["BP 140/90"]
    events = _events(_create(recorded_at="2026-11-13T10:00:00Z"))
    assert [e["type"] for e in events] == ["transcript", "entry"]
    assert events[0]["transcript"].startswith("Sunita")
    assert events[0]["low_confidence"] == ["BP 140/90"]

    entry = events[1]["entry"]
    assert entry["result"]["patient_name"] == "Sunita"
    assert entry["language"] == "hi"
    assert entry["recorded_at"] == "2026-11-13T10:00:00Z"
    assert entry["meta"]["low_confidence"] == ["BP 140/90"]
    assert entry["meta"]["rechecked"] is False
    assert entry["meta"]["stt_provider"] == "fake"
    assert entry["meta"]["stt_fallback_from"] is None
    assert set(entry["meta"]["timings"]) == {"stt_ms", "llm_ms", "total_ms"}
    assert fakes["llm"]["effort"] == "low"
    assert client.get(f"/entries/{entry['id']}").json() == entry


def test_create_entry_is_idempotent(fakes):
    entry_id = str(uuid.uuid4())
    first = _created(_create(entry_id))
    second = _created(_create(entry_id))
    assert first == second
    assert fakes["stt"]["count"] == 1  # retry did not transcribe again
    assert fakes["llm"]["count"] == 1
    assert len(client.get("/entries").json()) == 1


def test_create_entry_rejects_bad_id(fakes):
    res = _create("not-a-uuid")
    assert res.status_code == 400
    assert fakes["stt"]["count"] == 0


def test_stt_failure_is_a_normal_error_response(fakes, monkeypatch):
    monkeypatch.setenv("STT_PROVIDER", "nope")
    res = _create()
    assert res.status_code == 500
    assert "STT_PROVIDER" in res.json()["detail"]


def test_llm_failure_streams_error_and_saves_nothing(fakes, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "nope")
    events = _events(_create())
    assert [e["type"] for e in events] == ["transcript", "error"]
    assert events[1]["status"] == 500
    assert client.get("/entries").json() == []


def test_list_entries_newest_first(fakes):
    _create(recorded_at="2026-11-13T09:00:00Z")
    _create(recorded_at="2026-11-13T11:00:00Z")
    times = [e["recorded_at"] for e in client.get("/entries").json()]
    assert times == ["2026-11-13T11:00:00Z", "2026-11-13T09:00:00Z"]


def test_update_entry_reprocesses(fakes):
    fakes["stt"]["flag"] = ["BP 140/90"]
    entry = _created(_create())
    res = client.patch(f"/entries/{entry['id']}", json={"transcript": "Rani, BP 120/80"})
    assert res.status_code == 200
    assert res.json()["transcript"] == "Rani, BP 120/80"
    assert fakes["llm"]["user"] == "Rani, BP 120/80"
    assert fakes["llm"]["effort"] == "low"
    saved = client.get(f"/entries/{entry['id']}").json()
    assert saved["transcript"] == "Rani, BP 120/80"
    assert saved["meta"]["low_confidence"] == []  # a human checked the words


def test_recheck_uses_high_effort(fakes):
    entry = _created(_create())
    res = client.post(f"/entries/{entry['id']}/recheck")
    assert res.status_code == 200
    assert fakes["llm"]["effort"] == "high"
    assert fakes["llm"]["count"] == 2
    assert res.json()["meta"]["rechecked"] is True
    assert client.post(f"/entries/{uuid.uuid4()}/recheck").status_code == 404


def test_delete_entry(fakes):
    entry = _created(_create())
    assert client.delete(f"/entries/{entry['id']}").status_code == 200
    assert client.get(f"/entries/{entry['id']}").status_code == 404
    assert client.delete(f"/entries/{entry['id']}").status_code == 404


def test_unknown_entry_is_404(fakes):
    assert client.get(f"/entries/{uuid.uuid4()}").status_code == 404
    assert client.patch(f"/entries/{uuid.uuid4()}", json={"transcript": "x"}).status_code == 404


def test_old_database_gets_meta_column(fakes, monkeypatch, tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE entries (id TEXT PRIMARY KEY, transcript TEXT NOT NULL, result TEXT NOT NULL,"
            " language TEXT, recorded_at TEXT, created_at TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO entries VALUES ('old', 'hi', '{}', 'en', NULL, '2026-01-01')")
    conn.close()
    monkeypatch.setenv("DB_PATH", str(path))
    assert db.get("old")["meta"] == {}
    assert _create().status_code == 200


# ---------- /health ----------

def test_health_reports_providers_and_keys(monkeypatch):
    monkeypatch.setenv("STT_PROVIDER", "groq")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert client.get("/health").json() == {
        "ok": True,
        "stt": {"provider": "groq", "key_configured": False},
        "llm": {"provider": "groq", "key_configured": False},
        "demo_mode": True,
    }
    monkeypatch.setenv("GROQ_API_KEY", "x")
    assert client.get("/health").json()["llm"]["key_configured"] is True
