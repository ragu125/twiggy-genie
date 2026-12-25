from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.cart import CartItemResponse, PriceBreakdownResponse


class PreviewOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delivery_address: str | None = Field(default=None, min_length=3, max_length=500)
    delivery_lat: float | None = Field(default=None, ge=-90, le=90)
    delivery_lng: float | None = Field(default=None, ge=-180, le=180)
    max_budget: int | None = Field(
        default=None, gt=0, le=1_000_000, description="Optional stricter spending limit in INR"
    )


class PreviewOrderResponse(BaseModel):
    confirmation_id: str
    expires_at: datetime
    cart_version: int
    restaurant_id: str
    restaurant_name: str
    restaurant_city: str
    items: list[CartItemResponse]
    pricing: PriceBreakdownResponse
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


class ConfirmHighValueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(min_length=1, max_length=256)
    high_value_challenge: str = Field(min_length=1, max_length=256)


class ConfirmHighValueResponse(BaseModel):
    confirmation_id: str
    high_value_confirmed: bool
    high_value_confirmed_at: datetime
    total_paise: int
    total_rupees: Decimal


class PlaceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str | None = Field(default=None, max_length=256)


class CancelOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)


class OrderItemResponse(BaseModel):
    dish_id: str
    dish_name_snapshot: str
    unit_price_paise: int
    unit_price_rupees: Decimal
    quantity: int
    line_total_paise: int
    line_total_rupees: Decimal


class OrderStatusEventResponse(BaseModel):
    from_status: str | None
    to_status: str
    note: str | None
    created_at: datetime


class OrderSummaryResponse(BaseModel):
    id: UUID
    order_number: str
    restaurant_id: str
    restaurant_name: str | None
    status: str
    total_paise: int
    total_rupees: Decimal
    eta_minutes: int
    remaining_eta_minutes: int | None = None
    tracking_mode: str = "simulated"
    item_count: int
    created_at: datetime
    updated_at: datetime


class OrderDetailResponse(BaseModel):
    id: UUID
    order_number: str
    user_id: UUID
    restaurant_id: str
    restaurant_name: str | None
    status: str
    cancellable: bool
    pricing: PriceBreakdownResponse
    prep_minutes: int
    travel_minutes: int
    eta_minutes: int
    remaining_eta_minutes: int | None = None
    tracking_mode: str = "simulated"
    delivery_address: str
    delivery_lat: float
    delivery_lng: float
    cancel_reason: str | None
    cancelled_at: datetime | None
    items: list[OrderItemResponse]
    status_history: list[OrderStatusEventResponse]
    created_at: datetime
    updated_at: datetime


class OrderListResponse(BaseModel):
    items: list[OrderSummaryResponse]
    total: int
    limit: int
    offset: int
