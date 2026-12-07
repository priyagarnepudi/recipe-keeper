"""Append-only judge attempts, independent of human labels and original outputs."""
import json
from datetime import datetime, timezone
from uuid import uuid4

from evals.manual.storage import connect


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS judge_attempts (
        id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id),
        created_at TEXT NOT NULL, model TEXT NOT NULL, version TEXT NOT NULL,
        instructions TEXT NOT NULL, elapsed REAL NOT NULL, verdict TEXT,
        error TEXT, input_tokens INTEGER, output_tokens INTEGER
    )""")
    if "diagnostics" not in {row[1] for row in db.execute("PRAGMA table_info(judge_attempts)")}:
        db.execute("ALTER TABLE judge_attempts ADD COLUMN diagnostics TEXT")


def save_attempt(*, run_id, model, version, instructions, elapsed, verdict=None, error=None, input_tokens=None, output_tokens=None, diagnostics=None):
    if (verdict is None) == (error is None):
        raise ValueError("An attempt must have either a verdict or an error.")
    attempt_id = str(uuid4())
    with connect() as db:
        initialize(db)
        db.execute(
            "INSERT INTO judge_attempts (id, run_id, created_at, model, version, instructions, elapsed, verdict, error, input_tokens, output_tokens, diagnostics) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (attempt_id, run_id, datetime.now(timezone.utc).isoformat(), model, version,
             instructions, elapsed, json.dumps(verdict) if verdict is not None else None,
             error, input_tokens, output_tokens, json.dumps(diagnostics) if diagnostics else None),
        )
    return attempt_id


def list_attempts():
    with connect() as db:
        initialize(db)
        rows = db.execute("SELECT * FROM judge_attempts ORDER BY created_at DESC, rowid DESC").fetchall()
    return [dict(row, verdict=json.loads(row["verdict"]) if row["verdict"] else None, diagnostics=json.loads(row["diagnostics"]) if row["diagnostics"] else None) for row in rows]


def latest_attempts(model, version):
    latest = {}
    for attempt in list_attempts():
        if attempt["model"] == model and attempt["version"] == version:
            latest.setdefault(attempt["run_id"], attempt)
    return latest
