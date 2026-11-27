import pytest

import app.domain as domain
import app.llm as llm
import app.stt as stt


@pytest.fixture(autouse=True)
def temp_db(monkeypatch, tmp_path):
    """Every test gets its own empty SQLite file."""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))


@pytest.fixture(autouse=True)
def no_stt_fallback(monkeypatch):
    """No fallback unless a test asks for one, so a real key in the environment is never called."""
    monkeypatch.setenv("STT_FALLBACK", "")


@pytest.fixture
def fake_stt(monkeypatch):
    calls = {"count": 0}

    def fake(audio, filename, language, prompt):
        calls.update(audio=audio, filename=filename, language=language, prompt=prompt)
        calls["count"] += 1
        return "Sunita, 7 mahine garbhvati, BP 140/90", "fake-model", language or "hindi", calls.get("flag", [])

    monkeypatch.setitem(stt.PROVIDERS, "fake", fake)
    monkeypatch.setenv("STT_PROVIDER", "fake")
    return calls


@pytest.fixture
def fake_llm(monkeypatch):
    calls = {"count": 0}

    def fake(system, user, effort):
        calls.update(system=system, user=user, effort=effort)
        calls["count"] += 1
        return '{"patient_name": "Sunita", "summary": ["BP 140/90"], "unclear": []}'

    monkeypatch.setitem(llm.PROVIDERS, "fake", fake)
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    return calls


@pytest.fixture
def fake_domain(monkeypatch):
    """Fixed domain config so tests don't depend on whatever prompt is in domain.py."""
    monkeypatch.setattr(domain, "STT_PROMPT", "test words")
    monkeypatch.setattr(domain, "DEFAULT_LANGUAGE", None)
