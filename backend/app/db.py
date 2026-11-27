"""SQLite storage for entries (one entry = one recording: transcript + processed result).

Uses the standard library only. The path comes from DB_PATH (default data/app.db).
Every call opens its own connection, which is safe with FastAPI's thread pool.
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id          TEXT PRIMARY KEY,   -- UUID made by the client, so sync retries never duplicate
    transcript  TEXT NOT NULL,
    result      TEXT NOT NULL,      -- JSON
    language    TEXT,
    recorded_at TEXT,               -- when the user recorded it (may be long before upload)
    created_at  TEXT NOT NULL,
    meta        TEXT                -- JSON: timings, low-confidence phrases, recheck state
)
"""
# Columns added after the first version; older app.db files get them on connect.
ADDED_COLUMNS = {"meta": "TEXT"}


def _connect() -> sqlite3.Connection:
    path = Path(os.getenv("DB_PATH", "data/app.db"))
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(entries)")}
    for column, kind in ADDED_COLUMNS.items():
        if column not in existing:
            conn.execute(f"ALTER TABLE entries ADD COLUMN {column} {kind}")
    return conn


def _to_dict(row: sqlite3.Row) -> dict:
    entry = dict(row)
    entry["result"] = json.loads(entry["result"])
    entry["meta"] = json.loads(entry["meta"]) if entry["meta"] else {}
    return entry


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get(entry_id: str) -> dict | None:
    with closing(_connect()) as conn:
        row = conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
    return _to_dict(row) if row else None


def list_entries(limit: int = 100) -> list[dict]:
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT * FROM entries ORDER BY COALESCE(recorded_at, created_at) DESC LIMIT ?", (limit,)
        ).fetchall()
    return [_to_dict(r) for r in rows]


def save(entry: dict) -> dict:
    """Insert or replace an entry by id."""
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT OR REPLACE INTO entries (id, transcript, result, language, recorded_at, created_at, meta)"
            " VALUES (:id, :transcript, :result, :language, :recorded_at, :created_at, :meta)",
            {
                **entry,
                "result": json.dumps(entry["result"], ensure_ascii=False),
                "meta": json.dumps(entry.get("meta") or {}, ensure_ascii=False),
            },
        )
    return entry


def delete(entry_id: str) -> bool:
    with closing(_connect()) as conn, conn:
        return conn.execute("DELETE FROM entries WHERE id = ?", (entry_id,)).rowcount > 0
