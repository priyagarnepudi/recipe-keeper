"""Validated, reviewable additions to a saved week. No model or storage writes."""
import hashlib
import json
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field

from groceries.aggregate import build_grocery_list, format_amount
from groceries.pantry import partition_pantry
from groceries.preferences import apply_preferences
from groceries.storage import GroceryPreferences
from meal_planner.models import MealSlot, WeeklyPlan
from models import Recipe


class PlanProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    additions: list[MealSlot] = Field(default_factory=list, max_length=21)
    summary: str = Field(min_length=1, max_length=1200)


@dataclass
class PlanningContext:
    request: str
    saved: WeeklyPlan
    recipes: list[Recipe]
    preferences: GroceryPreferences
    searched: set[str] = field(default_factory=set)
    inspected: set[str] = field(default_factory=set)
    read_week: bool = False
    preview_signature: str | None = None
    events: list[dict] = field(default_factory=list)


def fingerprint(saved, recipes, preferences):
    value = {"plan": saved.model_dump(mode="json"),
             "recipes": sorted([recipe.model_dump(mode="json") for recipe in recipes], key=lambda r: r["id"]),
             "preferences": json.loads(preferences.model_dump_json())}
    # Sort sets serialized by Pydantic to make fingerprints stable across loads.
    for key in ("hidden_categories", "restored_keys", "pantry_buy_keys"):
        value["preferences"][key] = sorted(value["preferences"][key])
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def merge_proposal(saved, additions, recipes):
    additions = [MealSlot.model_validate(slot.model_dump()) for slot in additions]
    existing = {(slot.day, slot.meal) for slot in saved.slots}
    if any((slot.day, slot.meal) in existing for slot in additions):
        raise ValueError("Proposals can only fill empty meal slots.")
    by_id = {recipe.id: recipe for recipe in recipes}
    for slot in additions:
        recipe = by_id.get(slot.recipe_id)
        if not recipe or not recipe.content or not recipe.content.ingredients or not recipe.content.instructions:
            raise ValueError("Each proposed recipe must have saved ingredients and instructions.")
    return WeeklyPlan(week_start=saved.week_start, slots=[*saved.slots, *additions])


def preview(plan, recipes, preferences):
    requirements = build_grocery_list(plan, recipes)
    filters = preferences.model_copy(update={"restored_keys": preferences.restored_keys | preferences.pantry_buy_keys})
    filtered, excluded = apply_preferences(requirements, filters)
    buy, have = partition_pantry(filtered, preferences)
    return {
        "to_buy": [{"name": item.name, "amount": format_amount(item.low, item.high, item.unit), "preparation": item.preparation} for item in buy.items],
        "needs_review": [{"original": item.original, "reason": item.reason} for item in buy.review],
        "already_have_check_quantity": [item.name if kind == "item" else item.original for _, kind, item in have],
        "manual_purchases": [{"name": item.name, "amount": item.amount} for item in preferences.manual_items],
        "excluded_count": len(excluded), "source_warnings": buy.warnings,
        "quantity_note": "Name-only pantry matches; check stock amounts. Each recipe appearance counts once. No scaling or leftover calculation.",
    }


def plan_signature(plan):
    return json.dumps(sorted([slot.model_dump(mode="json") for slot in plan.slots], key=lambda slot: (slot["day"], slot["meal"])), sort_keys=True)


def accept_proposal(draft):
    """Explicit user-confirmed commit, checked against fresh persisted inputs."""
    import storage
    from groceries.storage import load_preferences
    from meal_planner.storage import load_plan, save_plan
    monday = draft["plan"].week_start
    saved, recipes, preferences = load_plan(monday), storage.list_recipes(), load_preferences(monday)
    if fingerprint(saved, recipes, preferences) != draft["baseline"]:
        raise ValueError("The saved week, recipe library or pantry settings changed. Generate a new proposal before saving.")
    proposal = PlanProposal.model_validate(draft["proposal"].model_dump())
    combined = merge_proposal(saved, proposal.additions, recipes)
    save_plan(combined)
    return combined
