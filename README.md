# ASHA Saathi

A voice-first app for ASHA health workers in India. The worker speaks a home-visit note in Hindi, Hinglish or English,
and the app turns it into a clean visit record: patient, vitals, warning signs, medicines and the next step.
Anything that might be misheard (a dose, a BP reading, a name) is flagged for a human to check.

It works on a weak connection: recordings are saved on the phone first and upload when the network is back.

**Live link: https://asha-saathi-7283.onrender.com** (open it on a phone and hold the mic button to speak a note)

## Run it (one command)

```bash
docker compose up
```

Open **http://localhost:8000**. The first run builds the image (a few minutes); later runs start in seconds.

Pulled new code on a machine that already ran the app? Use `docker compose up --build` once, so the image is rebuilt.

No API keys are needed to start. Without keys the app runs in **demo mode**:

- History already has a few example visit notes.
- **Try a sample note** sends a ready-made note and shows the record.
- You can type a note in the box and get a record.
- Results come from a simple rule-based parser, and a banner says that keys are not set.
- The mic button explains that speech-to-text needs a key.

For full voice + AI, add keys and restart:

```bash
cp backend/.env.example backend/.env    # then paste SARVAM_API_KEY and/or GROQ_API_KEY
docker compose up                       # picks up the keys, no rebuild needed
```

| Key | Used for | Get one |
|---|---|---|
| `SARVAM_API_KEY` | Speech-to-text, primary (best on Hindi/Hinglish) | https://dashboard.sarvam.ai |
| `GROQ_API_KEY` | AI step (`openai/gpt-oss-120b`), and the Whisper speech-to-text fallback | https://console.groq.com |

With only `GROQ_API_KEY`, everything works (Whisper handles speech-to-text).

## How it works

1. The PWA records audio (Opus/WebM, MP4 on Safari) and saves it **on the phone first** (IndexedDB).
2. It uploads to `POST /entries` with a UUID it made. The backend runs speech-to-text, then one LLM call, and saves the entry in SQLite.
3. The response streams: the transcript appears first, then the structured record fills in. Target: under 3 seconds.
4. Offline, rate-limited or server down? The recording stays queued and retries. The UUID means a retry never processes twice.
5. Safety nets for medical data: low-confidence speech warnings, an `unclear` list from the AI, and a **Recheck** button that reruns the AI step more carefully.

```
backend/    FastAPI: speech-to-text (Sarvam, Groq Whisper fallback), LLM (Groq), SQLite, demo parser
frontend/   React + Vite + Tailwind PWA: hold-to-talk mic, typed notes, offline queue, history
Dockerfile  builds the frontend and serves it from the backend on one port (8000)
render.yaml Render Blueprint: deploys the same Docker image as a live link
```

## Planned for the full build

- **Long notes on Sarvam.** Sarvam's speech-to-text takes clips of up to 30 seconds. Today a longer recording goes to
  the Whisper fallback, which is less accurate on Hindi/Hinglish. The plan: record the whole note in one go, split it
  into clips of up to 30 seconds (ideally at pauses, so no word is cut in half), send each clip to Sarvam, and join
  the transcripts. The worker never has to stop and hold the button again.

## Run without Docker (development)

```bash
# backend  (http://127.0.0.1:8000)
cd backend
uv sync
cp .env.example .env          # optional: add keys
uv run uvicorn app.main:app --reload

# frontend (http://localhost:5173), in a second terminal
cd frontend
npm install
cp .env.example .env          # VITE_API_URL=http://127.0.0.1:8000
npm run dev
```

The mic only works on `https://` or `localhost`.

## Where the problem-specific code lives

| File | What it holds |
|---|---|
| `backend/app/domain.py` | The AI prompt (fields of the visit record), speech-to-text hints, and `process()` |
| `backend/app/demo.py` | The no-key rule-based parser, sample notes and seed data |
| `frontend/src/config.js` | App name, field labels, on-screen text, recording settings |

The result screen renders whatever JSON `process()` returns, so changing the fields needs no UI work.

## Tests

```bash
cd backend && uv run pytest -q     # no API keys or network needed
```

## Deploy (live link)

The same Docker image runs on Render as one service (app + API on one URL, HTTPS, so the mic works).

1. In Render: **New → Blueprint** → pick this repo. It reads `render.yaml` and builds the `Dockerfile`.
2. It starts in demo mode. For real voice + AI, add `GROQ_API_KEY` and/or `SARVAM_API_KEY` in the service's **Environment** tab.

Render's free plan sleeps after ~15 min idle (the next visit takes ~50 s). Ping `<url>/health` every 10 minutes
(e.g. with cron-job.org) to keep it awake. The disk resets on each deploy; the example history comes back on start.
