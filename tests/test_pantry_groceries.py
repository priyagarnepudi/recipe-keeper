import csv
import io
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path

import pytest
from pydantic_ai import models as ai_models
from streamlit.testing.v1 import AppTest

import storage
from groceries.aggregate import GroceryItem, GroceryList, ReviewItem
from groceries.app import export_csv
from groceries.pantry import parse_names, partition_pantry, save_pantry
from groceries.preferences import apply_preferences
from groceries.storage import GroceryPreferences, ManualItem, load_preferences, save_preferences

MONDAY = date(2026, 11, 30)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA", tmp_path)
    monkeypatch.setattr(ai_models, "ALLOW_MODEL_REQUESTS", False)


def groceries():
    return GroceryList([
        GroceryItem("egg", "", "count", Fraction(6), Fraction(6), ["Egg curry"]),
        GroceryItem("tomato paste", "", "tbsp", Fraction(2), Fraction(2), ["Pasta"]),
    ], [ReviewItem("some eggs", "Quantity not specified", ["Scrambled eggs"]),
        ReviewItem("butter or oil", "Ambiguous", ["Scrambled eggs"], "oil")], ["Check recipe source"])


def test_presence_not_quantity_exact_aliases_and_review_preservation():
    original = groceries()
    prefs = GroceryPreferences(pantry_ingredients=["eggs", "tomatoes", "oil"])
    buy, have = partition_pantry(original, prefs)
    assert [item.name for item in buy.items] == ["tomato paste"]
    assert [item.original for item in buy.review] == ["butter or oil"]
    assert len(have) == 2
    assert have[0][2].low == 6  # recipe requirement, never reduced to stock balance
    assert have[1][2].reason == "Quantity not specified"
    assert buy.warnings == original.warnings
    assert len(original.items) == 2 and len(original.review) == 2


@pytest.mark.parametrize("line,pantry", [("2 tbsp tomato paste", "tomatoes"), ("1 cup canned tomatoes", "tomatoes"), ("1 cup cream cheese", "cottage cheese"), ("turmeric (for frying eggs)", "eggs"), ("parsley, to top pasta", "pasta"), ("salt and pepper", "salt"), ("oil-packed tomatoes", "tomatoes")])
def test_unsafe_raw_matches_remain_to_buy(line, pantry):
    buy, have = partition_pantry(GroceryList([], [ReviewItem(line, "Not structured")], []), GroceryPreferences(pantry_ingredients=[pantry]))
    assert len(buy.review) == 1
    assert not have


@pytest.mark.parametrize("line,pantry", [("3 tomatoes", "tomato"), ("1/3 cup blended cottage cheese", "cottage cheese"), ("Eggs: 2", "eggs"), ("½ cup onions, finely chopped", "onion")])
def test_simple_raw_names_match_conservatively(line, pantry):
    buy, have = partition_pantry(GroceryList([], [ReviewItem(line, "Not structured")], []), GroceryPreferences(pantry_ingredients=[pantry]))
    assert not buy.review and len(have) == 1


def test_week_persistence_migration_clear_and_overrides():
    assert GroceryPreferences.model_validate_json('{"hidden_categories":["salt"]}').pantry_ingredients == []
    prefs = GroceryPreferences(hidden_categories={"salt"}, manual_items=[ManualItem(name="egg")], pantry_buy_keys={"old"})
    save_preferences(MONDAY, prefs)
    save_pantry(MONDAY, parse_names(" Eggs, tomatoes\neggs "))
    loaded = load_preferences(MONDAY)
    assert loaded.pantry_ingredients == ["eggs", "tomatoes"]
    assert loaded.hidden_categories == {"salt"} and len(loaded.manual_items) == 1
    assert not loaded.pantry_buy_keys
    assert not load_preferences(MONDAY + timedelta(days=7)).pantry_ingredients
    buy, have = partition_pantry(groceries(), loaded)
    loaded.pantry_buy_keys.add(have[0][0])
    save_preferences(MONDAY, loaded)
    buy, have = partition_pantry(groceries(), load_preferences(MONDAY))
    assert "egg" in [item.name for item in buy.items]
    save_pantry(MONDAY, [])
    assert not load_preferences(MONDAY).pantry_ingredients


def test_csv_separates_pantry_and_keeps_manual_items():
    prefs = GroceryPreferences(pantry_ingredients=["eggs"], manual_items=[ManualItem(name="eggs", amount="1 carton")])
    buy, have = partition_pantry(groceries(), prefs)
    rows = list(csv.DictReader(io.StringIO(export_csv(buy, prefs.manual_items, have))))
    assert len([row for row in rows if row["Status"] == "Already have—check quantity"]) == 2
    assert any(row["Status"] == "Manual" and row["Amount"] == "1 carton" for row in rows)
    assert not any(row["Status"] == "Quantified" and row["Ingredient or original line"] == "egg" for row in rows)
    assert any(row["Status"] == "Source warning" for row in rows)


def test_grocery_ui_save_move_restore_and_refresh(monkeypatch):
    monkeypatch.setattr("groceries.app.build_grocery_list", lambda plan, recipes: groceries())
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py").run()
    app.sidebar.radio[0].set_value("Meal planner").run()
    next(w for w in app.date_input if w.label == "Choose any date in the week").set_value(MONDAY).run()
    next(w for w in app.text_area if w.label == "Already in my pantry").set_value("eggs, tomatoes")
    next(b for b in app.button if b.label == "Save pantry").click().run()
    assert not app.exception and not app.error
    assert load_preferences(MONDAY).pantry_ingredients == ["eggs", "tomatoes"]
    next(b for b in app.button if b.label == "Move to To buy").click().run()
    assert not app.exception and load_preferences(MONDAY).pantry_buy_keys
    next(b for b in app.button if b.label == "Mark as already have: egg").click().run()
    assert not load_preferences(MONDAY).pantry_buy_keys
    app.run()
    assert parse_names(next(w for w in app.text_area if w.label == "Already in my pantry").value) == ["eggs", "tomatoes"]
    assert len([b for b in app.button if b.label == "Move to To buy"]) == 2


def test_copy_finder_pantry_to_selected_week_without_new_ai_call():
    from recipe_finder.agent import SearchContext
    prefs = GroceryPreferences(hidden_categories={"salt"}, manual_items=[ManualItem(name="rice")])
    save_preferences(MONDAY, prefs)
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py").run()
    app.sidebar.radio[0].set_value("What can I cook?").run()
    app.session_state["pantry_results"] = SearchContext("eggs and tomatoes", [], pantry=["eggs", "tomatoes"], matches=[])
    app.run()
    next(w for w in app.date_input if w.label == "Pantry week — choose any date").set_value(MONDAY).run()
    next(b for b in app.button if b.label == "Save these ingredients as pantry").click().run()
    assert not app.exception and not app.error
    saved = load_preferences(MONDAY)
    assert saved.pantry_ingredients == ["eggs", "tomatoes"]
    assert saved.hidden_categories == {"salt"} and saved.manual_items[0].name == "rice"
    app.sidebar.radio[0].set_value("Meal planner").run()
    next(w for w in app.date_input if w.label == "Choose any date in the week").set_value(MONDAY).run()
    assert parse_names(next(w for w in app.text_area if w.label == "Already in my pantry").value) == ["eggs", "tomatoes"]


def test_to_buy_override_can_override_category_without_becoming_permanent_restore():
    original = groceries()
    prefs = GroceryPreferences(pantry_ingredients=["eggs"])
    _, have = partition_pantry(original, prefs)
    key = have[0][0]
    prefs.pantry_buy_keys.add(key)
    filter_preferences = prefs.model_copy(update={"restored_keys": prefs.restored_keys | prefs.pantry_buy_keys})
    filtered, _ = apply_preferences(original, filter_preferences)
    buy, _ = partition_pantry(filtered, prefs)
    assert buy.items[0].name == "egg"
    assert not prefs.restored_keys
