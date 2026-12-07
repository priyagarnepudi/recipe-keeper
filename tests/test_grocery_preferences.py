import csv
import io
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path

import pytest
from PIL import Image
from pydantic_ai import models as ai_models
from streamlit.testing.v1 import AppTest

import storage as library
from models import RecipeContent, StructuredIngredient
from meal_planner.models import WeeklyPlan, MealSlot
from meal_planner.storage import save_plan
from groceries.aggregate import GroceryList, GroceryItem, ReviewItem
from groceries.app import export_csv
from groceries.preferences import apply_preferences, category_for, review_category
from groceries.storage import GroceryPreferences, ManualItem, load_preferences, save_preferences

MONDAY = date(2026, 11, 30)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "DATA", tmp_path)
    monkeypatch.setattr(ai_models, "ALLOW_MODEL_REQUESTS", False)


@pytest.mark.parametrize("name, expected", [("salt", "salt"), ("CUMIN POWDER", "spices"), ("olive oil", "oils"), ("pasta water", "water"), ("pasta", None), ("coconut water", None), ("oil-packed tomatoes", None), ("salted butter", None), ("fresh chilli", None), ("nut butter", None)])
def test_conservative_name_categories(name, expected):
    assert category_for(name) == expected


def test_unstructured_review_lines_are_not_hidden_by_substring():
    assert review_category(ReviewItem("1/2 tsp salt", "Not structured")) == "salt"
    assert review_category(ReviewItem("salt to taste", "Unknown")) == "salt"
    assert review_category(ReviewItem("2 tbsp olive oil", "Not structured")) == "oils"
    assert review_category(ReviewItem("salt and flour", "Not structured")) is None
    assert review_category(ReviewItem("butter or oil", "Ambiguous", ingredient_name="oil")) is None
    assert review_category(ReviewItem("Salt", "Recipe is unavailable or has no extracted ingredient list.")) is None


def grocery():
    return GroceryList([
        GroceryItem("salt", "", "tsp", Fraction(1), Fraction(1)),
        GroceryItem("pasta water", "", "cup", Fraction(1), Fraction(1)),
        GroceryItem("pasta", "", "g", Fraction(200), Fraction(200)),
    ], [ReviewItem("oil", "Quantity not specified", ["Pasta Monday"], ingredient_name="oil")], ["Check sauce instructions"])


def test_exclusion_restore_manual_override_and_csv():
    original = grocery()
    prefs = GroceryPreferences(hidden_categories={"salt", "water", "oils"}, manual_items=[ManualItem(name="salt", amount="1 packet")])
    filtered, excluded = apply_preferences(original, prefs)
    assert [item.name for item in filtered.items] == ["pasta"]
    assert not filtered.review
    assert len(excluded) == 3
    assert original.items[0].name == "salt"
    assert filtered.warnings == original.warnings
    rows = list(csv.DictReader(io.StringIO(export_csv(filtered, prefs.manual_items))))
    assert [(row["Status"], row["Ingredient or original line"]) for row in rows if row["Status"] != "Source warning"] == [("Quantified", "pasta"), ("Manual", "salt")]
    assert rows[1]["Amount"] == "1 packet"
    key = next(key for key, _, _, item in excluded if getattr(item, "name", None) == "salt")
    prefs.restored_keys.add(key)
    restored, remaining = apply_preferences(original, prefs)
    assert [item.name for item in restored.items] == ["salt", "pasta"]
    assert len(remaining) == 2


def test_preferences_persist_independently_per_week():
    prefs = GroceryPreferences(hidden_categories={"salt"}, restored_keys={"restored-id"}, manual_items=[ManualItem(name=" rice ", amount="1 bag")])
    save_preferences(MONDAY, prefs)
    assert load_preferences(MONDAY) == prefs
    assert load_preferences(MONDAY + timedelta(days=7)) == GroceryPreferences()
    prefs.manual_items = []
    save_preferences(MONDAY, prefs)
    assert load_preferences(MONDAY).manual_items == []
    with pytest.raises(ValueError):
        ManualItem(name="   ")


def open_app():
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py", default_timeout=15).run()
    app.sidebar.radio[0].set_value("Meal planner").run()
    app.date_input[0].set_value(MONDAY).run()
    assert not app.exception
    assert not app.error
    return app


def button(app, label):
    return next(button for button in app.button if button.label == label)


def test_ui_hide_restore_add_remove_and_refresh():
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2), "green").save(buffer, format="PNG")
    ingredient = StructuredIngredient(original_text="1 tsp salt", name="salt", quantity="1", unit="tsp", needs_review=False)
    recipe = library.save_recipe("Pasta", [buffer.getvalue()], RecipeContent(title="Pasta", ingredients=[ingredient.original_text], structured_ingredients=[ingredient]))
    save_plan(WeeklyPlan(week_start=MONDAY, slots=[MealSlot(day=MONDAY, meal="Dinner", recipe_id=recipe.id)]))
    app = open_app()
    next(box for box in app.checkbox if box.label == "Hide salt").set_value(True).run()
    assert not app.exception
    assert load_preferences(MONDAY).hidden_categories == {"salt"}
    button(app, "Restore").click().run()
    assert not app.exception
    assert load_preferences(MONDAY).restored_keys
    fresh = open_app()
    assert next(box for box in fresh.checkbox if box.label == "Hide salt").value
    button(fresh, "Apply exclusion again: salt").click().run()
    assert not load_preferences(MONDAY).restored_keys
    next(widget for widget in fresh.text_input if widget.label == "Add an item").set_value("salt")
    next(widget for widget in fresh.text_input if widget.label.startswith("Amount or note")).set_value("1 packet")
    button(fresh, "Add to shopping list").click().run()
    assert not fresh.exception
    assert not fresh.error
    assert load_preferences(MONDAY).manual_items[0].amount == "1 packet"
    reopened = open_app()
    button(reopened, "Remove").click().run()
    assert not reopened.exception
    assert not load_preferences(MONDAY).manual_items
    reopened.date_input[0].set_value(MONDAY + timedelta(days=7)).run()
    assert not next(box for box in reopened.checkbox if box.label == "Hide salt").value
