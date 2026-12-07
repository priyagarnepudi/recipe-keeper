import pytest
from pydantic_ai import models as ai_models
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

import storage
from demo import seed
from evals import planning
from meal_planner.agent import create_planning_agent
import meal_planner.agent as planner


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA", tmp_path / "private")
    monkeypatch.setattr(ai_models, "ALLOW_MODEL_REQUESTS", False)
    monkeypatch.setattr(planner, "configure_observability", lambda: None)


def test_demo_seeding_is_separate_idempotent_and_complete(tmp_path):
    folder = tmp_path / "demo"
    seed(folder)
    old = storage.DATA
    storage.DATA = folder
    first = storage.list_recipes()
    storage.DATA = old
    seed(folder)
    storage.DATA = folder
    second = storage.list_recipes()
    assert len(second) == 4
    assert {recipe.id for recipe in first} == {recipe.id for recipe in second}
    assert all(recipe.content.instructions and recipe.content.structured_ingredients for recipe in second)
    assert all(storage.image_path(recipe.images[0]).exists() for recipe in second)
    storage.DATA = old
    assert not old.exists()
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "keep.txt").write_text("private data")
    with pytest.raises(ValueError, match="empty"):
        seed(occupied)


def test_planning_eval_uses_real_agent_with_simulated_tools_and_no_business_writes():
    chosen = planning.recipes()[1]
    addition = {"day": planning.MONDAY.isoformat(), "meal": "Dinner", "recipe_id": str(chosen.id)}
    step = 0
    def model(messages, info):
        nonlocal step
        step += 1
        name, args = [
            ("get_week_plan", {}), ("search_recipes", {}),
            ("get_recipe_details", {"recipe_id": str(chosen.id)}),
            ("preview_grocery_list", {"additions": [addition]}),
            (info.output_tools[0].name, {"additions": [addition], "summary": "Dinner proposed."}),
        ][step - 1]
        return ModelResponse(parts=[ToolCallPart(name, args)])
    report = planning.run_case("one-dinner", agent=create_planning_agent(FunctionModel(model)))
    assert report["passed"] and all(report["checks"].values())
    assert not (storage.DATA / "meal_plans.sqlite3").exists()
    assert len(list((storage.DATA / "evaluations" / "planning").glob("*.json"))) == 1


def test_failed_planning_eval_is_not_quality_failure(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("PROVIDER_PRIVATE_MESSAGE")
    monkeypatch.setattr(planning, "propose_meals", fail)
    report = planning.run_case("one-dinner")
    assert report["passed"] is None and report["error_type"] == "RuntimeError"
    assert "PROVIDER_PRIVATE_MESSAGE" not in str(report)
