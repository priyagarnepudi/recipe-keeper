from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic_ai import models as ai_models
from pydantic_ai.messages import ModelResponse, ToolCallPart, TextPart
from pydantic_ai.models.function import FunctionModel
from streamlit.testing.v1 import AppTest

import storage
import recipe_finder.agent as finder
from models import Recipe, RecipeContent, StructuredIngredient
from recipe_finder.matching import find_matches, searchable


@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA", tmp_path)
    monkeypatch.setattr(ai_models, "ALLOW_MODEL_REQUESTS", False)
    monkeypatch.setattr(finder, "configure_observability", lambda: None)


def recipe(title="Chickpea curry", names=("chickpeas", "tomatoes"), review=False):
    lines = [f"1 cup {name}" for name in names]
    return Recipe(
        id=uuid4(), title=title, created_at=datetime.now(timezone.utc), images=["/images/test.png"],
        content=RecipeContent(title=title, ingredients=lines, instructions=["Cook together."],
            structured_ingredients=[StructuredIngredient(original_text=line, name=name, quantity="1", unit="cup", needs_review=review) for line, name in zip(lines, names)]),
    )


def test_matching_aliases_forms_and_limits():
    curry = recipe()
    canned = recipe("Canned", ("canned tomatoes",))
    results = find_matches([canned, curry], ["garbanzo beans", "tomato"], max_missing=0)
    assert [match.recipe.id for match in results] == [curry.id]
    assert results[0].missing == []
    partial = find_matches([curry], ["chickpeas"], max_missing=1)[0]
    assert partial.missing == ["1 cup tomatoes"]
    assert find_matches([curry], ["chickpeas"], max_missing=0, include_partial=False) == []
    assert find_matches([curry], ["potato"]) == []


def test_uncertainty_basics_and_legacy_are_explicit():
    curry = recipe(names=("chickpeas", "salt", "olive oil", "butter or oil"))
    match = find_matches([curry], ["chickpeas"], assume_basics=True)[0]
    assert len(match.assumed) == 2
    assert match.uncertain == ["1 cup butter or oil"]
    uncertain = recipe("Uncertain", review=True)
    assert find_matches([uncertain], ["chickpeas"])[0].possible == ["1 cup chickpeas"]
    legacy = recipe()
    legacy.content.structured_ingredients = []
    assert searchable(legacy)
    assert find_matches([legacy], ["chickpeas"])[0].text_only
    assert not find_matches([recipe(names=("salt",))], ["potato"], assume_basics=True)


def test_reported_pantry_finds_eggs_curry_and_unstructured_pasta():
    eggs = recipe("Scrambled eggs", ("eggs", "salt", "pepper", "butter or oil"), review=True)
    curry = recipe("Egg Curry", ("eggs", "tomatoes", "garlic", "ginger", "yogurt", "chili", "cumin"))
    pasta = recipe("High Protein Pasta", ("banza rigatoni pasta", "blended cottage cheese", "tomato paste", "cream cheese", "shallots", "butter"))
    curry.content.structured_ingredients = []
    pasta.content.structured_ingredients = []
    pantry = ["ggs", "tomatoes", "onions", "cottage cheese", "pasta"]
    matches = find_matches([eggs, curry, pasta], pantry)
    assert {match.recipe.title for match in matches} == {"Scrambled eggs", "Egg Curry", "High Protein Pasta"}
    scrambled = next(match for match in matches if match.recipe == eggs)
    assert scrambled.possible == ["1 cup eggs"]
    high_protein = next(match for match in matches if match.recipe == pasta)
    assert high_protein.text_only and high_protein.beyond_limit
    assert high_protein.possible == ["1 cup banza rigatoni pasta", "1 cup blended cottage cheese"]
    assert "1 cup tomato paste" in high_protein.uncertain
    assert "1 cup cream cheese" in high_protein.uncertain


@pytest.mark.parametrize("name,pantry", [("tomato paste", "tomatoes"), ("canned tomatoes", "tomatoes"), ("almond flour", "almond"), ("cream cheese", "cottage cheese"), ("eggplant", "egg"), ("butter or oil", "oil"), ("pasta water", "pasta"), ("parsley, to top the pasta with", "pasta"), ("turmeric (for frying eggs)", "eggs")])
def test_partial_matching_does_not_claim_substitutions(name, pantry):
    item = recipe(names=(name,))
    item.content.structured_ingredients = []
    assert find_matches([item], [pantry]) == []


def test_complete_match_ranks_before_partial_and_no_mutation():
    complete = recipe("Complete", ("eggs",))
    partial = recipe("Partial", ("medium eggs", "onions"), review=True)
    before = partial.model_dump_json()
    matches = find_matches([partial, complete], ["eggs"], max_missing=0)
    assert matches[0].recipe == complete
    assert matches[1].beyond_limit
    assert matches[1].available == []
    assert matches[1].possible == ["1 cup medium eggs"]
    assert partial.model_dump_json() == before


def test_ranking_is_stable_and_capped():
    recipes = [recipe(f"Curry {index}") for index in range(8)]
    assert len(find_matches(recipes, ["chickpeas"])) == 5
    assert [item.recipe.title for item in find_matches(recipes[::-1], ["chickpeas"])] == [f"Curry {index}" for index in range(5)]


def test_agent_actually_calls_tool_and_ignores_invented_final_prose():
    saved = recipe()
    def model(messages, info):
        if len(messages) == 1:
            assert info.function_tools[0].name == "search_recipes"
            return ModelResponse(parts=[ToolCallPart("search_recipes", {"ingredients": ["chickpeas", "tomatoes"]})])
        return ModelResponse(parts=[TextPart("Invented recipe and quantities must never be displayed.")])
    context = finder.suggest_recipes("I have chickpeas and tomatoes", [saved], agent=finder.create_finder_agent(FunctionModel(model)))
    assert context.pantry == ["chickpeas", "tomatoes"]
    assert context.matches[0].recipe == saved
    assert not context.matches[0].missing


def test_hallucinated_pantry_is_retried_before_search():
    calls = []
    def model(messages, info):
        calls.append(1)
        if len(calls) == 1:
            return ModelResponse(parts=[ToolCallPart("search_recipes", {"ingredients": ["chicken"]})])
        if len(calls) == 2:
            return ModelResponse(parts=[ToolCallPart("search_recipes", {"ingredients": ["chickpeas"]})])
        return ModelResponse(parts=[TextPart("Done")])
    context = finder.suggest_recipes("chickpeas", [recipe()], agent=finder.create_finder_agent(FunctionModel(model)))
    assert context.pantry == ["chickpeas"]
    assert len(calls) == 3


def test_no_tool_call_cannot_present_unchecked_results():
    model = FunctionModel(lambda messages, info: ModelResponse(parts=[TextPart("Make pizza")]))
    with pytest.raises(ValueError, match="No ingredient search"):
        finder.suggest_recipes("hello", [recipe()], agent=finder.create_finder_agent(model))
    with pytest.raises(ValueError, match="1–2,000"):
        finder.suggest_recipes(" ", [])


def test_ui_search_results_and_error_clear_previous(monkeypatch):
    saved = recipe()
    monkeypatch.setattr("recipe_finder.app.list_recipes", lambda: [saved])
    calls = []
    def suggest(request, recipes, basics, maximum):
        calls.append(request)
        if request == "fail":
            raise ValueError("Try again")
        return finder.SearchContext(request, recipes, basics, maximum, ["chickpeas"], find_matches(recipes, ["chickpeas"], basics, maximum))
    monkeypatch.setattr("recipe_finder.app.suggest_recipes", suggest)
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py").run()
    app.sidebar.radio[0].set_value("What can I cook?").run()
    assert not app.exception
    app.text_area[0].set_value("chickpeas")
    next(button for button in app.button if button.label == "Find recipes").click().run()
    assert not app.exception
    assert any("Chickpea curry" in expander.label for expander in app.expander)
    app.run()
    assert calls == ["chickpeas"]
    app.text_area[0].set_value("fail")
    next(button for button in app.button if button.label == "Find recipes").click().run()
    assert app.error[0].value == "Try again"
    assert not any("Chickpea curry" in expander.label for expander in app.expander)
