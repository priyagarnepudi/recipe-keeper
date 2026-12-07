"""One saved plan per week in a separate SQLite database."""
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone

import storage as library
from meal_planner.models import WeeklyPlan


@contextmanager
def connect():
    library.DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(library.DATA / "meal_plans.sqlite3")
    try:
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS weekly_plans (week_start TEXT PRIMARY KEY, plan TEXT NOT NULL, updated_at TEXT NOT NULL)")
            yield db
    finally:
        db.close()


def load_plan(monday: date) -> WeeklyPlan:
    empty = WeeklyPlan(week_start=monday)
    with connect() as db:
        row = db.execute("SELECT plan FROM weekly_plans WHERE week_start=?", (monday.isoformat(),)).fetchone()
    return WeeklyPlan.model_validate_json(row[0]) if row else empty


def save_plan(plan: WeeklyPlan) -> None:
    # Revalidate even if the caller has mutated a Pydantic instance after creation.
    plan = WeeklyPlan.model_validate(plan.model_dump())
    available = {recipe.id for recipe in library.list_recipes()}
    if any(slot.recipe_id not in available for slot in plan.slots):
        raise ValueError("A selected recipe is no longer available. Remove or replace it before saving.")
    with connect() as db:
        db.execute(
            "INSERT INTO weekly_plans VALUES (?, ?, ?) ON CONFLICT(week_start) DO UPDATE SET plan=excluded.plan, updated_at=excluded.updated_at",
            (plan.week_start.isoformat(), plan.model_dump_json(), datetime.now(timezone.utc).isoformat()),
        )
