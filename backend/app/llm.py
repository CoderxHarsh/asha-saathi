"""LLM layer.

One function for the rest of the app: `complete_json(system, user, effort) -> dict`.
The provider is picked by the LLM_PROVIDER env var, same pattern as STT_PROVIDER.
"""

from __future__ import annotations

import json
import os

from app.errors import LLMError
from app.groq_api import get_client, groq_errors

# "low" is the fast default; "high" is for Recheck, where accuracy beats speed.
EFFORTS = ("low", "high")
# Reasoning tokens count towards the cap, so "high" needs more room.
MAX_TOKENS = {"low": 1500, "high": 4000}


# ---------- Providers ----------
# Each provider: (system, user, effort) -> raw JSON string from the model

def _groq(system: str, user: str, effort: str) -> str:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise LLMError("GROQ_API_KEY is not set", status=500)

    model = os.getenv("GROQ_LLM_MODEL", "openai/gpt-oss-120b")
    kwargs = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0,
        "max_completion_tokens": MAX_TOKENS[effort],
    }
    # Only gpt-oss models take low/high reasoning effort.
    if model.startswith("openai/gpt-oss"):
        kwargs.update(reasoning_effort=effort, include_reasoning=False)

    with groq_errors(LLMError, "LLM call"):
        resp = get_client(api_key).chat.completions.create(**kwargs)

    choice = resp.choices[0]
    if choice.finish_reason == "length":
        raise LLMError("LLM answer was cut off (token limit)", status=502)
    return choice.message.content or ""


PROVIDERS = {"groq": _groq}
API_KEYS = {"groq": "GROQ_API_KEY"}


# ---------- Public API ----------

def provider_status() -> dict:
    name = os.getenv("LLM_PROVIDER", "groq").lower()
    key_var = API_KEYS.get(name)
    return {"provider": name, "key_configured": bool(key_var and os.getenv(key_var))}


def has_key() -> bool:
    """False only when the chosen provider needs an API key and it isn't set (the no-key demo mode).

    A provider without an entry in API_KEYS (e.g. a test fake) counts as ready, and so does an
    unknown name, so complete_json() still reports the misconfiguration instead of hiding it.
    """
    key_var = API_KEYS.get(os.getenv("LLM_PROVIDER", "groq").lower())
    return key_var is None or bool(os.getenv(key_var))


def complete_json(system: str, user: str, effort: str = "low") -> dict:
    """Ask the LLM for a JSON object. The system prompt must describe the fields and mention JSON.

    effort: "low" (fast, default) or "high" (thinks longer, for rechecking).
    """
    if effort not in EFFORTS:
        raise ValueError(f"effort must be one of {EFFORTS}")
    name = os.getenv("LLM_PROVIDER", "groq").lower()
    provider = PROVIDERS.get(name)
    if provider is None:
        raise LLMError(f"Unknown LLM_PROVIDER '{name}'. Use one of: {', '.join(PROVIDERS)}", status=500)

    raw = provider(system, user, effort)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise LLMError("LLM returned invalid JSON", status=502) from e
    # The frontend renders objects; wrap anything else so it still shows up.
    return data if isinstance(data, dict) else {"result": data}
