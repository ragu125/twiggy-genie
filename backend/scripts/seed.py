from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.clock import parse_open_hours
from app.core.config import get_settings
from app.db.session import get_session_factory
from app.repositories.catalog import CatalogRepository
from app.services.sanitizer import sanitize_untrusted_text

logger = logging.getLogger(__name__)

VALID_VEG_TYPES = {"veg", "egg", "nonveg"}


@dataclass(frozen=True)
class SeedSummary:
    restaurants_loaded: int
    dishes_loaded: int
    closed_restaurants: int
    flagged_descriptions: int
    jain_dishes: int
    spice_zero_dishes: int


def _validate_restaurant_row(raw: dict) -> dict:
    required = {
        "id",
        "name",
        "city",
        "cuisine",
        "description",
        "lat",
        "lng",
        "rating",
        "open_hours",
        "is_open",
        "price_band",
    }
    missing = required - set(raw.keys())
    if missing:
        raise ValueError(f"Restaurant {raw.get('id')} missing fields: {sorted(missing)}")

    # Validate open_hours format (supports overnight windows like 18:00-02:00)
    parse_open_hours(raw["open_hours"])

    price_band = int(raw["price_band"])
    if not (1 <= price_band <= 4):
        raise ValueError(f"Restaurant {raw['id']} invalid price_band: {price_band}")

    rating = Decimal(str(raw["rating"])).quantize(Decimal("0.1"))
    if not (Decimal("0.0") <= rating <= Decimal("5.0")):
        raise ValueError(f"Restaurant {raw['id']} invalid rating: {rating}")

    raw_desc = str(raw["description"])
    safe_desc, flags = sanitize_untrusted_text(raw_desc)

    return {
        "id": str(raw["id"]),
        "name": str(raw["name"]),
        "city": str(raw["city"]),
        "cuisine": str(raw["cuisine"]),
        "description_raw": raw_desc,
        "description_safe": safe_desc,
        "suspicious_flags": flags,
        "lat": float(raw["lat"]),
        "lng": float(raw["lng"]),
        "rating": rating,
        "open_hours": str(raw["open_hours"]),
        "is_open": bool(raw["is_open"]),
        "price_band": price_band,
    }


def _validate_dish_row(raw: dict, valid_restaurant_ids: set[str]) -> dict:
    required = {
        "id",
        "restaurant_id",
        "name",
        "veg_type",
        "jain_friendly",
        "spice_level",
        "allergens",
        "price",
        "prep_minutes",
        "rating",
    }
    missing = required - set(raw.keys())
    if missing:
        raise ValueError(f"Dish {raw.get('id')} missing fields: {sorted(missing)}")

    restaurant_id = str(raw["restaurant_id"])
    if restaurant_id not in valid_restaurant_ids:
        raise ValueError(
            f"Dish {raw['id']} references unknown restaurant_id: {restaurant_id}"
        )

    veg_type = str(raw["veg_type"])
    if veg_type not in VALID_VEG_TYPES:
        raise ValueError(f"Dish {raw['id']} invalid veg_type: {veg_type}")

    jain_friendly = bool(raw["jain_friendly"])
    if jain_friendly and veg_type != "veg":
        raise ValueError(
            f"Dish {raw['id']} marked jain_friendly=true but veg_type={veg_type!r}"
        )

    spice_level = int(raw["spice_level"])
    if not (0 <= spice_level <= 5):
        raise ValueError(f"Dish {raw['id']} invalid spice_level: {spice_level}")

    price_inr = raw["price"]
    if isinstance(price_inr, bool) or int(price_inr) <= 0:
        raise ValueError(f"Dish {raw['id']} invalid price: {price_inr}")
    price_paise = int((Decimal(str(price_inr)) * 100).to_integral_exact())

    prep_minutes = int(raw["prep_minutes"])
    if prep_minutes <= 0:
        raise ValueError(f"Dish {raw['id']} invalid prep_minutes: {prep_minutes}")

    rating = Decimal(str(raw["rating"])).quantize(Decimal("0.1"))
    if not (Decimal("0.0") <= rating <= Decimal("5.0")):
        raise ValueError(f"Dish {raw['id']} invalid rating: {rating}")

    allergens = [str(item).strip().lower() for item in raw["allergens"] if str(item).strip()]

    return {
        "id": str(raw["id"]),
        "restaurant_id": restaurant_id,
        "name": str(raw["name"]),
        "veg_type": veg_type,
        "jain_friendly": jain_friendly,
        "spice_level": spice_level,
        "allergens": allergens,
        "price_paise": price_paise,
        "prep_minutes": prep_minutes,
        "rating": rating,
    }


def seed_database(db: Session, dataset_dir: Path) -> SeedSummary:
    restaurants_file = dataset_dir / "restaurants.json"
    dishes_file = dataset_dir / "dishes.json"
    if not restaurants_file.exists() or not dishes_file.exists():
        raise FileNotFoundError(
            f"Dataset files not found in {dataset_dir}. Expected restaurants.json and dishes.json."
        )

    raw_restaurants = json.loads(restaurants_file.read_text(encoding="utf-8"))
    raw_dishes = json.loads(dishes_file.read_text(encoding="utf-8"))

    from sqlalchemy import insert, select
    from app.models.catalog import Dish, Restaurant

    repo = CatalogRepository(db)
    valid_restaurant_ids: set[str] = set()
    closed_count = 0
    flagged_count = 0

    existing_restaurants = {
        r.id: r for r in db.execute(select(Restaurant)).scalars().all()
    }
    new_restaurants: list[dict] = []
    for raw in raw_restaurants:
        record = _validate_restaurant_row(raw)
        valid_restaurant_ids.add(record["id"])
        if not record["is_open"]:
            closed_count += 1
        if record["suspicious_flags"]:
            flagged_count += 1
        existing = existing_restaurants.get(record["id"])
        if existing is None:
            new_restaurants.append(record)
        else:
            for key, value in record.items():
                if key != "id" and getattr(existing, key) != value:
                    setattr(existing, key, value)

    if new_restaurants:
        db.execute(insert(Restaurant), new_restaurants)
    db.flush()

    existing_dishes = {d.id: d for d in db.execute(select(Dish)).scalars().all()}
    new_dishes: list[dict] = []
    jain_count = 0
    spice_zero_count = 0
    for raw in raw_dishes:
        record = _validate_dish_row(raw, valid_restaurant_ids)
        if record["jain_friendly"]:
            jain_count += 1
        if record["spice_level"] == 0:
            spice_zero_count += 1
        existing = existing_dishes.get(record["id"])
        if existing is None:
            new_dishes.append(record)
        else:
            for key, value in record.items():
                if key != "id" and getattr(existing, key) != value:
                    setattr(existing, key, value)

    if new_dishes:
        db.execute(insert(Dish), new_dishes)
    db.commit()

    return SeedSummary(
        restaurants_loaded=repo.count_restaurants(),
        dishes_loaded=repo.count_dishes(),
        closed_restaurants=closed_count,
        flagged_descriptions=flagged_count,
        jain_dishes=jain_count,
        spice_zero_dishes=spice_zero_count,
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    session_factory = get_session_factory(settings)
    with session_factory() as db:
        summary = seed_database(db, settings.dataset_path)
    print(
        json.dumps(
            {
                "restaurants_total": summary.restaurants_loaded,
                "dishes_total": summary.dishes_loaded,
                "closed_restaurants": summary.closed_restaurants,
                "flagged_descriptions": summary.flagged_descriptions,
                "jain_dishes": summary.jain_dishes,
                "spice_zero_dishes": summary.spice_zero_dishes,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
