"""Time-of-day (Asia/Kolkata) and optional city-level weather context service.

Uses Open-Meteo (free, no API key) strictly with city-level coordinates, cached in memory
for 15 minutes. Never invents weather and never overrides dietary/allergen/budget/open-hour rules.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.models.user import UserProfile
from app.services.catalog import CatalogService

logger = logging.getLogger(__name__)

CITY_COORDS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "chennai": (13.0827, 80.2707),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "mumbai": (19.0760, 72.8777),
    "pune": (18.5204, 73.8567),
}

_WEATHER_CACHE_TTL_SECONDS = 900.0
_weather_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def reset_weather_cache() -> None:
    _weather_cache.clear()


@dataclass
class MealContext:
    period: str
    label: str
    suggested_cuisines: list[str]
    prompt_hint: str


def get_meal_context(now_ist: datetime) -> MealContext:
    hour = now_ist.hour
    if 6 <= hour < 11:
        return MealContext(
            period="breakfast",
            label="Breakfast",
            suggested_cuisines=["South Indian", "Healthy"],
            prompt_hint="Light South Indian or healthy breakfast options",
        )
    if 11 <= hour < 16:
        return MealContext(
            period="lunch",
            label="Lunch",
            suggested_cuisines=["North Indian", "South Indian", "Biryani"],
            prompt_hint="Satisfying lunch bowls, biryani, or thali",
        )
    if 16 <= hour < 19:
        return MealContext(
            period="evening_snacks",
            label="Evening Snacks",
            suggested_cuisines=["Street Food", "Desserts", "Chinese"],
            prompt_hint="Warm evening snacks or chaat",
        )
    if 19 <= hour < 23:
        return MealContext(
            period="dinner",
            label="Dinner",
            suggested_cuisines=["North Indian", "Biryani", "Chinese"],
            prompt_hint="Hearty dinner options open right now",
        )
    return MealContext(
        period="late_night",
        label="Late Night",
        suggested_cuisines=["Biryani", "Chinese", "Street Food"],
        prompt_hint="Late-night spots with overnight opening hours",
    )


def _describe_wmo_code(code: int | None) -> str:
    if code is None:
        return "unknown"
    if code == 0:
        return "clear"
    if code in (1, 2, 3):
        return "partly_cloudy"
    if code in (45, 48):
        return "foggy"
    if 51 <= code <= 67 or 80 <= code <= 82:
        return "rainy"
    if 95 <= code <= 99:
        return "thunderstorm"
    return "mild"


async def fetch_city_weather(city: str, *, allow_external: bool = True) -> dict[str, Any]:
    key = city.strip().lower()
    coords = CITY_COORDS.get(key)
    if not coords:
        return {
            "available": False,
            "city": city,
            "source": "open-meteo",
            "reason": "No city-level coordinates configured.",
        }

    now_mono = time.monotonic()
    cached = _weather_cache.get(key)
    if cached and (now_mono - cached[0]) < _WEATHER_CACHE_TTL_SECONDS:
        return {**cached[1], "cached": True}

    if not allow_external:
        return {
            "available": False,
            "city": city,
            "source": "open-meteo",
            "reason": "External weather lookup disabled.",
        }

    lat, lng = coords
    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lng}&current=temperature_2m,weather_code,precipitation"
    )
    try:
        async with httpx.AsyncClient(timeout=3.5) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
        current = data.get("current") or {}
        temp_c = current.get("temperature_2m")
        wmo = current.get("weather_code")
        precip = current.get("precipitation")
        condition = _describe_wmo_code(int(wmo) if wmo is not None else None)
        payload = {
            "available": temp_c is not None,
            "city": city,
            "source": "open-meteo",
            "temperature_c": float(temp_c) if temp_c is not None else None,
            "precipitation_mm": float(precip) if precip is not None else 0.0,
            "condition": condition,
            "observed_at": current.get("time"),
            "cached": False,
            "freshness_note": "City-level weather cached for 15 minutes.",
        }
        _weather_cache[key] = (now_mono, payload)
        return payload
    except Exception as exc:
        logger.info("Weather lookup unavailable for %s: %s", city, exc)
        return {
            "available": False,
            "city": city,
            "source": "open-meteo",
            "reason": "Weather service currently unavailable; showing time-based suggestions only.",
        }


def build_recommendation_chips(meal: MealContext, weather: dict[str, Any]) -> list[dict[str, str]]:
    chips: list[dict[str, str]] = [
        {
            "id": f"meal_{meal.period}",
            "label": f"{meal.label} Picks",
            "prompt": f"Suggest safe {meal.label.lower()} dishes open right now",
            "source": "time_ist",
        }
    ]
    if meal.suggested_cuisines:
        c = meal.suggested_cuisines[0]
        chips.append(
            {
                "id": f"cuisine_{c.lower().replace(' ', '_')}",
                "label": f"Top {c}",
                "prompt": f"Show top-rated safe {c} food open now",
                "source": "time_ist",
            }
        )
    if weather.get("available"):
        temp = weather.get("temperature_c")
        cond = str(weather.get("condition") or "")
        if cond in ("rainy", "thunderstorm") or (weather.get("precipitation_mm") or 0) > 0:
            chips.append(
                {
                    "id": "weather_rainy",
                    "label": "Rainy Day Warm Food",
                    "prompt": "Warm comforting snacks or meals for rainy weather",
                    "source": "weather",
                }
            )
        elif isinstance(temp, (int, float)) and temp >= 30:
            chips.append(
                {
                    "id": "weather_hot",
                    "label": "Light & Cool Picks",
                    "prompt": "Light refreshing veg meals or desserts for hot weather",
                    "source": "weather",
                }
            )
    return chips


async def get_context_recommendations(
    *,
    db: Session,
    clock: Clock,
    enforce_open_hours: bool,
    city: str,
    profile: UserProfile | None,
    allow_external_weather: bool = True,
) -> dict[str, Any]:
    now_ist = clock.now_ist()
    meal = get_meal_context(now_ist)
    weather = await fetch_city_weather(city, allow_external=allow_external_weather)
    chips = build_recommendation_chips(meal, weather)

    catalog = CatalogService(db=db, clock=clock, enforce_open_hours=enforce_open_hours)
    safe_matches = catalog.search_restaurants(
        profile=profile,
        city=city,
        cuisine=meal.suggested_cuisines[0] if meal.suggested_cuisines else None,
        open_only=True,
        sort_by="rating_desc",
        limit=4,
    )
    return {
        "city": city,
        "timezone": "Asia/Kolkata",
        "current_time_ist": now_ist.isoformat(),
        "meal": {
            "period": meal.period,
            "label": meal.label,
            "suggested_cuisines": meal.suggested_cuisines,
            "prompt_hint": meal.prompt_hint,
        },
        "weather": weather,
        "chips": chips,
        "safe_restaurant_count": safe_matches.total,
        "suggested_restaurants": [
            {
                "id": r.id,
                "name": r.name,
                "cuisine": r.cuisine,
                "rating": str(r.rating),
                "safe_dish_count": r.safe_dish_count,
                "open_hours": r.open_hours,
            }
            for r in safe_matches.items
        ],
    }
