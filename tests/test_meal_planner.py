import io
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image
from pydantic import ValidationError
from pydantic_ai import models as ai_models
from streamlit.testing.v1 import AppTest

import storage as library
from models import RecipeContent
from meal_planner.models import MealSlot, WeeklyPlan, week_start
from meal_planner.storage import load_plan, save_plan

MONDAY = date(2026, 11, 23)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "DATA", tmp_path)
    monkeypatch.setattr(ai_models, "ALLOW_MODEL_REQUESTS", False)


def recipe(title="Curry"):
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2), "green").save(buffer, format="PNG")
    return library.save_recipe(title, [buffer.getvalue()], RecipeContent(title=title, ingredients=["1 cup peas"], instructions=["Heat peas."]))


def slot(recipe_id, offset=0, meal="Dinner"):
    return MealSlot(day=MONDAY + timedelta(days=offset), meal=meal, recipe_id=recipe_id)


def test_week_boundaries_and_model_validation():
    assert week_start(date(2026, 11, 29)) == MONDAY
    assert week_start(date(2027, 1, 1)) == date(2026, 12, 28)
    with pytest.raises(ValidationError):
        WeeklyPlan(week_start=MONDAY + timedelta(days=1))
    ref = uuid4()
    with pytest.raises(ValidationError):
        WeeklyPlan(week_start=MONDAY, slots=[slot(ref), slot(ref)])
    with pytest.raises(ValidationError):
        WeeklyPlan(week_start=MONDAY, slots=[slot(ref, offset=7)])
    with pytest.raises(ValidationError):
        slot(ref, meal="Snack")


def test_save_reopen_repeat_edit_and_clear_with_independent_weeks():
    curry = recipe()
    other = recipe("Oats")
    library_before = library.list_recipes()
    original = WeeklyPlan(week_start=MONDAY, slots=[slot(curry.id), slot(curry.id, offset=1)])
    save_plan(original)
    assert load_plan(MONDAY) == original
    next_week = MONDAY + timedelta(days=7)
    assert load_plan(next_week).slots == []
    save_plan(WeeklyPlan(week_start=next_week, slots=[MealSlot(day=next_week, meal="Breakfast", recipe_id=other.id)]))
    edited = WeeklyPlan(week_start=MONDAY, slots=[slot(other.id)])
    save_plan(edited)
    assert load_plan(MONDAY) == edited
    assert load_plan(next_week).slots[0].recipe_id == other.id
    save_plan(WeeklyPlan(week_start=MONDAY))
    assert load_plan(MONDAY).slots == []
    assert library.list_recipes() == library_before


def test_invalid_reference_does_not_overwrite_saved_plan():
    curry = recipe()
    original = WeeklyPlan(week_start=MONDAY, slots=[slot(curry.id)])
    save_plan(original)
    with pytest.raises(ValueError, match="no longer available"):
        save_plan(WeeklyPlan(week_start=MONDAY, slots=[slot(uuid4())]))
    assert load_plan(MONDAY) == original


def open_planner():
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py", default_timeout=15).run()
    app.sidebar.radio[0].set_value("Meal planner").run()
    app.date_input[0].set_value(MONDAY).run()
    assert not app.exception
    assert not app.error
    return app


def pick(app, day, meal):
    return next(item for item in app.selectbox if item.key == f"plan_{day.isoformat()}_{meal}")


def save(app):
    next(button for button in app.button if button.label == "Save week").click().run()
    assert not app.exception
    assert not app.error


def test_ui_save_refresh_edit_and_view_recipe_details():
    curry = recipe()
    oats = recipe("Oats")
    app = open_planner()
    assert len(app.selectbox) == 21
    pick(app, MONDAY, "Dinner").set_value(str(curry.id))
    pick(app, MONDAY + timedelta(days=1), "Dinner").set_value(str(curry.id))
    save(app)
    assert len(load_plan(MONDAY).slots) == 2
    assert any("1 cup peas" in item.value for item in app.markdown)
    fresh = open_planner()
    assert pick(fresh, MONDAY, "Dinner").value == str(curry.id)
    assert pick(fresh, MONDAY, "Breakfast").value == ""
    pick(fresh, MONDAY, "Dinner").set_value(str(oats.id))
    pick(fresh, MONDAY + timedelta(days=1), "Dinner").set_value("")
    save(fresh)
    assert load_plan(MONDAY).slots == [slot(oats.id)]


def test_ui_empty_library_and_unavailable_recipe():
    app = open_planner()
    assert any("Add recipes" in item.value for item in app.warning)
    assert next(button for button in app.button if button.label == "Save week").disabled
    curry = recipe()
    save_plan(WeeklyPlan(week_start=MONDAY, slots=[slot(curry.id)]))
    with library.connect() as db:
        db.execute("DELETE FROM recipes WHERE id=?", (str(curry.id),))
    app = open_planner()
    assert any("unavailable recipes" in item.value for item in app.warning)
    assert pick(app, MONDAY, "Dinner").value == str(curry.id)
    pick(app, MONDAY, "Dinner").set_value("")
    save(app)
    assert load_plan(MONDAY).slots == []


def test_ui_switching_weeks_does_not_mix_assignments():
    curry = recipe()
    app = open_planner()
    pick(app, MONDAY, "Dinner").set_value(str(curry.id))
    save(app)
    next_week = MONDAY + timedelta(days=7)
    app.date_input[0].set_value(next_week).run()
    assert not app.error
    assert pick(app, next_week, "Dinner").value == ""
    pick(app, next_week, "Breakfast").set_value(str(curry.id))
    save(app)
    app.date_input[0].set_value(MONDAY).run()
    assert not app.error
    assert pick(app, MONDAY, "Dinner").value == str(curry.id)
    assert pick(app, MONDAY, "Breakfast").value == ""
    assert load_plan(next_week).slots[0].meal == "Breakfast"
