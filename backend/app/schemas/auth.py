from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.schemas.profile import DietType, ProfileResponse, normalize_allergens


class SignupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)
    city: str = Field(default="Bengaluru", min_length=2, max_length=60)
    diet: DietType = DietType.nonveg
    allergens: list[str] = Field(default_factory=list)
    budget: int | None = Field(default=None, gt=0, le=1_000_000, description="Budget in INR")
    default_address: str | None = Field(default=None, max_length=500)

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()

    @field_validator("full_name", "city")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("allergens")
    @classmethod
    def _clean_allergens(cls, value: list[str]) -> list[str]:
        return normalize_allergens(value)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(min_length=16, max_length=512)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: datetime
    profile: ProfileResponse | None = None


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse
