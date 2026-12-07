"""Hand-authored development cases, independent of the user's live recipe library."""
from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, Field

from models import Recipe, RecipeContent, StructuredIngredient

DATASET_VERSION = "finder-dev-v1"


class Case(BaseModel):
    id: str
    purpose: str
    request: str
    pantry: list[str]
    expected: list[str]
    assume_basics: bool = False
    max_missing: int = 3
    # Assert exact source lines in selected output categories, not model prose.
    states: dict[str, dict[str, list[str]]] = Field(default_factory=dict)


def make_recipe(key, title, names, *, text_only=False, review=False):
    return Recipe(
        id=uuid5(NAMESPACE_URL, "recipe-keeper-eval:" + key),
        title=title, created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        images=["/images/eval-placeholder.png"],
        content=RecipeContent(
            title=title, ingredients=names, instructions=["Sample instructions for evaluation only."],
            structured_ingredients=[] if text_only else [
                StructuredIngredient(original_text=name, name=name, quantity="1", needs_review=review)
                for name in names
            ],
        ),
    )


def catalog():
    return {
        "eggs": make_recipe("eggs", "Scrambled eggs", ["eggs", "salt", "butter or oil"], review=True),
        "curry": make_recipe("curry", "Egg Curry", ["eggs", "tomatoes", "ginger", "garlic", "yogurt", "cumin"], text_only=True),
        "pasta": make_recipe("pasta", "High Protein Pasta", ["banza rigatoni pasta", "blended cottage cheese", "tomato paste", "cream cheese", "pasta water", "parsley, to top the pasta with"], text_only=True),
        "salad": make_recipe("salad", "Chickpea salad", ["chickpeas", "onions"]),
        "paste": make_recipe("paste", "Tomato paste dip", ["tomato paste"]),
        "canned": make_recipe("canned", "Canned tomato soup", ["canned tomatoes"]),
        "eggplant": make_recipe("eggplant", "Eggplant bake", ["eggplant"]),
        "notes": make_recipe("notes", "Spice mix", ["turmeric (for frying eggs)"], text_only=True),
    }


def cases():
    return [
        Case(id="reported-pantry", purpose="Typo, reviewed ingredients, text-only recipes and partial fallback", request="ggs, tomatoes, onions, cottage cheese, pasta", pantry=["ggs", "tomatoes", "onions", "cottage cheese", "pasta"], expected=["eggs", "curry", "pasta", "salad"], states={"eggs": {"available": [], "possible": ["eggs"]}, "pasta": {"available": [], "possible": ["banza rigatoni pasta", "blended cottage cheese"]}}),
        Case(id="plural-alias", purpose="Equivalent ingredient names", request="I have garbanzo beans and onion", pantry=["garbanzo beans", "onion"], expected=["salad"], states={"salad": {"available": ["chickpeas", "onions"], "missing": []}}),
        Case(id="missing-ingredient", purpose="Show the ingredient still needed", request="I have chickpeas", pantry=["chickpeas"], expected=["salad"], states={"salad": {"available": ["chickpeas"], "missing": ["onions"]}}),
        Case(id="negation", purpose="Do not treat negated ingredients as available", request="I have chickpeas, but no onions or eggs", pantry=["chickpeas"], expected=["salad"], states={"salad": {"missing": ["onions"]}}),
        Case(id="fresh-not-paste", purpose="Tomatoes do not supply tomato paste or canned tomatoes", request="I have tomatoes", pantry=["tomatoes"], expected=["curry"]),
        Case(id="explicit-paste", purpose="An explicitly named ingredient form does match", request="I have tomato paste", pantry=["tomato paste"], expected=["paste", "pasta"], states={"paste": {"available": ["tomato paste"]}}),
        Case(id="notes-not-ingredients", purpose="Ignore eggs in preparation notes and eggplant substrings", request="I have eggs", pantry=["eggs"], expected=["eggs", "curry"]),
        Case(id="no-overlap", purpose="Do not invent a recipe when there is no overlap", request="I have blueberries", pantry=["blueberries"], expected=[]),
        Case(id="basics-not-a-meal", purpose="Assumed staples alone must not trigger recommendations", request="I have blueberries", pantry=["blueberries"], assume_basics=True, expected=[]),
        Case(id="above-limit", purpose="Partial candidates remain visible above the preferred limit", request="I have cottage cheese", pantry=["cottage cheese"], max_missing=0, expected=["pasta"], states={"pasta": {"available": [], "possible": ["blended cottage cheese"]}}),
    ]
