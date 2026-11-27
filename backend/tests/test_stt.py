"""STT layer tests. No API keys needed: providers are faked."""

import groq
import httpx
import pytest

import app.stt as stt
from app.errors import STTError


def test_transcribe_returns_transcript(fake_stt):
    r = stt.transcribe(b"abc", filename="clip.webm", language="hi", prompt="ASHA")
    assert r.text.startswith("Sunita")
    assert r.provider == "fake"
    assert r.language == "hi"
    assert r.latency_ms >= 0
    assert fake_stt["filename"] == "clip.webm"
    assert fake_stt["prompt"] == "ASHA"


def test_low_confidence_passed_through(fake_stt):
    fake_stt["flag"] = ["BP 14/90"]
    assert stt.transcribe(b"abc").low_confidence == ["BP 14/90"]


@pytest.mark.parametrize(
    "segment, flagged",
    [
        ({"text": " ok ", "avg_logprob": -0.2, "compression_ratio": 1.1, "no_speech_prob": 0.01}, False),
        ({"text": " unsure ", "avg_logprob": -0.9, "compression_ratio": 1.1, "no_speech_prob": 0.01}, True),
        ({"text": " repeat ", "avg_logprob": -0.2, "compression_ratio": 3.0, "no_speech_prob": 0.01}, True),
        ({"text": " noise ", "avg_logprob": -0.2, "compression_ratio": 1.1, "no_speech_prob": 0.9}, True),
    ],
)
def test_low_confidence_segments(segment, flagged):
    assert stt.low_confidence_segments([segment]) == ([segment["text"].strip()] if flagged else [])


def test_low_confidence_segments_handles_missing():
    assert stt.low_confidence_segments(None) == []


def test_detected_language_is_normalized(fake_stt):
    assert stt.transcribe(b"abc").language == "hi"  # provider said "hindi"


@pytest.mark.parametrize(
    "raw, expected",
    [("hindi", "hi"), ("Kannada", "kn"), ("hi-IN", "hi"), ("kn", "kn"), (None, None), ("", None)],
)
def test_normalize_language(raw, expected):
    assert stt.normalize_language(raw) == expected


def test_empty_audio_rejected(fake_stt):
    with pytest.raises(STTError) as e:
        stt.transcribe(b"")
    assert e.value.status == 400


def test_oversized_audio_rejected(fake_stt, monkeypatch):
    monkeypatch.setattr(stt, "MAX_AUDIO_BYTES", 2)
    with pytest.raises(STTError) as e:
        stt.transcribe(b"abc")
    assert e.value.status == 413


def test_unknown_provider(monkeypatch):
    monkeypatch.setenv("STT_PROVIDER", "nope")
    with pytest.raises(STTError, match="Unknown STT_PROVIDER") as e:
        stt.transcribe(b"abc")
    assert e.value.status == 500


def test_missing_groq_key(monkeypatch):
    monkeypatch.setenv("STT_PROVIDER", "groq")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(STTError, match="GROQ_API_KEY") as e:
        stt.transcribe(b"abc")
    assert e.value.status == 500


# ---------- Groq error mapping (shared with the LLM layer via groq_api) ----------

def _groq_raising(monkeypatch, error):
    class FakeTranscriptions:
        def create(self, **kwargs):
            raise error

    class FakeClient:
        audio = type("Audio", (), {"transcriptions": FakeTranscriptions()})()

    monkeypatch.setenv("STT_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(stt, "get_client", lambda key: FakeClient())


def _groq_status_error(cls, code):
    request = httpx.Request("POST", "https://api.groq.com")
    return cls("boom", response=httpx.Response(code, request=request), body=None)


@pytest.mark.parametrize(
    "make_error, expected",
    [
        (lambda: _groq_status_error(groq.RateLimitError, 429), 429),
        (lambda: _groq_status_error(groq.AuthenticationError, 401), 500),
        (lambda: _groq_status_error(groq.BadRequestError, 400), 400),
        (lambda: _groq_status_error(groq.InternalServerError, 503), 502),
        (lambda: groq.APIConnectionError(request=httpx.Request("POST", "https://api.groq.com")), 502),
    ],
)
def test_groq_errors_map_to_status(monkeypatch, make_error, expected):
    _groq_raising(monkeypatch, make_error())
    with pytest.raises(STTError) as e:
        stt.transcribe(b"abc")
    assert e.value.status == expected


# ---------- Sarvam error mapping ----------

def _sarvam_returning(monkeypatch, response):
    monkeypatch.setenv("STT_PROVIDER", "sarvam")
    monkeypatch.setenv("SARVAM_API_KEY", "test")
    monkeypatch.setattr(stt.httpx, "post", lambda *a, **kw: response)


@pytest.mark.parametrize("code, expected", [(429, 429), (403, 500), (400, 400), (500, 502)])
def test_sarvam_errors_map_to_status(monkeypatch, code, expected):
    _sarvam_returning(monkeypatch, httpx.Response(code, text="nope"))
    with pytest.raises(STTError) as e:
        stt.transcribe(b"abc")
    assert e.value.status == expected


def test_sarvam_non_json_is_502(monkeypatch):
    _sarvam_returning(monkeypatch, httpx.Response(200, text="<html>gateway</html>"))
    with pytest.raises(STTError, match="not JSON") as e:
        stt.transcribe(b"abc")
    assert e.value.status == 502


def test_sarvam_success_normalizes_language(monkeypatch):
    _sarvam_returning(
        monkeypatch, httpx.Response(200, json={"transcript": " Sunita ", "language_code": "hi-IN"})
    )
    r = stt.transcribe(b"abc")
    assert (r.text, r.language) == ("Sunita", "hi")


# ---------- Fallback (Sarvam primary, Groq fallback) ----------

@pytest.fixture
def two_providers(monkeypatch):
    """A fake primary and fallback, both with keys. Set calls["fail"] to an error to make primary fail."""
    calls = []

    def make(name):
        def provider(audio, filename, language, prompt):
            calls.append(name)
            if name == "primary" and "fail" in state:
                raise state["fail"]
            return f"from {name}", f"{name}-model", "hi", []
        return provider

    state = {}
    for name in ("primary", "backup"):
        monkeypatch.setitem(stt.PROVIDERS, name, make(name))
        monkeypatch.setitem(stt.API_KEYS, name, f"{name.upper()}_KEY")
        monkeypatch.setenv(f"{name.upper()}_KEY", "x")
    monkeypatch.setenv("STT_PROVIDER", "primary")
    monkeypatch.setenv("STT_FALLBACK", "backup")
    monkeypatch.setitem(stt.MAX_SECONDS, "primary", 30)
    return calls, state


def test_primary_used_when_it_works(two_providers):
    calls, _ = two_providers
    r = stt.transcribe(b"abc")
    assert (r.provider, r.fallback_from, calls) == ("primary", None, ["primary"])


@pytest.mark.parametrize("status", [400, 429, 502])
def test_falls_back_on_rejected_or_unavailable(two_providers, status):
    calls, state = two_providers
    state["fail"] = STTError("nope", status=status)
    r = stt.transcribe(b"abc")
    assert (r.text, r.provider, r.fallback_from) == ("from backup", "backup", "primary")
    assert calls == ["primary", "backup"]


def test_no_fallback_on_misconfiguration(two_providers):
    _, state = two_providers
    state["fail"] = STTError("bad key", status=500)
    with pytest.raises(STTError, match="bad key"):
        stt.transcribe(b"abc")


def test_too_long_skips_primary(two_providers):
    calls, _ = two_providers
    r = stt.transcribe(b"abc", duration_ms=45_000)
    assert (r.provider, calls) == ("backup", ["backup"])
    stt.transcribe(b"abc", duration_ms=20_000)
    assert calls[-1] == "primary"


def test_primary_without_key_uses_fallback(two_providers, monkeypatch):
    calls, _ = two_providers
    monkeypatch.delenv("PRIMARY_KEY")
    assert stt.transcribe(b"abc").provider == "backup"
    assert calls == ["backup"]


def test_fallback_without_key_is_not_tried(two_providers, monkeypatch):
    calls, state = two_providers
    monkeypatch.delenv("BACKUP_KEY")
    state["fail"] = STTError("too long", status=400)
    with pytest.raises(STTError, match="too long"):
        stt.transcribe(b"abc", duration_ms=45_000)
    assert calls == ["primary"]


def test_unknown_fallback_is_500(monkeypatch, fake_stt):
    monkeypatch.setenv("STT_FALLBACK", "nope")
    with pytest.raises(STTError, match="Unknown STT_FALLBACK") as e:
        stt.transcribe(b"abc")
    assert e.value.status == 500


def test_status_reports_fallback(two_providers):
    assert stt.provider_status() == {
        "provider": "primary", "key_configured": True, "fallback": "backup", "fallback_key_configured": True,
    }
