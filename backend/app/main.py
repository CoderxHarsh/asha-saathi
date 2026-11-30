import json
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import db, demo, domain, llm, stt
from app.errors import AppError

load_dotenv()  # before reading ALLOWED_ORIGINS below

# uvicorn's logger already prints to the console, so timings show up next to the request logs.
log = logging.getLogger("uvicorn.error")


def _show_browser_url(record: logging.LogRecord) -> bool:
    # Docker needs --host 0.0.0.0, but a browser cannot open that address, so the
    # "Uvicorn running on ..." startup line shows 127.0.0.1 instead.
    if str(record.msg).startswith("Uvicorn running on") and isinstance(record.args, tuple):
        record.args = tuple("127.0.0.1" if a == "0.0.0.0" else a for a in record.args)
    return True


log.addFilter(_show_browser_url)

# The built frontend (Docker copies it here). When present, the API serves the app too, on one port.
STATIC_DIR = Path(os.getenv("STATIC_DIR", Path(__file__).resolve().parent.parent / "static"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    # A fresh install shows a few example entries, so History is not empty in a demo.
    if os.getenv("SEED_DEMO_DATA", "true").lower() != "false":
        if added := demo.seed_if_empty():
            log.info("seeded %d demo entries", added)
    yield


app = FastAPI(title="Voice backend", lifespan=lifespan)

# Frontend origin(s), comma-separated. "*" is fine for local dev.
origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "*").split(",")]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(AppError)
def app_error_handler(request: Request, e: AppError):
    return JSONResponse(status_code=e.status, content={"detail": str(e)})


class ProcessIn(BaseModel):
    transcript: str = Field(min_length=1)
    language: str | None = None


class EntryUpdate(BaseModel):
    transcript: str = Field(min_length=1)


class TextEntryIn(BaseModel):
    id: str
    transcript: str = Field(min_length=1, max_length=5000)
    recorded_at: str | None = None
    language: str | None = None


def _read_audio(audio: UploadFile) -> bytes:
    # Read one byte past the cap so oversized uploads are caught without loading them whole.
    return audio.file.read(stt.MAX_AUDIO_BYTES + 1)


def _check_id(entry_id: str) -> None:
    try:
        uuid.UUID(entry_id)
    except ValueError:
        raise AppError("id must be a UUID")


def _get_or_404(entry_id: str) -> dict:
    entry = db.get(entry_id)
    if entry is None:
        raise AppError("Entry not found", status=404)
    return entry


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _line(event: dict) -> str:
    return json.dumps(event, ensure_ascii=False) + "\n"


def _reprocess(entry: dict, careful: bool) -> dict:
    start = time.perf_counter()
    entry["result"] = domain.process(entry["transcript"], entry["language"], careful=careful)
    meta = entry["meta"]
    meta["timings"] = {**meta.get("timings", {}), "llm_ms": _ms(start)}
    meta["rechecked"] = careful
    meta["processed_by"] = domain.processed_by()
    log.info("entry %s %s: llm=%dms", entry["id"][:8], "recheck" if careful else "reprocess", meta["timings"]["llm_ms"])
    return db.save(entry)


# Endpoints that call providers are plain `def`, not `async def`: the calls block,
# so FastAPI runs them in a thread pool and other requests are not stuck behind them.

@app.get("/health")
def health():
    # demo_mode: no LLM key, so results come from the rule-based parser in app/demo.py.
    return {"ok": True, "stt": stt.provider_status(), "llm": llm.provider_status(), "demo_mode": not llm.has_key()}


@app.get("/samples")
def samples():
    """Example notes for the app's "Try a sample" button."""
    return demo.SAMPLE_NOTES


@app.post("/transcribe")
def transcribe_endpoint(audio: UploadFile = File(...), language: str | None = Form(None)):
    """Audio in, text out. Nothing is saved."""
    result = stt.transcribe(
        _read_audio(audio),
        filename=audio.filename or "audio.webm",
        language=language or domain.DEFAULT_LANGUAGE,
        prompt=domain.STT_PROMPT,
    )
    return result.to_dict()


@app.post("/process")
def process_endpoint(body: ProcessIn):
    """Text in, processed result out. Nothing is saved."""
    return {"result": domain.process(body.transcript, body.language)}


@app.post("/entries")
def create_entry(
    audio: UploadFile = File(...),
    id: str = Form(...),
    recorded_at: str | None = Form(None),
    language: str | None = Form(None),
    duration_ms: int | None = Form(None),
):
    """The main call: audio in, transcript + result out, saved.

    Responds with newline-delimited JSON so the app can show the transcript before the LLM finishes:
      {"type": "transcript", "transcript": ..., "language": ..., "low_confidence": [...]}
      {"type": "entry", "entry": {...}}                  the saved entry
      {"type": "error", "status": 502, "detail": ...}   if the LLM step fails (nothing is saved)
    STT errors come back before streaming starts, as a normal error response with a status code.

    id is a UUID made by the client. Sending the same id again returns the saved entry
    instead of processing twice, so the offline queue can retry safely.
    """
    _check_id(id)
    if existing := db.get(id):
        return StreamingResponse(iter([_line({"type": "entry", "entry": existing})]), media_type="application/x-ndjson")

    start = time.perf_counter()
    transcript = stt.transcribe(
        _read_audio(audio),
        filename=audio.filename or "audio.webm",
        language=language or domain.DEFAULT_LANGUAGE,
        prompt=domain.STT_PROMPT,
        duration_ms=duration_ms,
    )
    stt_ms = _ms(start)

    def events():
        yield _line({
            "type": "transcript",
            "transcript": transcript.text,
            "language": transcript.language,
            "low_confidence": transcript.low_confidence,
        })
        llm_start = time.perf_counter()
        try:
            result = domain.process(transcript.text, transcript.language)
        except AppError as e:
            log.warning("entry %s failed after stt=%dms: %s", id[:8], stt_ms, e)
            yield _line({"type": "error", "status": e.status, "detail": str(e)})
            return
        timings = {"stt_ms": stt_ms, "llm_ms": _ms(llm_start), "total_ms": _ms(start)}
        via = transcript.provider + (f" (fallback from {transcript.fallback_from})" if transcript.fallback_from else "")
        log.info("entry %s: stt=%dms [%s] llm=%dms total=%dms", id[:8], stt_ms, via, timings["llm_ms"], timings["total_ms"])
        entry = db.save({
            "id": id,
            "transcript": transcript.text,
            "result": result,
            "language": transcript.language,
            "recorded_at": recorded_at,
            "created_at": db.now(),
            "meta": {
                "timings": timings,
                "low_confidence": transcript.low_confidence,
                "stt_provider": transcript.provider,
                "stt_model": transcript.model,
                "stt_fallback_from": transcript.fallback_from,
                "rechecked": False,
                "processed_by": domain.processed_by(),
            },
        })
        yield _line({"type": "entry", "entry": entry})

    return StreamingResponse(events(), media_type="application/x-ndjson")


@app.post("/entries/text")
def create_text_entry(body: TextEntryIn):
    """A typed note instead of a recording: skips STT, otherwise the same as POST /entries.

    Works without any STT key, so the app can be tried with no keys at all. Same id = same entry.
    """
    _check_id(body.id)
    if existing := db.get(body.id):
        return existing
    start = time.perf_counter()
    result = domain.process(body.transcript, body.language)
    llm_ms = _ms(start)
    log.info("entry %s typed: llm=%dms [%s]", body.id[:8], llm_ms, domain.processed_by())
    return db.save({
        "id": body.id,
        "transcript": body.transcript,
        "result": result,
        "language": body.language,
        "recorded_at": body.recorded_at,
        "created_at": db.now(),
        "meta": {
            "timings": {"llm_ms": llm_ms, "total_ms": llm_ms},
            "low_confidence": [],
            "typed": True,
            "rechecked": False,
            "processed_by": domain.processed_by(),
        },
    })


@app.get("/entries")
def list_entries():
    return db.list_entries()


@app.get("/entries/{entry_id}")
def get_entry(entry_id: str):
    return _get_or_404(entry_id)


@app.patch("/entries/{entry_id}")
def update_entry(entry_id: str, body: EntryUpdate):
    """Edit the transcript (e.g. fix a misheard word) and re-run process().

    The human has now checked the words, so the STT low-confidence flags are cleared.
    """
    entry = _get_or_404(entry_id)
    entry["transcript"] = body.transcript
    entry["meta"]["low_confidence"] = []
    return _reprocess(entry, careful=False)


@app.post("/entries/{entry_id}/recheck")
def recheck_entry(entry_id: str):
    """Re-run process() on the same transcript with the LLM thinking longer (slower, more accurate)."""
    return _reprocess(_get_or_404(entry_id), careful=True)


@app.delete("/entries/{entry_id}")
def delete_entry(entry_id: str):
    if not db.delete(entry_id):
        raise AppError("Entry not found", status=404)
    return {"ok": True}


# Last, so the API routes above take priority. html=True serves index.html at "/".
if STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="app")
