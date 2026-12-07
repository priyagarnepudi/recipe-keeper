"""Conservative category filters; ambiguous names remain on the shopping list."""
import hashlib
import json
import re

from groceries.aggregate import GroceryList, normalize

CATEGORIES = {"salt": "Hide salt", "spices": "Hide spices", "oils": "Hide oils", "water": "Hide cooking water"}
NAMES = {
    "salt": {"salt", "sea salt", "table salt", "kosher salt", "pink salt", "rock salt"},
    "spices": {"spice", "spices", "cumin", "cumin seeds", "cumin powder", "ground cumin", "jeera", "jeera powder", "coriander powder", "ground coriander", "coriander seeds", "dhaniya powder", "turmeric", "turmeric powder", "paprika", "smoked paprika", "chilli powder", "chili powder", "red chilli powder", "red chili powder", "kashmiri red chilli powder", "cayenne pepper", "black pepper", "black pepper powder", "pepper powder", "peppercorns", "garam masala", "cinnamon", "cinnamon powder", "cloves", "cardamom", "cardamom pods", "elaichi", "mustard seeds", "fenugreek seeds", "hing", "asafoetida", "bay leaf", "bay leaves"},
    "oils": {"oil", "olive oil", "extra virgin olive oil", "vegetable oil", "cooking oil", "neutral oil", "canola oil", "sunflower oil", "sesame oil", "mustard oil", "peanut oil", "avocado oil", "coconut oil"},
    "water": {"water", "pasta water", "reserved pasta water", "cooking water", "reserved cooking water", "hot water", "warm water", "cold water", "boiling water"},
}


def category_for(name):
    cleaned = normalize(name)
    return next((category for category, names in NAMES.items() if cleaned in names), None)


def review_category(item):
    if re.search(r"\b(?:or|and)\b|[a-z]/[a-z]", normalize(item.original)):
        return None
    if item.ingredient_name:
        return category_for(item.ingredient_name)
    if item.reason.startswith("Recipe is unavailable"):
        return None
    # Only strip a leading amount/unit and common amount qualifiers; then require
    # a complete exact name. 'Salt and flour', 'oil-packed tomatoes', pasta and
    # coconut water must never match merely because they contain a keyword.
    text = normalize(item.original)
    text = re.sub(r"^(?:some|a little|a pinch of|pinch of|a splash of|splash of)\s+", "", text)
    text = re.sub(r"^(?:\d+(?:\s+\d+/\d+|/\d+|\.\d+)?|[½¼¾⅓⅔⅛⅜⅝⅞])(?:\s*[–-]\s*\d+)?\s+", "", text)
    text = re.sub(r"^(?:tsp\.?|tbsp\.?|teaspoons?|tablespoons?|cups?|grams?|g|ml|liters?|litres?|l)\s+", "", text)
    text = re.sub(r"(?:,?\s+(?:to taste|as needed)|\s*\((?:to taste|as needed)\))$", "", text)
    return category_for(text.strip())


def item_key(item, kind):
    fields = [kind, normalize(item.name), normalize(item.unit), normalize(item.preparation)] if kind == "item" else [kind, item.original, sorted(item.sources)]
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()


def apply_preferences(result, preferences):
    included, review, excluded = [], [], []
    for kind, items in [("item", result.items), ("review", result.review)]:
        for item in items:
            category = category_for(item.name) if kind == "item" else review_category(item)
            key = item_key(item, kind)
            if category in preferences.hidden_categories and key not in preferences.restored_keys:
                excluded.append((key, category, kind, item))
            else:
                (included if kind == "item" else review).append(item)
    return GroceryList(included, review, result.warnings), excluded
