from __future__ import annotations

import math
from dataclasses import dataclass

from app.core.clock import Clock, is_restaurant_orderable
from app.models.catalog import Restaurant

EARTH_RADIUS_KM = 6371.0
PREP_AGGREGATION_STRATEGY = "max_item_prep"
LOCALITY_SAME_CITY_TRAVEL_MINUTES = 15
LOCALITY_CROSS_CITY_TRAVEL_MINUTES = 45
MIN_HAVERSINE_TRAVEL_MINUTES = 8
MAX_HAVERSINE_TRAVEL_MINUTES = 45


def is_valid_coord(lat: float | None, lng: float | None) -> bool:
    if lat is None or lng is None:
        return False
    return -90.0 <= float(lat) <= 90.0 and -180.0 <= float(lng) <= 180.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(dlng / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


@dataclass(frozen=True)
class DeliveryEstimate:
    distance_km: float | None
    prep_minutes: int
    travel_minutes: int
    eta_minutes: int
    eta_method: str
    prep_aggregation: str


def estimate_travel_minutes(
    *,
    restaurant: Restaurant,
    delivery_lat: float | None,
    delivery_lng: float | None,
    delivery_city: str | None,
) -> tuple[int, float | None, str]:
    """Return (travel_minutes, distance_km_or_none, method).

    Uses Haversine distance when both restaurant and delivery coordinates are valid.
    Otherwise falls back to a deterministic locality-based approximation without
    fabricating missing dataset/user coordinates.
    """
    if is_valid_coord(restaurant.lat, restaurant.lng) and is_valid_coord(
        delivery_lat, delivery_lng
    ):
        dist = haversine_km(
            float(restaurant.lat),
            float(restaurant.lng),
            float(delivery_lat),  # type: ignore[arg-type]
            float(delivery_lng),  # type: ignore[arg-type]
        )
        raw_minutes = round(6.0 + dist * 3.5)
        clamped = max(MIN_HAVERSINE_TRAVEL_MINUTES, min(MAX_HAVERSINE_TRAVEL_MINUTES, raw_minutes))
        return int(clamped), round(dist, 3), "haversine"

    if delivery_city and delivery_city.strip().lower() == restaurant.city.strip().lower():
        return LOCALITY_SAME_CITY_TRAVEL_MINUTES, None, "locality_same_city"
    return LOCALITY_CROSS_CITY_TRAVEL_MINUTES, None, "locality_cross_city"


def compute_delivery_eta(
    *,
    restaurant: Restaurant,
    prep_minutes_list: list[int],
    delivery_lat: float | None,
    delivery_lng: float | None,
    delivery_city: str | None,
) -> DeliveryEstimate:
    if not prep_minutes_list:
        raise ValueError("prep_minutes_list cannot be empty")
    prep_minutes = int(max(prep_minutes_list))
    travel_minutes, distance_km, method = estimate_travel_minutes(
        restaurant=restaurant,
        delivery_lat=delivery_lat,
        delivery_lng=delivery_lng,
        delivery_city=delivery_city,
    )
    return DeliveryEstimate(
        distance_km=distance_km,
        prep_minutes=prep_minutes,
        travel_minutes=travel_minutes,
        eta_minutes=prep_minutes + travel_minutes,
        eta_method=method,
        prep_aggregation=PREP_AGGREGATION_STRATEGY,
    )


def check_restaurant_availability(
    *,
    restaurant: Restaurant,
    clock: Clock,
    enforce_open_hours: bool,
) -> tuple[bool, str | None]:
    return is_restaurant_orderable(
        is_open=restaurant.is_open,
        open_hours=restaurant.open_hours,
        clock=clock,
        enforce_open_hours=enforce_open_hours,
    )
