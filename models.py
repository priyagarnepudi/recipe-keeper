from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from fractions import Fraction


class RecipeDraft(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=120)


class Recipe(RecipeDraft):
    id: UUID
    created_at: datetime
    images: list[str] = Field(min_length=1, max_length=12)
    content: "RecipeContent | None" = None


def parse_amount(value):
    """Canonical exact rational text. Unknown amounts remain null, not zero."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise ValueError("Enter a positive number or fraction, or leave the amount blank.")
    text = str(value).strip()
    for symbol, replacement in {"½": "1/2", "¼": "1/4", "¾": "3/4", "⅓": "1/3", "⅔": "2/3", "⅛": "1/8", "⅜": "3/8", "⅝": "5/8", "⅞": "7/8"}.items():
        text = text.replace(symbol, " " + replacement)
    parts = text.split()
    try:
        if len(parts) == 2 and parts[0].isdigit() and "/" in parts[1]:
            fraction = Fraction(parts[1])
            if not 0 < fraction < 1:
                raise ValueError()
            amount = Fraction(parts[0]) + fraction
        elif len(parts) == 1:
            amount = Fraction(parts[0])
        else:
            raise ValueError()
        if amount <= 0:
            raise ValueError()
    except (ValueError, ZeroDivisionError, OverflowError):
        raise ValueError("Enter a positive number or fraction, or leave the amount blank.") from None
    return str(amount)


class StructuredIngredient(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    original_text: str = Field(min_length=1, description="Exact unchanged original ingredient line")
    name: str | None = Field(default=None, description="Ingredient identity, retaining distinctions such as fresh or canned")
    quantity: str | None = Field(default=None, description="Exact amount as numeric or fraction text; lower bound for a range; null if unknown")
    quantity_max: str | None = Field(default=None, description="Upper bound for a range, otherwise null")
    unit: str | None = None
    preparation: str | None = None
    needs_review: bool = True
    review_note: str | None = None

    @field_validator("quantity", "quantity_max", mode="before")
    @classmethod
    def exact_amount(cls, value):
        return parse_amount(value)

    @field_validator("name", "unit", "preparation", "review_note", mode="before")
    @classmethod
    def empty_to_none(cls, value):
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def range_and_uncertainty(self):
        if self.quantity_max is not None:
            if self.quantity is None or Fraction(self.quantity_max) < Fraction(self.quantity):
                raise ValueError("A range needs a lower amount and an upper amount no smaller than it.")
        if not self.name or self.quantity is None:
            self.needs_review = True
        return self


class RecipeContent(BaseModel):
    """Source-grounded extraction; missing information is explicit."""
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=120)
    servings: str | None = None
    ingredients: list[str] = Field(default_factory=list, description="Original ingredient lines, including quantities and preparation")
    structured_ingredients: list[StructuredIngredient] = Field(default_factory=list)
    instructions: list[str] = Field(default_factory=list, description="Cooking steps in order")
    cuisine: str | None = None
    tags: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list, description="Unreadable or missing information; possible conflicts or unrelated screenshots")

    @model_validator(mode="after")
    def original_lines_match(self):
        if self.structured_ingredients and [item.original_text for item in self.structured_ingredients] != self.ingredients:
            raise ValueError("Structured rows must preserve every original ingredient line in order.")
        return self


Recipe.model_rebuild()
