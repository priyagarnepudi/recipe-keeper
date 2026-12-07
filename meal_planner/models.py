"""Validated weekly plans. Empty slots are represented by no assignment."""
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

MEALS = ("Breakfast", "Lunch", "Dinner")


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


class MealSlot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: date
    meal: Literal["Breakfast", "Lunch", "Dinner"]
    recipe_id: UUID


class WeeklyPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    week_start: date
    slots: list[MealSlot] = Field(default_factory=list, max_length=21)

    @model_validator(mode="after")
    def valid_week_and_slots(self):
        if self.week_start.weekday() != 0:
            raise ValueError("A plan must start on Monday.")
        seen = set()
        for slot in self.slots:
            if not self.week_start <= slot.day <= self.week_start + timedelta(days=6):
                raise ValueError("Meal assignments must belong to the selected week.")
            key = (slot.day, slot.meal)
            if key in seen:
                raise ValueError("Only one recipe can be assigned to a meal slot.")
            seen.add(key)
        return self
