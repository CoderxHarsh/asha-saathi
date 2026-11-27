"""Speech-to-text layer.

One function for the rest of the app: `transcribe(audio_bytes, filename, language, prompt, duration_ms)`.
The provider is picked by the STT_PROVIDER env var ("sarvam" or "groq"), with STT_FALLBACK
used when the primary can't take the clip (too long, rate limited, down, or no key).
Switching providers never touches the calling code.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, asdict, field

import httpx

from app.errors import STTError
from app.groq_api import get_client, groq_errors

log = logging.getLogger("uvicorn.error")

MAX_AUDIO_BYTES = 25 * 1024 * 1024  # Groq free tier upload limit; also our app-wide cap
SARVAM_URL = "https://api.sarvam.ai/speech-to-text"

# Defaults chosen by testing: Sarvam was clearly more accurate on Hindi/Hinglish
# (Whisper turned "saat mahine" into "saath mahine"); Groq takes what Sarvam can't.
DEFAULT_PROVIDER = "sarvam"
DEFAULT_FALLBACK = "groq"
# Longest clip each provider's API accepts, in seconds.
MAX_SECONDS = {"sarvam": 30}
# Primary errors worth retrying on the fallback: audio rejected (e.g. too long), rate limit, outage.
# Not 500: a misconfigured primary should be fixed, not silently hidden.
FALLBACK_ON = {400, 429, 502}

# Whisper reports the language as a lowercase English name; map the common Indian ones.
WHISPER_LANGUAGES = {
    "hindi": "hi", "english": "en", "kannada": "kn", "tamil": "ta", "telugu": "te",
    "marathi": "mr", "bengali": "bn", "gujarati": "gu", "malayalam": "ml",
    "punjabi": "pa", "urdu": "ur", "assamese": "as", "nepali": "ne",
}

# A Whisper segment is flagged for a human to check when any of these trip.
# Whisper's own fallback uses -1.0; we are stricter because this is medical data.
MIN_AVG_LOGPROB = -0.7      # model was unsure of the words
MAX_COMPRESSION_RATIO = 2.4  # repetitive text: a sign of hallucination
MAX_NO_SPEECH_PROB = 0.6     # probably silence/noise turned into made-up words


@dataclass
class Transcript:
    text: str
    provider: str
    model: str
    language: str | None  # ISO-639-1, e.g. "hi"
    latency_ms: int
    low_confidence: list[str] = field(default_factory=list)  # phrases a human should check
    fallback_from: str | None = None  # set when the primary provider couldn't be used

    def to_dict(self) -> dict:
        return asdict(self)


def normalize_language(value: str | None) -> str | None:
    """Turn "hindi", "hi-IN" or "hi" into "hi" so every provider reports the same format."""
    if not value:
        return None
    value = value.strip().lower()
    if value in WHISPER_LANGUAGES:
        return WHISPER_LANGUAGES[value]
    return value.split("-")[0]


def low_confidence_segments(segments: list[dict] | None) -> list[str]:
    """Phrases from Whisper's verbose_json segments that may be misheard or invented."""
    flagged = []
    for seg in segments or []:
        if (
            seg.get("avg_logprob", 0) < MIN_AVG_LOGPROB
            or seg.get("compression_ratio", 0) > MAX_COMPRESSION_RATIO
            or seg.get("no_speech_prob", 0) > MAX_NO_SPEECH_PROB
        ):
            if text := (seg.get("text") or "").strip():
                flagged.append(text)
    return flagged


# ---------- Providers ----------
# Each provider: (audio, filename, language, prompt) -> (text, model, detected_language, low_confidence)

def _groq(audio: bytes, filename: str, language: str | None, prompt: str | None):
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise STTError("GROQ_API_KEY is not set", status=500)

    model = os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo")
    kwargs = {
        "file": (filename, audio),
        "model": model,
        "response_format": "verbose_json",  # includes detected language + per-segment confidence
        "temperature": 0.0,
    }
    if language:
        kwargs["language"] = normalize_language(language)
    if prompt:
        kwargs["prompt"] = prompt

    with groq_errors(STTError, "transcription"):
        result = get_client(api_key).audio.transcriptions.create(**kwargs)

    detected = getattr(result, "language", None) or language
    flagged = low_confidence_segments(getattr(result, "segments", None))
    return result.text.strip(), model, detected, flagged


def _sarvam(audio: bytes, filename: str, language: str | None, prompt: str | None):
    api_key = os.getenv("SARVAM_API_KEY")
    if not api_key:
        raise STTError("SARVAM_API_KEY is not set", status=500)

    model = os.getenv("SARVAM_STT_MODEL", "saaras:v3")
    # translit = romanized Hinglish ("Sunita saat mahine ki garbhavati hai"); see .env.example for others.
    data = {"model": model, "mode": os.getenv("SARVAM_MODE", "translit")}
    # Sarvam wants BCP-47 ("hi-IN"). Leave it out to auto-detect.
    if language:
        data["language_code"] = language if "-" in language else f"{language}-IN"

    try:
        resp = httpx.post(
            SARVAM_URL,
            headers={"api-subscription-key": api_key},
            data=data,
            files={"file": (filename, audio)},
            timeout=60,
        )
    except httpx.HTTPError as e:
        raise STTError(f"Could not reach Sarvam: {e}", status=502) from e

    if resp.status_code != 200:
        if resp.status_code == 429:
            status = 429
        elif resp.status_code in (401, 403):
            status = 500
        elif resp.status_code < 500:
            status = 400  # common cause: REST endpoint only accepts clips up to 30 seconds
        else:
            status = 502
        raise STTError(f"Sarvam returned {resp.status_code}: {resp.text[:300]}", status=status)

    try:
        body = resp.json()
    except ValueError as e:
        raise STTError("Sarvam returned a response that is not JSON", status=502) from e

    # Sarvam's REST API gives no confidence scores, so nothing is flagged.
    return body.get("transcript", "").strip(), model, body.get("language_code") or language, []


PROVIDERS = {"groq": _groq, "sarvam": _sarvam}
API_KEYS = {"groq": "GROQ_API_KEY", "sarvam": "SARVAM_API_KEY"}


# ---------- Public API ----------

def _has_key(name: str) -> bool:
    key_var = API_KEYS.get(name)
    return bool(key_var and os.getenv(key_var))


def _provider_names() -> tuple[str, str | None]:
    primary = os.getenv("STT_PROVIDER", DEFAULT_PROVIDER).lower()
    fallback = os.getenv("STT_FALLBACK", DEFAULT_FALLBACK).lower()
    return primary, (fallback if fallback and fallback != primary else None)


def provider_status() -> dict:
    """Which providers are active and whether their API keys are set (for /health)."""
    primary, fallback = _provider_names()
    status = {"provider": primary, "key_configured": _has_key(primary)}
    if fallback:
        status.update(fallback=fallback, fallback_key_configured=_has_key(fallback))
    return status


def _plan(primary: str, fallback: str | None, duration_ms: int | None) -> list[str]:
    """Providers to try, in order."""
    if not fallback or not _has_key(fallback):
        return [primary]
    if not _has_key(primary):
        log.warning("STT: %s has no API key, using %s", primary, fallback)
        return [fallback]
    limit = MAX_SECONDS.get(primary)
    if limit and duration_ms and duration_ms > limit * 1000:
        return [fallback]  # known to be too long: don't waste a request
    return [primary, fallback]


def transcribe(
    audio: bytes,
    filename: str = "audio.webm",
    language: str | None = None,
    prompt: str | None = None,
    duration_ms: int | None = None,
) -> Transcript:
    """Turn audio bytes into text using STT_PROVIDER, or STT_FALLBACK when the primary can't.

    filename matters: providers use its extension to detect the format
    (browser MediaRecorder gives .webm, Safari gives .mp4).
    language is optional, e.g. "hi" or "hi-IN"; leave it None to auto-detect.
    prompt is a list of domain words that helps spelling (Groq only).
    duration_ms, if the caller knows it, lets clips that are too long for the primary skip it.
    """
    if not audio:
        raise STTError("Empty audio")
    if len(audio) > MAX_AUDIO_BYTES:
        raise STTError("Audio is larger than 25 MB", status=413)

    primary, fallback = _provider_names()
    for var, name in (("STT_PROVIDER", primary), ("STT_FALLBACK", fallback)):
        if name and name not in PROVIDERS:
            raise STTError(f"Unknown {var} '{name}'. Use one of: {', '.join(PROVIDERS)}", status=500)

    plan = _plan(primary, fallback, duration_ms)
    start = time.perf_counter()  # includes a failed primary attempt: that's what the user waits for
    for i, name in enumerate(plan):
        try:
            text, model, detected, flagged = PROVIDERS[name](audio, filename, language, prompt)
        except STTError as e:
            if i + 1 < len(plan) and e.status in FALLBACK_ON:
                log.warning("STT: %s failed (%s), trying %s", name, e, plan[i + 1])
                continue
            raise
        return Transcript(
            text=text,
            provider=name,
            model=model,
            language=normalize_language(detected),
            latency_ms=int((time.perf_counter() - start) * 1000),
            low_confidence=flagged,
            fallback_from=primary if name != primary else None,
        )
