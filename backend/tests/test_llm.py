"""LLM layer tests. No API keys needed: providers are faked."""

import groq
import httpx
import pytest

import app.llm as llm
from app.errors import LLMError


def test_complete_json_parses_object(fake_llm):
    assert llm.complete_json("sys", "hello")["patient_name"] == "Sunita"
    assert (fake_llm["system"], fake_llm["user"], fake_llm["effort"]) == ("sys", "hello", "low")


def test_bad_effort_rejected(fake_llm):
    with pytest.raises(ValueError):
        llm.complete_json("sys", "hi", effort="max")


def _llm_returning(monkeypatch, raw):
    monkeypatch.setitem(llm.PROVIDERS, "fake", lambda system, user, effort: raw)
    monkeypatch.setenv("LLM_PROVIDER", "fake")


def test_non_object_json_is_wrapped(monkeypatch):
    _llm_returning(monkeypatch, '["a", "b"]')
    assert llm.complete_json("sys", "hi") == {"result": ["a", "b"]}


def test_invalid_json_is_502(monkeypatch):
    _llm_returning(monkeypatch, "Sure! Here is your JSON:")
    with pytest.raises(LLMError) as e:
        llm.complete_json("sys", "hi")
    assert e.value.status == 502


def test_unknown_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "nope")
    with pytest.raises(LLMError, match="Unknown LLM_PROVIDER") as e:
        llm.complete_json("sys", "hi")
    assert e.value.status == 500


def test_missing_groq_key(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(LLMError, match="GROQ_API_KEY") as e:
        llm.complete_json("sys", "hi")
    assert e.value.status == 500


def test_groq_rate_limit_is_429(monkeypatch):
    request = httpx.Request("POST", "https://api.groq.com")
    error = groq.RateLimitError("slow down", response=httpx.Response(429, request=request), body=None)

    class FakeCompletions:
        def create(self, **kwargs):
            raise error

    class FakeClient:
        chat = type("Chat", (), {"completions": FakeCompletions()})()

    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(llm, "get_client", lambda key: FakeClient())
    with pytest.raises(LLMError) as e:
        llm.complete_json("sys", "hi")
    assert e.value.status == 429


# ---------- Groq request settings ----------

class _Recorder:
    """Fake Groq client that records the request and returns a canned completion."""

    def __init__(self, content='{"ok": true}', finish_reason="stop"):
        self.kwargs = None
        message = type("Msg", (), {"content": content})()
        self._resp = type("Resp", (), {"choices": [type("Choice", (), {"message": message, "finish_reason": finish_reason})()]})()
        self.chat = type("Chat", (), {"completions": self})()

    def create(self, **kwargs):
        self.kwargs = kwargs
        return self._resp


def _groq_with(monkeypatch, client, model=None):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test")
    if model:
        monkeypatch.setenv("GROQ_LLM_MODEL", model)
    else:
        monkeypatch.delenv("GROQ_LLM_MODEL", raising=False)
    monkeypatch.setattr(llm, "get_client", lambda key: client)


@pytest.mark.parametrize("effort", ["low", "high"])
def test_groq_settings_per_effort(monkeypatch, effort):
    client = _Recorder()
    _groq_with(monkeypatch, client)
    llm.complete_json("sys", "hi", effort=effort)
    assert client.kwargs["temperature"] == 0
    assert client.kwargs["reasoning_effort"] == effort
    assert client.kwargs["include_reasoning"] is False
    assert client.kwargs["max_completion_tokens"] == llm.MAX_TOKENS[effort]


def test_non_gpt_oss_model_gets_no_reasoning_effort(monkeypatch):
    client = _Recorder()
    _groq_with(monkeypatch, client, model="qwen/qwen3.8-27b")
    llm.complete_json("sys", "hi")
    assert "reasoning_effort" not in client.kwargs


def test_truncated_answer_is_502(monkeypatch):
    _groq_with(monkeypatch, _Recorder(content='{"ti', finish_reason="length"))
    with pytest.raises(LLMError, match="cut off") as e:
        llm.complete_json("sys", "hi")
    assert e.value.status == 502
