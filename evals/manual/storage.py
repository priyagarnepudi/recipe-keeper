"""Independent evaluation records with atomic screenshot snapshots."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

import storage as library
from models import RecipeContent

RUBRIC_VERSION = "extraction-v1"


class HumanLabel(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    label: Literal["good", "bad"] | None = None
    comment: str = Field(default="", max_length=4000)

    @model_validator(mode="after")
    def bad_requires_comment(self):
        if self.label == "bad" and not self.comment:
            raise ValueError("Add a comment explaining what is wrong before saving a Bad label.")
        return self


@contextmanager
def connect():
    folder = library.DATA / "evaluations"
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / "manual.sqlite3")
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, recipe_id TEXT NOT NULL, recipe_title TEXT NOT NULL,
                created_at TEXT NOT NULL, model TEXT NOT NULL, instructions TEXT NOT NULL,
                rubric_version TEXT NOT NULL, elapsed_seconds REAL NOT NULL,
                output TEXT NOT NULL, label TEXT, comment TEXT NOT NULL DEFAULT '', labeled_at TEXT
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS screenshots (
                run_id TEXT NOT NULL REFERENCES runs(id), position INTEGER NOT NULL,
                image BLOB NOT NULL, PRIMARY KEY (run_id, position)
            )""")
            yield db
    finally:
        db.close()


def save_run(*, recipe_id, recipe_title, images, output: RecipeContent, model, instructions, elapsed_seconds):
    if not 1 <= len(images) <= 12:
        raise ValueError("An evaluation needs 1–12 screenshots.")
    for raw in images:
        library.validate_image(raw)
    run_id = str(uuid4())
    with connect() as db:
        db.execute(
            "INSERT INTO runs (id, recipe_id, recipe_title, created_at, model, instructions, rubric_version, elapsed_seconds, output) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, str(recipe_id), recipe_title, datetime.now(timezone.utc).isoformat(), model, instructions, RUBRIC_VERSION, elapsed_seconds, output.model_dump_json()),
        )
        db.executemany("INSERT INTO screenshots VALUES (?, ?, ?)", [(run_id, index, raw) for index, raw in enumerate(images)])
    return run_id


def list_runs():
    with connect() as db:
        rows = db.execute("SELECT * FROM runs ORDER BY created_at DESC").fetchall()
    return [dict(row, output=json.loads(row["output"])) for row in rows]


def get_images(run_id):
    with connect() as db:
        rows = db.execute("SELECT image FROM screenshots WHERE run_id=? ORDER BY position", (run_id,)).fetchall()
    return [bytes(row["image"]) for row in rows]


def save_label(run_id, label, comment):
    decision = HumanLabel(label=label, comment=comment)
    with connect() as db:
        result = db.execute(
            "UPDATE runs SET label=?, comment=?, labeled_at=? WHERE id=?",
            (decision.label, decision.comment, datetime.now(timezone.utc).isoformat(), run_id),
        )
        if result.rowcount != 1:
            raise ValueError("Evaluation no longer exists. Refresh the page.")

