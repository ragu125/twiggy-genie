from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.catalog import DishResponse, RestaurantSummaryResponse


class MCPRestaurantWithDishes(BaseModel):
    restaurant: RestaurantSummaryResponse
    matching_dishes: list[DishResponse] = Field(
        default_factory=list,
        description="Up to 5 matching safe dishes from this restaurant with canonical dish IDs, prices (paise & INR), and ETA.",
    )


class MCPSearchRestaurantsOutput(BaseModel):
    ok: bool = True
    currency: str = "INR"
    price_unit_note: str = "All *_paise fields are exact integer paise (INR * 100); *_rupees fields are formatted INR decimals."
    trust_boundary: str = "untrusted_catalog_data"
    items: list[MCPRestaurantWithDishes]
    total: int
    limit: int
    offset: int
    message: str | None = None


class MCPGetMenuOutput(BaseModel):
    ok: bool = True
    currency: str = "INR"
    trust_boundary: str = "untrusted_catalog_data"
    restaurant: RestaurantSummaryResponse
    items: list[DishResponse]
    total: int
    filtered_out_count: int
    limit: int
    offset: int
    message: str | None = None


class MCPCartItemOutput(BaseModel):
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


class MCPPriceBreakdownOutput(BaseModel):
    currency: str = "INR"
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


class MCPCartOutput(BaseModel):
    ok: bool = True
    currency: str = "INR"
    cart_id: UUID
    cart_version: int
    restaurant_id: str | None
    restaurant_name: str | None
    restaurant_city: str | None
    restaurant_is_open: bool | None
    items: list[MCPCartItemOutput]
    pricing: MCPPriceBreakdownOutput
    prep_minutes: int | None
    travel_minutes: int | None
    eta_minutes: int | None
    eta_method: str | None
    delivery_address: str | None
    active_confirmation_valid: bool
    updated_at: datetime


class MCPPreviewOrderOutput(BaseModel):
    ok: bool = True
    currency: str = "INR"
    confirmation_id: str
    expires_at: datetime
    cart_version: int
    restaurant_id: str
    restaurant_name: str
    restaurant_city: str
    items: list[MCPCartItemOutput]
    pricing: MCPPriceBreakdownOutput
    delivery_address: str
    delivery_lat: float | None
    delivery_lng: float | None
    prep_minutes: int
    travel_minutes: int
    eta_minutes: int
    eta_method: str
    prep_aggregation: str
    requires_high_value_confirm: bool
    high_value_challenge: str | None = None
    consent_notice: str


class MCPOrderItemOutput(BaseModel):
    dish_id: str
    dish_name_snapshot: str
    unit_price_paise: int
    unit_price_rupees: Decimal
    quantity: int
    line_total_paise: int
    line_total_rupees: Decimal


class MCPOrderStatusEventOutput(BaseModel):
    from_status: str | None
    to_status: str
    note: str | None
    created_at: datetime


class MCPOrderOutput(BaseModel):
    ok: bool = True
    currency: str = "INR"
    id: UUID
    order_number: str
    restaurant_id: str
    restaurant_name: str | None
    status: str
    cancellable: bool
    pricing: MCPPriceBreakdownOutput
    prep_minutes: int
    travel_minutes: int
    eta_minutes: int
    delivery_address: str
    cancel_reason: str | None
    cancelled_at: datetime | None
    items: list[MCPOrderItemOutput]
    status_history: list[MCPOrderStatusEventOutput]
    created_at: datetime
    updated_at: datetime
