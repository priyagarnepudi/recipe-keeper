"""Presence-only pantry checks. Never subtract or infer stock quantities."""
import re

from groceries.aggregate import GroceryList
from groceries.preferences import item_key
from groceries.storage import load_preferences, save_preferences
from recipe_finder.matching import identity


def ambiguous(text):
    return bool(re.search(r"\b(?:or|and)\b|[a-z]/[a-z]|&", text.casefold()))


def review_name(item):
    if item.reason.startswith("Recipe is unavailable") or ambiguous(item.original):
        return None
    if item.ingredient_name:
        return None if ambiguous(item.ingredient_name) else item.ingredient_name
    # Only remove known quantity syntax and common preparation prefixes. Require
    # the entire remaining name to match; no substring or fuzzy substitutions.
    text = item.original.casefold().strip()
    text = re.split(r"[,;(]", text, maxsplit=1)[0].strip()
    text = re.sub(r"^(?:some|a little|a pinch of|pinch of|a splash of|splash of)\s+", "", text)
    text = re.sub(r"^(?:\d+(?:\s+\d+/\d+|/\d+|\.\d+)?|[½¼¾⅓⅔⅛⅜⅝⅞])(?:\s*[–-]\s*\d+)?\s+", "", text)
    text = re.sub(r"^(?:tsp\.?|tbsp\.?|teaspoons?|tablespoons?|cups?|grams?|g|kg|oz|pounds?|lbs?|ml|liters?|litres?|l|box|boxes)\s+", "", text)
    text = re.sub(r"^(?:(?:finely|roughly|chopped|minced|blended|grated|diced)\s+)+", "", text)
    text = re.sub(r"\s+(?:to taste|as needed)$", "", text)
    text = re.sub(r":\s*\d+$", "", text)  # 'Eggs: 2'
    return text.strip() or None


def partition_pantry(result, preferences):
    names = {identity(name) for name in preferences.pantry_ingredients}
    buy, review, have = [], [], []
    for kind, items in [("item", result.items), ("review", result.review)]:
        for item in items:
            name = item.name if kind == "item" else review_name(item)
            key = item_key(item, kind)
            if name and not ambiguous(name) and identity(name) in names and key not in preferences.pantry_buy_keys:
                have.append((key, kind, item))
            else:
                (buy if kind == "item" else review).append(item)
    return GroceryList(buy, review, result.warnings), have


def save_pantry(monday, names):
    preferences = load_preferences(monday)
    # Validate before writing; keep exclusions and manual additions intact.
    preferences.pantry_ingredients = names
    preferences.pantry_buy_keys = set()
    save_preferences(monday, preferences)


def parse_names(text):
    return [name.strip() for name in re.split(r"[,\n]", text) if name.strip()]
