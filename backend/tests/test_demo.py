"""No-key demo mode: rule-based parser, typed notes, seed data, serving the built app."""

import importlib
import uuid

import pytest
from fastapi.testclient import TestClient

import app.db as db
import app.demo as demo
import app.domain as domain
import app.main as main

client = TestClient(main.app)


@pytest.fixture
def no_keys(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("STT_PROVIDER", "groq")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)


# ---------- parser ----------

def test_parse_pregnancy_note():
    result = demo.parse(demo.SAMPLE_NOTES[0])
    assert result["patient_name"] == "Sunita"
    assert "BP 140/90 (high)" in result["summary"]
    assert "Hb 9.5 (low)" in result["summary"]
    assert "7 months pregnant" in result["summary"]
    assert "Age 24" in result["summary"]
    assert "Warning signs: swelling" in result["summary"]
    assert "Medicines: iron tablets" in result["summary"]
    assert result["follow_up"].startswith("Agle hafte PHC")
    assert result["unclear"] == []


def test_parse_child_note_uses_child_name_and_number_words():
    result = demo.parse(demo.SAMPLE_NOTES[1])
    assert result["patient_name"] == "Aman"
    assert "Temperature 101°F" in result["summary"]
    assert "Warning signs: fever" in result["summary"]
    assert result["follow_up"].startswith("Kal phir se")


def test_parse_spoken_month_word():
    assert "7 months pregnant" in demo.parse("Sunita saat mahine ki garbhvati hai")["summary"]
    # "saath" (together) must not be read as "aath" (8)
    assert demo.parse("Sunita saath mahine se garbhvati")["summary"] == ["Sunita saath mahine se garbhvati"]


def test_parse_flags_impossible_numbers_instead_of_fixing_them():
    result = demo.parse("Rani BP 90/140, 14 mahine garbhvati, Hb 45")
    assert "BP 90/140" in " ".join(result["summary"])
    assert any("BP 90/140" in u for u in result["unclear"])
    assert any("14 months" in u for u in result["unclear"])
    assert any("Hb 45" in u for u in result["unclear"])


def test_parse_without_name_or_facts():
    result = demo.parse("aaj sab theek tha")
    assert result["patient_name"] is None
    assert result["summary"] == ["aaj sab theek tha"]
    assert result["follow_up"] is None
    assert result["unclear"] == ["Patient name not found in the note"]


# ---------- domain falls back to the parser without a key ----------

def test_process_without_llm_key_uses_rules(no_keys):
    assert domain.processed_by() == "rules"
    assert domain.process("Sunita BP 120/80", None)["summary"] == ["BP 120/80"]


def test_process_with_fake_llm_does_not_use_rules(fake_llm):
    assert domain.processed_by() == "llm"
    assert domain.process("Sunita BP 140/90", None)["patient_name"] == "Sunita"
    assert fake_llm["count"] == 1


# ---------- API ----------

def test_health_reports_demo_mode(no_keys):
    assert client.get("/health").json()["demo_mode"] is True


def test_samples():
    assert client.get("/samples").json() == demo.SAMPLE_NOTES


def test_text_entry_without_any_key(no_keys):
    entry_id = str(uuid.uuid4())
    res = client.post("/entries/text", json={"id": entry_id, "transcript": demo.SAMPLE_NOTES[2], "recorded_at": "2026-11-27T10:00:00Z"})
    assert res.status_code == 200, res.text
    entry = res.json()
    assert entry["result"]["patient_name"] == "Meena"
    assert entry["meta"]["processed_by"] == "rules"
    assert entry["meta"]["typed"] is True
    assert client.get(f"/entries/{entry_id}").json() == entry


def test_text_entry_is_idempotent(fake_llm):
    body = {"id": str(uuid.uuid4()), "transcript": "Sunita BP 140/90"}
    first = client.post("/entries/text", json=body).json()
    second = client.post("/entries/text", json=body).json()
    assert first == second
    assert fake_llm["count"] == 1
    assert first["meta"]["processed_by"] == "llm"


def test_text_entry_validation():
    assert client.post("/entries/text", json={"id": "nope", "transcript": "x"}).status_code == 400
    assert client.post("/entries/text", json={"id": str(uuid.uuid4()), "transcript": ""}).status_code == 422


def test_recording_without_stt_key_says_key_not_set(no_keys):
    res = client.post("/entries", files={"audio": ("clip.webm", b"abc", "audio/webm")}, data={"id": str(uuid.uuid4())})
    assert res.status_code == 500
    assert "not set" in res.json()["detail"]


def test_edit_in_demo_mode_reprocesses_with_rules(no_keys):
    entry = client.post("/entries/text", json={"id": str(uuid.uuid4()), "transcript": "Rani BP 120/80"}).json()
    res = client.patch(f"/entries/{entry['id']}", json={"transcript": "Rani BP 150/95"})
    assert "BP 150/95 (high)" in res.json()["result"]["summary"]


# ---------- seed data ----------

def test_seed_only_when_empty():
    assert demo.seed_if_empty() == len(demo.SEED_NOTES)
    assert demo.seed_if_empty() == 0
    entries = db.list_entries()
    assert len(entries) == len(demo.SEED_NOTES)
    assert all(e["meta"]["seed"] for e in entries)
    assert entries[0]["transcript"] == demo.SEED_NOTES[0]  # newest first


def test_startup_seeds_unless_disabled(monkeypatch):
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    with TestClient(main.app):
        assert db.list_entries() == []
    monkeypatch.delenv("SEED_DEMO_DATA")
    with TestClient(main.app):
        assert len(db.list_entries()) == len(demo.SEED_NOTES)


# ---------- one port: the API also serves the built frontend ----------

def test_serves_built_app_next_to_api(monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text("<h1>ASHA app</h1>")
    monkeypatch.setenv("STATIC_DIR", str(tmp_path))
    try:
        app_client = TestClient(importlib.reload(main).app)
        assert "ASHA app" in app_client.get("/").text
        assert app_client.get("/health").json()["ok"] is True
    finally:
        monkeypatch.delenv("STATIC_DIR")
        importlib.reload(main)
