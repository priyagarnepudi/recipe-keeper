"""Local operational records without prompts, recipe content or credentials."""
import json
from datetime import datetime, timezone
from uuid import uuid4

import storage


def save_event(record):
    folder = storage.DATA / "monitoring"
    folder.mkdir(parents=True, exist_ok=True)
    safe = {key: record.get(key) for key in ["operation", "status", "model", "elapsed_seconds", "input_tokens", "output_tokens", "error_type", "tools"]}
    safe.update(id=str(uuid4()), created_at=datetime.now(timezone.utc).isoformat())
    with (folder / (safe["id"] + ".json")).open("x") as file:
        json.dump(safe, file, indent=2)
    return safe


def list_events(limit=20):
    events = []
    for path in (storage.DATA / "monitoring").glob("*.json"):
        try:
            events.append(json.loads(path.read_text()))
        except (OSError, ValueError):
            continue
    return sorted(events, key=lambda e: e["created_at"], reverse=True)[:limit]


def smoke_check():
    """Exercise real instrumentation with a simulated model and demo inputs."""
    import os
    import logfire
    from dotenv import load_dotenv
    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from pydantic_ai.models.function import FunctionModel
    from evals.planning import recipes, MONDAY
    from groceries.storage import GroceryPreferences
    from meal_planner.agent import create_planning_agent, propose_meals
    from meal_planner.models import MealSlot, WeeklyPlan
    load_dotenv()
    if not os.getenv("LOGFIRE_TOKEN"):
        raise ValueError("Configure LOGFIRE_TOKEN locally before running the remote smoke check.")
    collection = recipes()
    addition = MealSlot(day=MONDAY, meal="Dinner", recipe_id=collection[1].id)
    step = 0
    def model(messages, info):
        nonlocal step
        step += 1
        name, args = [
            ("get_week_plan", {}), ("search_recipes", {}),
            ("get_recipe_details", {"recipe_id": str(addition.recipe_id)}),
            ("preview_grocery_list", {"additions": [addition.model_dump(mode="json")]}),
            (info.output_tools[0].name, {"additions": [addition.model_dump(mode="json")], "summary": "Instrumentation smoke check; simulated model and demo data."}),
        ][step - 1]
        return ModelResponse(parts=[ToolCallPart(name, args)])
    from extraction import configure_observability
    configure_observability()
    with logfire.span("recipe keeper monitoring smoke", simulated_model=True):
        result = propose_meals("Instrumentation smoke check using demo data", WeeklyPlan(week_start=MONDAY), collection, GroceryPreferences(), agent=create_planning_agent(FunctionModel(model)))
    flushed = logfire.force_flush(timeout_millis=15000)
    return {"simulated_model": True, "tools_completed": [event["name"] for event in result["telemetry"]["tools"]], "flush_completed": flushed}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke-check", action="store_true", help="Send demo-only simulated-agent traces to your configured Logfire project; no OpenAI call.")
    args = parser.parse_args()
    if args.smoke_check:
        print(json.dumps(smoke_check(), indent=2))
    else:
        print(json.dumps(list_events(), indent=2))
