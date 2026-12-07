"""Weekly grocery preferences and manually added items, separate from recipes."""
import sqlite3
from contextlib import contextmanager
from datetime import date
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
import storage as library


class ManualItem(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    id: UUID = Field(default_factory=uuid4)
    name: str = Field(min_length=1, max_length=300)
    amount: str = Field(default="", max_length=100)


class GroceryPreferences(BaseModel):
    hidden_categories: set[Literal["salt", "spices", "oils", "water"]] = Field(default_factory=set)
    restored_keys: set[str] = Field(default_factory=set)
    manual_items: list[ManualItem] = Field(default_factory=list)
    pantry_ingredients: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]] = Field(default_factory=list, max_length=100)
    pantry_buy_keys: set[str] = Field(default_factory=set)

    @field_validator("pantry_ingredients")
    @classmethod
    def unique_pantry_names(cls, names):
        return list(dict.fromkeys(" ".join(name.casefold().split()) for name in names))


@contextmanager
def connect():
    library.DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(library.DATA / "grocery_preferences.sqlite3")
    try:
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS preferences (week_start TEXT PRIMARY KEY, preferences TEXT NOT NULL)")
            yield db
    finally:
        db.close()


def load_preferences(monday: date):
    if monday.weekday() != 0:
        raise ValueError("Grocery preferences must belong to a Monday-starting week.")
    with connect() as db:
        row = db.execute("SELECT preferences FROM preferences WHERE week_start=?", (monday.isoformat(),)).fetchone()
    return GroceryPreferences.model_validate_json(row[0]) if row else GroceryPreferences()


def save_preferences(monday: date, preferences):
    if monday.weekday() != 0:
        raise ValueError("Grocery preferences must belong to a Monday-starting week.")
    validated = GroceryPreferences.model_validate(preferences.model_dump())
    with connect() as db:
        db.execute("INSERT INTO preferences VALUES (?, ?) ON CONFLICT(week_start) DO UPDATE SET preferences=excluded.preferences", (monday.isoformat(), validated.model_dump_json()))
