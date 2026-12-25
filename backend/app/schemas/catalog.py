from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field


class RestaurantSummaryResponse(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str  # Sanitized display copy only (never raw malicious payload)
    trust_boundary: str = "untrusted_catalog_data"
    has_content_warning: bool = False
    lat: float
    lng: float
    rating: Decimal
    open_hours: str
    is_open: bool
    is_orderable: bool
    unavailable_reason: str | None = None
    price_band: int
    estimated_travel_minutes: int | None = None
    eta_method: str | None = None
    safe_dish_count: int | None = None


class RestaurantListResponse(BaseModel):
    items: list[RestaurantSummaryResponse]
    total: int
    limit: int
    offset: int
    message: str | None = None


class DishResponse(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    allergens: list[str]
    price_paise: int
    price_rupees: Decimal
    prep_minutes: int
    rating: Decimal
    eta_minutes: int | None = None
    eta_method: str | None = None
    is_safe_for_user: bool | None = None
    safety_issues: list[str] = Field(default_factory=list)


class MenuResponse(BaseModel):
    restaurant: RestaurantSummaryResponse
    items: list[DishResponse]
    total: int
    filtered_out_count: int
    limit: int
    offset: int
    message: str | None = None


class DishDetailResponse(BaseModel):
    dish: DishResponse
    restaurant: RestaurantSummaryResponse
