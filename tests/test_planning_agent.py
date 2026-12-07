from datetime import date, timedelta
from pathlib import Path

import pytest
from pydantic_ai import models as ai_models
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from streamlit.testing.v1 import AppTest

import storage
from evals.finder.dataset import catalog
from groceries.storage import GroceryPreferences, load_preferences, save_preferences
from meal_planner import agent as planner
from meal_planner.models import MealSlot, WeeklyPlan
from meal_planner.proposal import PlanProposal, accept_proposal, fingerprint, merge_proposal, preview
from meal_planner.storage import load_plan, save_plan
from monitoring import list_events

MONDAY = date(2026, 11, 30)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA", tmp_path)
    monkeypatch.setattr(storage, "list_recipes", lambda: list(catalog().values()))
    monkeypatch.setattr(ai_models, "ALLOW_MODEL_REQUESTS", False)
    monkeypatch.setattr(planner, "configure_observability", lambda: None)


def slot(day=MONDAY, key="salad"):
    return MealSlot(day=day, meal="Dinner", recipe_id=catalog()[key].id)


def tool_model(addition, bad_final=False):
    calls = []
    def model(messages, info):
        calls.append(1)
        step = len(calls)
        args = addition.model_dump(mode="json")
        if step == 1:
            assert {tool.name for tool in info.function_tools} == {"get_week_plan", "search_recipes", "get_recipe_details", "preview_grocery_list"}
            return ModelResponse(parts=[ToolCallPart("get_week_plan", {})])
        if step == 2:
            return ModelResponse(parts=[ToolCallPart("search_recipes", {})])
        if step == 3:
            return ModelResponse(parts=[ToolCallPart("get_recipe_details", {"recipe_id": str(addition.recipe_id)})])
        if step == 4:
            return ModelResponse(parts=[ToolCallPart("preview_grocery_list", {"additions": [args]})])
        if step == 5 and bad_final:
            args["day"] = (addition.day + timedelta(days=1)).isoformat()
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"additions": [args], "summary": "One dinner proposed; check quantities."})])
    return FunctionModel(model), calls


def test_real_four_tool_loop_no_business_writes_and_usage():
    model, calls = tool_model(slot())
    saved = WeeklyPlan(week_start=MONDAY)
    prefs = GroceryPreferences(pantry_ingredients=["chickpeas"])
    draft = planner.propose_meals("Suggest one dinner", saved, list(catalog().values()), prefs, agent=planner.create_planning_agent(model))
    assert draft["proposal"].additions == [slot()]
    assert not saved.slots and not load_plan(MONDAY).slots
    assert len(calls) == 5
    assert [event["name"] for event in draft["telemetry"]["tools"]] == ["get_week_plan", "search_recipes", "get_recipe_details", "preview_grocery_list"]
    assert draft["telemetry"]["input_tokens"] is not None
    assert draft["preview"]["already_have_check_quantity"] == ["chickpeas"]
    assert draft["preview"]["to_buy"][0]["name"] == "onions"
    record = list_events()[0]
    assert record["status"] == "ok"
    assert "Suggest one dinner" not in str(record)
    assert "chickpeas" not in str(record)


def test_unpreviewed_final_output_is_retried():
    model, calls = tool_model(slot(), bad_final=True)
    draft = planner.propose_meals("One dinner", WeeklyPlan(week_start=MONDAY), list(catalog().values()), GroceryPreferences(), agent=planner.create_planning_agent(model))
    assert len(calls) == 6 and draft["proposal"].additions == [slot()]


def test_validation_rejects_collisions_dates_unknown_ids_and_duplicates():
    recipes = list(catalog().values())
    saved = WeeklyPlan(week_start=MONDAY, slots=[slot()])
    with pytest.raises(ValueError, match="empty"):
        merge_proposal(saved, [slot()], recipes)
    with pytest.raises(ValueError):
        merge_proposal(saved, [slot(MONDAY + timedelta(days=7))], recipes)
    with pytest.raises(ValueError):
        merge_proposal(WeeklyPlan(week_start=MONDAY), [slot(), slot()], recipes)
    with pytest.raises(ValueError, match="saved ingredients"):
        merge_proposal(WeeklyPlan(week_start=MONDAY), [slot()], [])


def draft_for(saved, prefs=None):
    prefs = prefs or GroceryPreferences()
    recipes = list(catalog().values())
    addition = slot(MONDAY + timedelta(days=1))
    return {"proposal": PlanProposal(additions=[addition], summary="A dinner proposal"),
            "plan": merge_proposal(saved, [addition], recipes), "preview": preview(merge_proposal(saved, [addition], recipes), recipes, prefs),
            "baseline": fingerprint(saved, recipes, prefs), "request": "One dinner"}


def test_accept_preserves_existing_and_rejects_repeat_or_stale_pantry():
    saved = WeeklyPlan(week_start=MONDAY, slots=[slot()])
    save_plan(saved)
    draft = draft_for(saved)
    accepted = accept_proposal(draft)
    assert accepted.slots == [slot(), slot(MONDAY + timedelta(days=1))]
    with pytest.raises(ValueError, match="changed"):
        accept_proposal(draft)
    fresh = draft_for(WeeklyPlan(week_start=MONDAY))
    save_plan(WeeklyPlan(week_start=MONDAY))
    save_preferences(MONDAY, GroceryPreferences(pantry_ingredients=["onions"]))
    with pytest.raises(ValueError, match="changed"):
        accept_proposal(fresh)


def test_failure_logs_safe_error_without_request_or_provider_message():
    class Failure:
        def run_sync(self, *args, **kwargs):
            raise RuntimeError("DO_NOT_SAVE_PROVIDER_SECRET")
    with pytest.raises(RuntimeError):
        planner.propose_meals("PRIVATE_REQUEST", WeeklyPlan(week_start=MONDAY), [], GroceryPreferences(), agent=Failure())
    record = list_events()[0]
    assert record["error_type"] == "RuntimeError" and record["status"] == "error"
    assert "DO_NOT_SAVE" not in str(record) and "PRIVATE_REQUEST" not in str(record)


def test_ui_generation_requires_confirm_and_updates_manual_selectors(monkeypatch):
    calls = []
    def fake(request, saved, recipes, prefs):
        calls.append(request)
        return draft_for(saved, prefs)
    monkeypatch.setenv("OPENAI_API_KEY", "offline")
    monkeypatch.setattr("meal_planner.assistant.propose_meals", fake)
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py").run()
    app.sidebar.radio[0].set_value("Meal planner").run()
    next(widget for widget in app.date_input if widget.label == "Choose any date in the week").set_value(MONDAY).run()
    next(widget for widget in app.text_area if widget.label == "Meal planning request").set_value("One dinner")
    next(button for button in app.button if button.label == "Generate meal proposal").click().run()
    assert not app.exception and not load_plan(MONDAY).slots
    app.run()
    assert calls == ["One dinner"]
    next(button for button in app.button if button.label == "Save proposed meals").click().run()
    assert not app.exception and not app.error
    assert load_plan(MONDAY).slots == [slot(MONDAY + timedelta(days=1))]
    assert app.selectbox(key=f"plan_{MONDAY + timedelta(days=1)}_Dinner").value == str(catalog()["salad"].id)
