# Voice backend

Audio in → transcript (Sarvam, Groq Whisper fallback) → LLM result (Groq) → saved. Providers are switched with env vars;
everything problem-specific lives in `app/domain.py`.

## Setup and run

```bash
cd backend
uv sync
cp .env.example .env      # paste GROQ_API_KEY from console.groq.com
uv run uvicorn app.main:app --reload
```

## Files

| File | Job |
|---|---|
| `app/domain.py` | **Edit this for a new problem**: prompts, default language, `process()` |
| `app/main.py` | HTTP endpoints |
| `app/stt.py` | Speech-to-text, provider by `STT_PROVIDER` (groq, sarvam); flags low-confidence phrases |
| `app/llm.py` | LLM returning JSON, provider by `LLM_PROVIDER` (groq); effort low (default) / high (Recheck) |
| `app/db.py` | SQLite storage (`DB_PATH`, default `data/app.db`) |
| `app/groq_api.py` | Shared Groq client + error mapping |
| `app/errors.py` | `AppError` with an HTTP status |

## Endpoints

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/health` | | providers and whether their keys are set |
| POST | `/entries` | multipart: `audio`, `id` (UUID), optional `recorded_at`, `language`, `duration_ms` | **Main call.** Streams NDJSON: `{"type":"transcript",...}` as soon as STT is done, then `{"type":"entry","entry":{...}}` (or `{"type":"error","status":...}`). Same `id` again returns the saved entry without reprocessing. |
| GET | `/entries` | | all entries, newest first |
| GET | `/entries/{id}` | | one entry |
| PATCH | `/entries/{id}` | JSON `{"transcript": "..."}` | entry with re-processed result (clears low-confidence flags: a human checked it) |
| POST | `/entries/{id}/recheck` | | entry re-processed with the LLM reasoning harder (slower, more careful) |
| DELETE | `/entries/{id}` | | `{"ok": true}` |
| POST | `/transcribe` | multipart: `audio`, optional `language` | transcript only, nothing saved |
| POST | `/process` | JSON `{"transcript": "..."}` | `{"result": {...}}`, nothing saved. Handy for testing prompts. |

An entry looks like:

```json
{"id": "2ac8…", "transcript": "Patient Sunita, 7 months pregnant…",
 "result": {"title": "…", "summary": "…", "key_points": ["…"], "action_items": ["…"], "language": "English", "unclear": []},
 "language": "en", "recorded_at": "2026-11-13T10:00:00Z", "created_at": "2026-11-13T09:10:18+00:00",
 "meta": {"timings": {"stt_ms": 900, "llm_ms": 600, "total_ms": 1500}, "low_confidence": [], "stt_model": "whisper-large-v3-turbo", "rechecked": false}}
```

Quick terminal tests:

```bash
curl -X POST localhost:8000/transcribe -F audio=@samples/clip1.m4a
curl -X POST localhost:8000/process -H "content-type: application/json" -d '{"transcript": "Sunita BP 140/90"}'
```

## Errors

Errors come back as `{"detail": "..."}` with a status the frontend acts on:

| Status | Meaning | Frontend does |
|---|---|---|
| 400 | Bad input (empty/unusable audio, bad id, Sarvam clip > 30 s) | Marks failed, user can retry or discard |
| 404 | Entry not found | Shows the error |
| 413 | Audio over 25 MB | Marks failed |
| 422 | Request body missing fields | Shows the error |
| 429 | Provider rate limit | Keeps it queued, retries later |
| 500 | Server misconfigured (missing/invalid key, unknown provider) | Marks failed |
| 502 | Provider down, unreachable, or returned junk | Keeps it queued, retries later |

## Accuracy safety nets (medical data)

- **Low confidence:** Whisper scores each phrase. Phrases with `avg_logprob < -0.7`, `compression_ratio > 2.4` (repetition, a sign of hallucination) or `no_speech_prob > 0.6` are returned in `low_confidence`. Thresholds are in `app/stt.py`.
- **`unclear`:** the LLM lists anything ambiguous (odd dose, misheard name) instead of silently fixing it. It comes from the same call, so there's no extra latency.
- **Recheck:** if either list is non-empty, the app offers Recheck, which reruns the LLM with `reasoning_effort=high` (about 2 s instead of about 0.6 s).
- **Timings:** every entry logs `stt=…ms llm=…ms total=…ms` to the console.

## Which STT runs

- **Primary: Sarvam `saaras:v3`** in `translit` mode, which gives romanized Hinglish. In testing it was more accurate on Hindi/Hinglish; Whisper misheard numbers ("saat" became "saath"). English was equal.
- **Fallback: Groq `whisper-large-v3-turbo`.** It's used when:
  - the clip is over 30 s (Sarvam's limit; if the app sends `duration_ms`, Sarvam is skipped entirely);
  - Sarvam rate-limits, is down or rejects the audio;
  - `SARVAM_API_KEY` isn't set.
- The console log shows which one handled each entry, e.g. `stt=2046ms [sarvam]` or `[groq (fallback from sarvam)]`.

## Compare STT providers on your own clips

Drop recordings in `samples/`, then:

```bash
uv run python -m scripts.test_clips          # every provider with a key, side by side
uv run python -m scripts.test_clips hi       # force Hindi
```

## Unit tests (no API key needed)

```bash
uv run pytest -q
```

## Things to know

- Groq free tier: 25 MB per file, 20 requests/min, 2,000/day. Each `/entries` call uses one STT and one LLM request.
- Sarvam REST accepts clips up to 30 seconds only. Longer audio needs their batch API.
- `SARVAM_MODE`: `transcribe` (native script), `translit` (romanized), `translate` (English).
- Whisper's language comes back as a name ("hindi"); `normalize_language()` turns every provider's answer into ISO codes ("hi").
- Adding a provider: write one function in `PROVIDERS` in `app/stt.py` or `app/llm.py`, and add its key to `API_KEYS`.
