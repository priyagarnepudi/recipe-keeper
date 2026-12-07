"""Four read-only tools used by the planning agent."""
from contextlib import contextmanager
from time import perf_counter
from uuid import UUID

import logfire
from pydantic_ai import ModelRetry, RunContext

from meal_planner.models import MealSlot
from meal_planner.proposal import PlanningContext, merge_proposal, preview, plan_signature
from recipe_finder.matching import find_matches, searchable


@contextmanager
def traced(ctx, name):
    start = perf_counter()
    event = {"name": name, "status": "ok"}
    try:
        with logfire.span("planner tool", tool_name=name):
            yield
    except Exception as error:
        event.update(status="error", error_type=type(error).__name__)
        raise
    finally:
        event["elapsed_seconds"] = round(perf_counter() - start, 3)
        ctx.deps.events.append(event)


def get_week_plan(ctx: RunContext[PlanningContext]) -> dict:
    """Read the selected saved week and its pantry. Never changes assignments."""
    with traced(ctx, "get_week_plan"):
        ctx.deps.read_week = True
        return {"week_start": ctx.deps.saved.week_start.isoformat(),
                "existing_slots": [slot.model_dump(mode="json") for slot in ctx.deps.saved.slots],
                "pantry": ctx.deps.preferences.pantry_ingredients,
                "rule": "Only propose empty slots in this Monday-Sunday week. Pantry names do not guarantee sufficient quantities."}


def search_recipes(ctx: RunContext[PlanningContext], query: str = "") -> list[dict]:
    """Find saved candidates using the week's pantry; optional title/cuisine/tag text filter."""
    with traced(ctx, "search_recipes"):
        if len(query) > 120:
            raise ModelRetry("Use a short recipe, cuisine or tag search.")
        recipes = [recipe for recipe in ctx.deps.recipes if searchable(recipe)]
        if query.strip():
            terms = query.casefold().split()
            recipes = [recipe for recipe in recipes if all(term in " ".join([recipe.title, recipe.content.cuisine or "", *recipe.content.tags]).casefold() for term in terms)]
        pantry = ctx.deps.preferences.pantry_ingredients
        matches = find_matches(recipes, pantry, max_missing=3) if pantry else []
        by_id = {match.recipe.id: match for match in matches}
        selected = [match.recipe for match in matches] if pantry else sorted(recipes, key=lambda recipe: (recipe.title.casefold(), str(recipe.id)))[:12]
        ctx.deps.searched.update(str(recipe.id) for recipe in selected)
        return [{"recipe_id": str(recipe.id), "title": recipe.title, "cuisine": recipe.content.cuisine,
                 "tags": recipe.content.tags, "warnings": recipe.content.warnings,
                 "pantry_overlap": len(by_id[recipe.id].available) + len(by_id[recipe.id].possible) if recipe.id in by_id else None,
                 "uncertain_ingredients": len(by_id[recipe.id].uncertain) if recipe.id in by_id else None}
                for recipe in selected]


def get_recipe_details(ctx: RunContext[PlanningContext], recipe_id: UUID) -> dict:
    """Inspect a retrieved candidate's saved ingredients, steps and warnings."""
    with traced(ctx, "get_recipe_details"):
        recipe = next((recipe for recipe in ctx.deps.recipes if recipe.id == recipe_id), None)
        if str(recipe_id) not in ctx.deps.searched or recipe is None:
            raise ModelRetry("Search for a recipe before inspecting its ID. Use only returned IDs.")
        ctx.deps.inspected.add(str(recipe_id))
        return {"recipe_id": str(recipe.id), **recipe.content.model_dump()}


def preview_grocery_list(ctx: RunContext[PlanningContext], additions: list[MealSlot]) -> dict:
    """Validate additions and preview groceries for the entire saved-plus-proposed week."""
    with traced(ctx, "preview_grocery_list"):
        if not ctx.deps.read_week or any(str(slot.recipe_id) not in ctx.deps.inspected for slot in additions):
            raise ModelRetry("Read the week, search and inspect each proposed recipe before previewing.")
        try:
            combined = merge_proposal(ctx.deps.saved, additions, ctx.deps.recipes)
        except ValueError as error:
            raise ModelRetry(str(error)) from None
        ctx.deps.preview_signature = plan_signature(combined)
        return preview(combined, ctx.deps.recipes, ctx.deps.preferences)
