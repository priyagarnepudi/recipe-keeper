"""Exact arithmetic; conservative name/unit/preparation matching. No model calls."""
from dataclasses import dataclass, field
from fractions import Fraction


def normalize(value):
    return " ".join((value or "").split()).casefold()


# Explicit conventions: US teaspoons/tablespoons; metric weights and volumes;
# avoirdupois weight ounces/pounds. Cups and fluid ounces never convert to mass.
UNITS = {}
for aliases, family, factor, unit in [
    (("tsp", "teaspoon", "teaspoons"), "spoon", 1, "tsp"),
    (("tbsp", "tablespoon", "tablespoons"), "spoon", 3, "tsp"),
    (("g", "gram", "grams"), "mass", 1, "g"),
    (("kg", "kilogram", "kilograms"), "mass", 1000, "g"),
    (("mg", "milligram", "milligrams"), "mass", Fraction(1, 1000), "g"),
    (("ml", "milliliter", "milliliters", "millilitre", "millilitres"), "volume", 1, "ml"),
    (("l", "liter", "liters", "litre", "litres"), "volume", 1000, "ml"),
    (("oz", "ounce", "ounces"), "weight-oz", 1, "oz"),
    (("lb", "lbs", "pound", "pounds"), "weight-oz", 16, "oz"),
    (("cup", "cups"), "cup", 1, "cup"),
    (("clove", "cloves"), "clove", 1, "clove"),
    (("can", "cans"), "can", 1, "can"),
]:
    for alias in aliases:
        UNITS[alias] = (family, Fraction(factor), unit)


def unit_info(unit):
    cleaned = normalize(unit).rstrip(".")
    if not cleaned:
        return "count", Fraction(1), "count"
    return UNITS.get(cleaned, ("literal:" + cleaned, Fraction(1), cleaned))


def format_number(value):
    whole, remainder = divmod(value.numerator, value.denominator)
    if not remainder:
        return str(whole)
    fraction = f"{remainder}/{value.denominator}"
    return f"{whole} {fraction}" if whole else fraction


def format_amount(low, high, unit):
    text = format_number(low)
    if high != low:
        text += "–" + format_number(high)
    return f"{text} {unit}"


@dataclass
class GroceryItem:
    name: str
    preparation: str
    unit: str
    low: Fraction = Fraction(0)
    high: Fraction = Fraction(0)
    sources: list[str] = field(default_factory=list)


@dataclass
class ReviewItem:
    original: str
    reason: str
    sources: list[str] = field(default_factory=list)
    ingredient_name: str | None = None


@dataclass
class GroceryList:
    items: list[GroceryItem]
    review: list[ReviewItem]
    warnings: list[str]


def build_grocery_list(plan, recipes):
    by_id = {recipe.id: recipe for recipe in recipes}
    totals, review, warnings = {}, {}, []
    def flag(key, original, reason, source, ingredient_name=None):
        entry = review.setdefault(key, ReviewItem(original, reason, ingredient_name=ingredient_name))
        entry.sources.append(source)
    for slot in sorted(plan.slots, key=lambda slot: (slot.day, ("Breakfast", "Lunch", "Dinner").index(slot.meal))):
        recipe = by_id.get(slot.recipe_id)
        title = recipe.title if recipe else f"Unavailable recipe {str(slot.recipe_id)[:8]}"
        source = f"{title} · {slot.day:%a %b %d} · {slot.meal}"
        if not recipe or not recipe.content or not recipe.content.ingredients:
            flag((slot.recipe_id, "missing"), title, "Recipe is unavailable or has no extracted ingredient list. Check its screenshots.", source)
            continue
        content = recipe.content
        for warning in content.warnings:
            message = f"{title}: {warning}"
            if message not in warnings:
                warnings.append(message)
        if not content.structured_ingredients:
            for index, original in enumerate(content.ingredients):
                flag((slot.recipe_id, index), original, "Not structured. Open this recipe and use Structure ingredients, or check this line manually.", source)
            continue
        for index, ingredient in enumerate(content.structured_ingredients):
            if ingredient.needs_review or ingredient.quantity is None or not ingredient.name:
                reason = ingredient.review_note or "Structured ingredient is marked for review."
                if ingredient.quantity is None:
                    reason = "Quantity not specified. " + reason
                flag((slot.recipe_id, index), ingredient.original_text, reason, source, ingredient.name)
                continue
            family, factor, unit = unit_info(ingredient.unit)
            key = (normalize(ingredient.name), family, normalize(ingredient.preparation))
            entry = totals.setdefault(key, GroceryItem(ingredient.name, ingredient.preparation or "", unit))
            entry.low += Fraction(ingredient.quantity) * factor
            entry.high += Fraction(ingredient.quantity_max or ingredient.quantity) * factor
            entry.sources.append(source)
    return GroceryList(
        items=sorted(totals.values(), key=lambda item: (normalize(item.name), item.unit, normalize(item.preparation))),
        review=list(review.values()), warnings=warnings,
    )
