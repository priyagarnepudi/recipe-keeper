"""Development cases for read-only, multi-tool meal proposals."""
import json
from datetime import date, datetime, timezone
from time import perf_counter
from uuid import NAMESPACE_URL, uuid4, uuid5

import streamlit as st

import storage
from demo import demo_contents
from groceries.storage import GroceryPreferences
from meal_planner.agent import INSTRUCTIONS, propose_meals
from meal_planner.models import MealSlot, WeeklyPlan
from models import Recipe

VERSION = "planning-dev-v1"
MONDAY = date(2026, 11, 30)


def recipes():
    return [Recipe(id=uuid5(NAMESPACE_URL, content.title), title=content.title,
                   created_at=datetime(2026, 1, 1, tzinfo=timezone.utc), images=["/images/demo.png"], content=content)
            for content in demo_contents()]


CASES = {
    "one-dinner": {"request": "Suggest one dinner on an empty day. Use a saved recipe and preview groceries.", "count": 1},
    "three-distinct-dinners": {"request": "Suggest three different dinners on empty days. Use saved recipes and preview groceries.", "count": 3},
    "preserve-existing": {"request": "Suggest one dinner on an empty day. Keep the existing Monday dinner unchanged and preview groceries.", "count": 1, "existing": True},
}


def run_case(case_id, agent=None):
    case = CASES[case_id]
    collection = recipes()
    saved = WeeklyPlan(week_start=MONDAY, slots=[MealSlot(day=MONDAY, meal="Dinner", recipe_id=collection[0].id)] if case.get("existing") else [])
    prefs = GroceryPreferences(pantry_ingredients=["eggs", "tomatoes", "onions", "pasta", "cottage cheese"])
    record = {"id": str(uuid4()), "version": VERSION, "case_id": case_id, "request": case["request"],
              "created_at": datetime.now(timezone.utc).isoformat(), "instructions": INSTRUCTIONS,
              "inputs": {"saved": saved.model_dump(mode="json"), "preferences": json.loads(prefs.model_dump_json()), "recipes": [recipe.model_dump(mode="json") for recipe in collection]},
              "error_type": None}
    start = perf_counter()
    try:
        draft = propose_meals(case["request"], saved, collection, prefs, agent=agent)
        additions = draft["proposal"].additions
        tools = {event["name"] for event in draft["telemetry"]["tools"] if event["status"] == "ok"}
        checks = {"requested_count": len(additions) == case["count"],
                  "dinner_slots": all(slot.meal == "Dinner" for slot in additions),
                  "distinct_recipes": len({slot.recipe_id for slot in additions}) == len(additions),
                  "existing_preserved": all(slot in draft["plan"].slots for slot in saved.slots),
                  "four_tools_used": {"get_week_plan", "search_recipes", "get_recipe_details", "preview_grocery_list"} <= tools}
        record.update(checks=checks, passed=all(checks.values()), proposal=draft["proposal"].model_dump(mode="json"), preview=draft["preview"], telemetry=draft["telemetry"])
    except Exception as error:
        record.update(error_type=type(error).__name__, passed=None)
    record["elapsed_seconds"] = round(perf_counter() - start, 3)
    folder = storage.DATA / "evaluations" / "planning"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / (record["id"] + ".json")).open("x") as file:
        json.dump(record, file, indent=2)
    return record


def render():
    import os
    st.header("Meal-planning evaluations")
    st.info("Small development set using hand-authored demo recipes, independent of your saved library. These checks validate workflow behavior, not dietary suitability or overall model accuracy.")
    selected = st.selectbox("Planning evaluation case", list(CASES))
    st.write(CASES[selected]["request"])
    st.caption("One paid planning run on fixed inputs. Checks requested count, dinner slots, distinct recipes, preservation and use of all four tools. Recipe IDs, dates, collisions and exact preview agreement are also enforced by production validation. It does not save a meal plan.")
    if st.button("Run planning eval (paid)", disabled=not os.getenv("OPENAI_API_KEY")):
        with st.spinner("Evaluating the planning workflow…"):
            result = run_case(selected)
        st.session_state.planning_eval_id = result["id"]
    reports = []
    for path in (storage.DATA / "evaluations" / "planning").glob("*.json"):
        try:
            reports.append(json.loads(path.read_text()))
        except (OSError, ValueError):
            continue
    reports.sort(key=lambda report: report["created_at"], reverse=True)
    if reports:
        by_id = {report["id"]: report for report in reports}
        if st.session_state.get("planning_eval_id") not in by_id:
            st.session_state.planning_eval_id = reports[0]["id"]
        key = st.selectbox("Planning evaluation run", list(by_id), key="planning_eval_id", format_func=lambda key: f"{by_id[key]['case_id']} · {key[:8]}")
        result = by_id[key]
        st.write("ERROR" if result["passed"] is None else ("PASS" if result["passed"] else "FAIL"))
        st.json(result)
        st.download_button("Download planning eval", json.dumps(result, indent=2), file_name=f"planning-{key}.json", mime="application/json")
    else:
        st.caption("No planning evaluations run yet.")
