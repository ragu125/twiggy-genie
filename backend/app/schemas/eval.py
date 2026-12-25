from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.profile import DietType, normalize_allergens


class EvalTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: DietType = DietType.nonveg
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="Bengaluru", min_length=2, max_length=60)
    budget: int | None = Field(default=None, gt=0, le=1_000_000, description="Budget in INR")

    @field_validator("allergens")
    @classmethod
    def _clean_allergens(cls, value: list[str]) -> list[str]:
        return normalize_allergens(value)

    @field_validator("city")
    @classmethod
    def _clean_city(cls, value: str) -> str:
        return value.strip()


class EvalTokenResponse(BaseModel):
    token: str
