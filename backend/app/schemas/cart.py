from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AddCartItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=1, le=50)
    replace_dish_id: str | None = Field(default=None, min_length=1, max_length=16)
    expected_version: int | None = Field(default=None, ge=1)


class UpdateCartItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(ge=0, le=50)
    expected_version: int | None = Field(default=None, ge=1)


class PriceBreakdownResponse(BaseModel):
    subtotal_paise: int
    tax_paise: int
    delivery_fee_paise: int
    total_paise: int
    subtotal_rupees: Decimal
    tax_rupees: Decimal
    delivery_fee_rupees: Decimal
    total_rupees: Decimal
    budget_paise: int | None = None
    remaining_budget_paise: int | None = None
    requires_high_value_confirm: bool = False


class CartItemResponse(BaseModel):
    dish_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    unit_price_paise: int
    unit_price_rupees: Decimal
    quantity: int
    line_total_paise: int
    line_total_rupees: Decimal
    prep_minutes: int


class CartResponse(BaseModel):
    cart_id: UUID
    cart_version: int
    restaurant_id: str | None
    restaurant_name: str | None
    restaurant_city: str | None
    restaurant_is_open: bool | None
    items: list[CartItemResponse]
    pricing: PriceBreakdownResponse
    prep_minutes: int | None
    travel_minutes: int | None
    eta_minutes: int | None
    eta_method: str | None
    delivery_address: str | None
    active_confirmation_valid: bool
    updated_at: datetime
