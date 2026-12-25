from __future__ import annotations

from datetime import datetime
from enum import Enum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DietType(str, Enum):
    veg = "veg"
    jain = "jain"
    eggetarian = "eggetarian"
    nonveg = "nonveg"


def normalize_allergens(values: list[str] | None) -> list[str]:
    if not values:
        return []
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in values:
        item = raw.strip().lower()
        if not item:
            continue
        if len(item) > 40:
            raise ValueError("Allergen name must be <= 40 characters.")
        if item not in seen:
            seen.add(item)
            cleaned.append(item)
    return cleaned


class ProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    diet: DietType
    allergens: list[str]
    city: str
    budget_paise: int | None
    budget_rupees: int | None = None
    default_address: str | None
    default_lat: float | None
    default_lng: float | None
    created_at: datetime
    updated_at: datetime


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: DietType | None = None
    allergens: list[str] | None = None
    city: str | None = Field(default=None, min_length=2, max_length=60)
    budget: int | None = Field(default=None, gt=0, le=1_000_000, description="Budget in INR")
    default_address: str | None = Field(default=None, max_length=500)
    default_lat: float | None = Field(default=None, ge=-90, le=90)
    default_lng: float | None = Field(default=None, ge=-180, le=180)

    @field_validator("allergens")
    @classmethod
    def _clean_allergens(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return normalize_allergens(value)

    @field_validator("city")
    @classmethod
    def _clean_city(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip()
