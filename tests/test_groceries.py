import io
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image
from pydantic_ai import models as ai_models
from streamlit.testing.v1 import AppTest

import storage
from models import Recipe, RecipeContent, StructuredIngredient
from meal_planner.models import MealSlot, WeeklyPlan
from meal_planner.storage import save_plan
from groceries.aggregate import build_grocery_list, format_amount

MONDAY = date(2026, 11, 30)


def ingredient(name, amount="1", unit=None, **kwargs):
    return StructuredIngredient(original_text=f"{amount or 'some'} {unit or ''} {name}".strip(), name=name, quantity=amount, unit=unit, needs_review=False, **kwargs)


def recipe(title, items=(), warnings=()):
    return Recipe(id=uuid4(), title=title, created_at=datetime.now(timezone.utc), images=["/images/test/01.png"], content=RecipeContent(title=title, ingredients=[item.original_text for item in items], structured_ingredients=list(items), warnings=list(warnings)))


def plan(*recipes):
    return WeeklyPlan(week_start=MONDAY, slots=[MealSlot(day=MONDAY + timedelta(days=index), meal="Dinner", recipe_id=item.id) for index, item in enumerate(recipes)])


def test_exact_fractions_repeated_recipes_and_provenance():
    soup = recipe("Soup", [ingredient("Onion", "1/3"), ingredient("oil", "1", "tbsp")])
    curry = recipe("Curry", [ingredient(" onion ", "2/3"), ingredient("oil", "2", "tsp")])
    result = build_grocery_list(plan(soup, curry, soup), [soup, curry])
    totals = {item.name.casefold(): item for item in result.items}
    assert totals["onion"].low == Fraction(4, 3)
    assert totals["oil"].low == 8
    assert totals["oil"].unit == "tsp"
    assert len(totals["oil"].sources) == 3
    assert any("Curry" in source for source in totals["oil"].sources)
    assert not result.review


def test_ranges_and_conversions():
    first = recipe("First", [ingredient("tomatoes", "2", quantity_max="3"), ingredient("flour", "1/2", "kg"), ingredient("milk", "1", "l"), ingredient("butter", "1", "lb")])
    second = recipe("Second", [ingredient("tomatoes", "1"), ingredient("flour", "250", "g"), ingredient("milk", "250", "ml"), ingredient("butter", "4", "oz")])
    result = build_grocery_list(plan(first, second), [first, second])
    totals = {item.name: item for item in result.items}
    assert format_amount(totals["tomatoes"].low, totals["tomatoes"].high, "count") == "3–4 count"
    assert totals["flour"].low == 750
    assert totals["milk"].low == 1250
    assert totals["butter"].low == 20


def test_distinct_forms_units_and_preparations_never_merge():
    dish = recipe("Dish", [ingredient("fresh tomatoes"), ingredient("canned tomatoes"), ingredient("flour", "1", "cup"), ingredient("flour", "100", "g"), ingredient("onion", "1", "cup", preparation="chopped"), ingredient("onion", "1", "cup", preparation="whole")])
    result = build_grocery_list(plan(dish), [dish])
    assert len(result.items) == 6
    assert not result.review


def test_unknown_flagged_unstructured_missing_and_source_warnings_are_visible():
    flagged = ingredient("oil", "1", "tsp")
    flagged.needs_review = True
    partial = recipe("Partial", [ingredient("salt", None), flagged], warnings=["Onions mentioned in instructions but missing from ingredients"])
    legacy = recipe("Legacy")
    legacy.content.ingredients = ["2 tomatoes"]
    unavailable = recipe("Unavailable")
    result = build_grocery_list(plan(partial, partial, legacy, unavailable), [partial, legacy])
    assert not result.items
    assert len(result.review) == 4
    assert result.review[0].reason.startswith("Quantity not specified")
    assert len(result.review[0].sources) == 2
    assert any(item.original == "2 tomatoes" for item in result.review)
    assert any("unavailable" in item.reason for item in result.review)
    assert len(result.warnings) == 1


def test_empty_plan_and_aliases():
    assert build_grocery_list(WeeklyPlan(week_start=MONDAY), []).items == []
    first = recipe("First", [ingredient("rice", "1/2", "cups")])
    second = recipe("Second", [ingredient("rice", "1/4", "cup")])
    item = build_grocery_list(plan(first, second), [first, second]).items[0]
    assert format_amount(item.low, item.high, item.unit) == "3/4 cup"


def test_ui_uses_saved_plan_and_exports_review_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA", tmp_path)
    monkeypatch.setattr(ai_models, "ALLOW_MODEL_REQUESTS", False)
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2), "green").save(buffer, format="PNG")
    content = recipe("Curry", [ingredient("onion", "2"), ingredient("salt", None)]).content
    saved = storage.save_recipe("Curry", [buffer.getvalue()], content)
    save_plan(plan(saved, saved))
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py", default_timeout=15).run()
    app.sidebar.radio[0].set_value("Meal planner").run()
    app.date_input[0].set_value(MONDAY).run()
    assert not app.exception
    assert not app.error
    assert any("Weekly grocery list" == header.value for header in app.subheader)
    assert any("4 count" in frame.value.to_string() for frame in app.dataframe)
    assert any("Quantity not specified" in frame.value.to_string() for frame in app.dataframe)
    # Unsaved selections must not change the grocery list.
    widget = next(widget for widget in app.selectbox if widget.key == f"plan_{MONDAY.isoformat()}_Dinner")
    widget.set_value("")
    app.run()
    assert any("4 count" in frame.value.to_string() for frame in app.dataframe)
    assert len(app.get("download_button")) == 1


def test_csv_retains_unresolved_items_and_recipe_warnings():
    import csv
    from groceries.app import export_csv
    dish = recipe("Soup", [ingredient("onion", "2"), ingredient("salt", None)], warnings=["Cooking time missing"])
    result = build_grocery_list(plan(dish, dish), [dish])
    rows = list(csv.DictReader(io.StringIO(export_csv(result))))
    assert [row["Status"] for row in rows] == ["Quantified", "Needs review", "Source warning"]
    assert rows[0]["Amount"] == "4 count"
    assert "salt" in rows[1]["Ingredient or original line"]
    assert "2 appearance(s)" in rows[1]["Amount"]
    assert "Cooking time missing" in rows[2]["Preparation / review reason"]
