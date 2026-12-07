"""Deterministic availability checks; no quantity or substitution inference."""
import re
from dataclasses import dataclass, field

from groceries.preferences import category_for
from models import Recipe


ALIASES = {
    "tomatoes": "tomato", "onions": "onion", "potatoes": "potato",
    "eggs": "egg", "ggs": "egg", "carrots": "carrot", "chickpeas": "chickpea",
    "garbanzo beans": "chickpea", "garbanzo bean": "chickpea",
    "scallions": "spring onion", "scallion": "spring onion",
    "spring onions": "spring onion", "cilantro": "coriander leaves",
}


def clean(value):
    return " ".join(value.casefold().split())


def identity(value):
    name = clean(value)
    return ALIASES.get(name, name)


@dataclass
class Match:
    recipe: Recipe
    available: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    uncertain: list[str] = field(default_factory=list)
    assumed: list[str] = field(default_factory=list)
    possible: list[str] = field(default_factory=list)
    text_only: bool = False
    beyond_limit: bool = False


def searchable(recipe):
    content = recipe.content
    return bool(content and content.ingredients and content.instructions)


# Form words prevent unsafe lexical matches such as tomato -> tomato paste.
FORMS = {"paste", "sauce", "powder", "flour", "oil", "butter", "cream",
         "cheese", "juice", "water", "seeds", "flakes", "canned", "dried", "frozen"}


def words(value):
    return re.findall(r"[a-z]+", clean(value))


def possible_name_match(source, pantry):
    """Lexical candidate only, never evidence of an exact ingredient match."""
    # Alternatives and mixed ingredient rows require review as a whole.
    if re.search(r"\b(?:or|and)\b|[a-z]/[a-z]|&", clean(source)):
        return False
    # Compare the ingredient head, not serving notes or parenthetical uses:
    # 'parsley, to top pasta' isn't pasta; turmeric for frying eggs isn't eggs.
    head = re.split(r"[,;(]", source, maxsplit=1)[0]
    source_words = [identity(word) for word in words(head)]
    pantry_words = [identity(word) for word in words(pantry)]
    if not pantry_words:
        return False
    required_forms = set(source_words) & FORMS
    if not required_forms <= set(pantry_words):
        return False
    size = len(pantry_words)
    return any(source_words[index:index + size] == pantry_words for index in range(len(source_words) - size + 1))


def find_matches(recipes, pantry, assume_basics=False, max_missing=3, include_partial=True):
    names = {identity(name) for name in pantry}
    matches = []
    for recipe in recipes:
        if not searchable(recipe):
            continue
        match = Match(recipe, text_only=not bool(recipe.content.structured_ingredients))
        if match.text_only:
            for line in recipe.content.ingredients:
                if any(possible_name_match(line, name) for name in pantry):
                    match.possible.append(line)
                else:
                    match.uncertain.append(line)
        for row in recipe.content.structured_ingredients:
            # Ambiguous alternatives and reviewed uncertainties cannot count as
            # definitely available, even when one word happens to match.
            ambiguous = row.name and re.search(r"\b(?:or|and)\b|/", row.name)
            if not row.name or ambiguous:
                match.uncertain.append(row.original_text)
            elif assume_basics and category_for(row.name) in {"salt", "spices", "oils", "water"}:
                match.assumed.append(row.original_text)
            elif identity(row.name) in names:
                (match.possible if row.needs_review else match.available).append(row.original_text)
            elif any(possible_name_match(row.name, name) for name in pantry):
                match.possible.append(row.original_text)
            elif row.needs_review:
                match.uncertain.append(row.original_text)
            else:
                match.missing.append(row.original_text)
        # At least one actual pantry match is required; basics alone don't qualify.
        match.beyond_limit = len(match.missing) + len(match.uncertain) > max_missing
        if (match.available or match.possible) and (include_partial or not match.beyond_limit):
            matches.append(match)
    matches.sort(key=lambda item: (
        item.beyond_limit,
        -(len(item.available) + len(item.possible)),
        -(len(item.available) + len(item.possible)) / max(1, len(item.recipe.content.ingredients) - len(item.assumed)),
        len(item.missing) + len(item.uncertain), -len(item.available),
        item.recipe.title.casefold(), str(item.recipe.id),
    ))
    return matches[:5]
