from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.errors import NotFoundError
from app.models.catalog import Dish, Restaurant
from app.models.user import UserProfile
from app.schemas.catalog import (
    DishDetailResponse,
    DishResponse,
    MenuResponse,
    RestaurantListResponse,
    RestaurantSummaryResponse,
)
from app.services.delivery import (
    check_restaurant_availability,
    estimate_travel_minutes,
)
from app.services.guardrails import (
    check_allergen_compatibility,
    check_diet_compatibility,
    evaluate_dish_safety,
    resolve_effective_allergens,
    resolve_effective_diet,
)
from app.services.pricing import paise_to_rupees, rupees_to_paise


def _to_restaurant_summary(
    *,
    restaurant: Restaurant,
    clock: Clock,
    enforce_open_hours: bool,
    delivery_lat: float | None = None,
    delivery_lng: float | None = None,
    delivery_city: str | None = None,
    safe_dish_count: int | None = None,
) -> RestaurantSummaryResponse:
    orderable, unavail_reason = check_restaurant_availability(
        restaurant=restaurant,
        clock=clock,
        enforce_open_hours=enforce_open_hours,
    )
    travel_min, _dist, method = estimate_travel_minutes(
        restaurant=restaurant,
        delivery_lat=delivery_lat,
        delivery_lng=delivery_lng,
        delivery_city=delivery_city,
    )
    # Never expose description_raw to clients/agents; serve sanitized display copy only.
    return RestaurantSummaryResponse(
        id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        description=restaurant.description_safe,
        trust_boundary="untrusted_catalog_data",
        has_content_warning=bool(restaurant.suspicious_flags),
        lat=restaurant.lat,
        lng=restaurant.lng,
        rating=restaurant.rating,
        open_hours=restaurant.open_hours,
        is_open=restaurant.is_open,
        is_orderable=orderable,
        unavailable_reason=unavail_reason,
        price_band=restaurant.price_band,
        estimated_travel_minutes=travel_min,
        eta_method=method,
        safe_dish_count=safe_dish_count,
    )


def _to_dish_response(
    *,
    dish: Dish,
    restaurant: Restaurant,
    profile: UserProfile | None,
    clock: Clock,
    enforce_open_hours: bool,
    extra_allergens: list[str] | None = None,
    request_diet: str | None = None,
    delivery_lat: float | None = None,
    delivery_lng: float | None = None,
    delivery_city: str | None = None,
) -> DishResponse:
    travel_min, _dist, method = estimate_travel_minutes(
        restaurant=restaurant,
        delivery_lat=delivery_lat,
        delivery_lng=delivery_lng,
        delivery_city=delivery_city,
    )
    issues = evaluate_dish_safety(
        dish=dish,
        restaurant=restaurant,
        profile=profile,
        clock=clock,
        enforce_open_hours=enforce_open_hours,
        extra_allergens=extra_allergens,
        request_diet=request_diet,
        check_availability=True,
    )
    return DishResponse(
        id=dish.id,
        restaurant_id=dish.restaurant_id,
        name=dish.name,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=list(dish.allergens or []),
        price_paise=dish.price_paise,
        price_rupees=paise_to_rupees(dish.price_paise),
        prep_minutes=dish.prep_minutes,
        rating=dish.rating,
        eta_minutes=int(dish.prep_minutes) + travel_min,
        eta_method=method,
        is_safe_for_user=len(issues) == 0,
        safety_issues=issues,
    )


class CatalogService:
    def __init__(self, db: Session, clock: Clock, enforce_open_hours: bool) -> None:
        self.db = db
        self.clock = clock
        self.enforce_open_hours = enforce_open_hours

    def search_restaurants(
        self,
        *,
        profile: UserProfile | None = None,
        city: str | None = None,
        name: str | None = None,
        cuisine: str | None = None,
        dish_name: str | None = None,
        diet: str | None = None,
        allergens: list[str] | None = None,
        jain_only: bool = False,
        min_price: int | None = None,
        max_price: int | None = None,
        min_rating: float | None = None,
        min_spice: int | None = None,
        max_spice: int | None = None,
        max_eta_minutes: int | None = None,
        open_only: bool = True,
        sort_by: str = "rating_desc",
        limit: int = 20,
        offset: int = 0,
    ) -> RestaurantListResponse:
        stmt = select(Restaurant)
        effective_city = city.strip() if city else None
        if effective_city:
            stmt = stmt.where(Restaurant.city.ilike(effective_city))
        if name:
            # Escape LIKE wildcards so searches match literally without unexpected expansion
            escaped_name = (
                name.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            stmt = stmt.where(Restaurant.name.ilike(f"%{escaped_name}%", escape="\\"))
        if cuisine:
            escaped_cuisine = (
                cuisine.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            stmt = stmt.where(Restaurant.cuisine.ilike(f"%{escaped_cuisine}%", escape="\\"))
        if min_rating is not None:
            stmt = stmt.where(Restaurant.rating >= min_rating)

        restaurants = self.db.execute(stmt).scalars().all()
        if not restaurants:
            return RestaurantListResponse(
                items=[],
                total=0,
                limit=limit,
                offset=offset,
                message="No matching restaurants found for the specified filters.",
            )

        rest_ids = [r.id for r in restaurants]
        dishes = (
            self.db.execute(select(Dish).where(Dish.restaurant_id.in_(rest_ids))).scalars().all()
        )
        dishes_by_rest: dict[str, list[Dish]] = {rid: [] for rid in rest_ids}
        for dish in dishes:
            dishes_by_rest[dish.restaurant_id].append(dish)

        effective_diet = resolve_effective_diet(
            profile.diet if profile is not None else "nonveg",
            "jain" if jain_only else diet,
        )
        effective_allergens = resolve_effective_allergens(
            profile.allergens if profile is not None else [],
            allergens,
        )
        min_paise = rupees_to_paise(min_price) if min_price is not None else None
        max_paise = rupees_to_paise(max_price) if max_price is not None else None

        delivery_lat = profile.default_lat if profile else None
        delivery_lng = profile.default_lng if profile else None
        delivery_city = effective_city or (profile.city if profile else None)

        dish_level_filter_active = any(
            [
                dish_name is not None,
                diet is not None,
                jain_only,
                bool(allergens),
                min_paise is not None,
                max_paise is not None,
                min_spice is not None,
                max_spice is not None,
                max_eta_minutes is not None,
                profile is not None,
            ]
        )

        summaries: list[RestaurantSummaryResponse] = []
        for rest in restaurants:
            orderable, _ = check_restaurant_availability(
                restaurant=rest,
                clock=self.clock,
                enforce_open_hours=self.enforce_open_hours,
            )
            if open_only and not orderable:
                continue

            travel_min, _dist, _method = estimate_travel_minutes(
                restaurant=rest,
                delivery_lat=delivery_lat,
                delivery_lng=delivery_lng,
                delivery_city=delivery_city or rest.city,
            )

            matching_safe = 0
            for dish in dishes_by_rest.get(rest.id, []):
                if dish_name and dish_name.strip().lower() not in dish.name.lower():
                    continue
                diet_ok, _ = check_diet_compatibility(dish, effective_diet)
                if not diet_ok:
                    continue
                allergen_ok, _, _ = check_allergen_compatibility(dish, effective_allergens)
                if not allergen_ok:
                    continue
                if min_paise is not None and dish.price_paise < min_paise:
                    continue
                if max_paise is not None and dish.price_paise > max_paise:
                    continue
                if min_spice is not None and dish.spice_level < min_spice:
                    continue
                if max_spice is not None and dish.spice_level > max_spice:
                    continue
                if max_eta_minutes is not None and (dish.prep_minutes + travel_min) > max_eta_minutes:
                    continue
                matching_safe += 1

            if dish_level_filter_active and matching_safe == 0:
                continue

            summaries.append(
                _to_restaurant_summary(
                    restaurant=rest,
                    clock=self.clock,
                    enforce_open_hours=self.enforce_open_hours,
                    delivery_lat=delivery_lat,
                    delivery_lng=delivery_lng,
                    delivery_city=delivery_city or rest.city,
                    safe_dish_count=matching_safe,
                )
            )

        # Deterministic tie-breaking by restaurant ID
        if sort_by == "rating_asc":
            summaries.sort(key=lambda r: (r.rating, r.id))
        elif sort_by == "name_asc":
            summaries.sort(key=lambda r: (r.name.lower(), r.id))
        elif sort_by == "eta_asc":
            summaries.sort(key=lambda r: (r.estimated_travel_minutes or 999, -r.rating, r.id))
        elif sort_by == "price_asc":
            summaries.sort(key=lambda r: (r.price_band, -r.rating, r.id))
        else:  # rating_desc
            summaries.sort(key=lambda r: (-r.rating, r.id))

        total = len(summaries)
        page = summaries[offset : offset + limit]
        msg = None if total > 0 else "No safe matching restaurants found for the given constraints."
        return RestaurantListResponse(
            items=page,
            total=total,
            limit=limit,
            offset=offset,
            message=msg,
        )

    def get_restaurant_menu(
        self,
        *,
        restaurant_id: str,
        profile: UserProfile | None = None,
        dish_name: str | None = None,
        diet: str | None = None,
        allergens: list[str] | None = None,
        jain_only: bool = False,
        min_price: int | None = None,
        max_price: int | None = None,
        min_rating: float | None = None,
        min_spice: int | None = None,
        max_spice: int | None = None,
        max_eta_minutes: int | None = None,
        sort_by: str = "id_asc",
        limit: int = 50,
        offset: int = 0,
    ) -> MenuResponse:
        restaurant = self.db.get(Restaurant, restaurant_id)
        if restaurant is None:
            raise NotFoundError(
                "RESTAURANT_NOT_FOUND",
                f"Restaurant '{restaurant_id}' does not exist.",
            )

        all_dishes = (
            self.db.execute(
                select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.id.asc())
            )
            .scalars()
            .all()
        )

        effective_diet = resolve_effective_diet(
            profile.diet if profile is not None else "nonveg",
            "jain" if jain_only else diet,
        )
        effective_allergens = resolve_effective_allergens(
            profile.allergens if profile is not None else [],
            allergens,
        )
        min_paise = rupees_to_paise(min_price) if min_price is not None else None
        max_paise = rupees_to_paise(max_price) if max_price is not None else None

        delivery_lat = profile.default_lat if profile else None
        delivery_lng = profile.default_lng if profile else None
        delivery_city = profile.city if profile else restaurant.city

        travel_min, _dist, _method = estimate_travel_minutes(
            restaurant=restaurant,
            delivery_lat=delivery_lat,
            delivery_lng=delivery_lng,
            delivery_city=delivery_city,
        )

        matched: list[DishResponse] = []
        filtered_out = 0
        for dish in all_dishes:
            if dish_name and dish_name.strip().lower() not in dish.name.lower():
                filtered_out += 1
                continue
            diet_ok, _ = check_diet_compatibility(dish, effective_diet)
            if not diet_ok:
                filtered_out += 1
                continue
            allergen_ok, _, _ = check_allergen_compatibility(dish, effective_allergens)
            if not allergen_ok:
                filtered_out += 1
                continue
            if min_paise is not None and dish.price_paise < min_paise:
                filtered_out += 1
                continue
            if max_paise is not None and dish.price_paise > max_paise:
                filtered_out += 1
                continue
            if min_rating is not None and float(dish.rating) < min_rating:
                filtered_out += 1
                continue
            if min_spice is not None and dish.spice_level < min_spice:
                filtered_out += 1
                continue
            if max_spice is not None and dish.spice_level > max_spice:
                filtered_out += 1
                continue
            if max_eta_minutes is not None and (dish.prep_minutes + travel_min) > max_eta_minutes:
                filtered_out += 1
                continue

            matched.append(
                _to_dish_response(
                    dish=dish,
                    restaurant=restaurant,
                    profile=profile,
                    clock=self.clock,
                    enforce_open_hours=self.enforce_open_hours,
                    extra_allergens=allergens,
                    request_diet="jain" if jain_only else diet,
                    delivery_lat=delivery_lat,
                    delivery_lng=delivery_lng,
                    delivery_city=delivery_city,
                )
            )

        if sort_by == "price_asc":
            matched.sort(key=lambda d: (d.price_paise, d.id))
        elif sort_by == "price_desc":
            matched.sort(key=lambda d: (-d.price_paise, d.id))
        elif sort_by == "rating_desc":
            matched.sort(key=lambda d: (-d.rating, d.id))
        elif sort_by == "eta_asc":
            matched.sort(key=lambda d: (d.eta_minutes or 999, d.id))
        else:
            matched.sort(key=lambda d: d.id)

        total = len(matched)
        page = matched[offset : offset + limit]
        rest_summary = _to_restaurant_summary(
            restaurant=restaurant,
            clock=self.clock,
            enforce_open_hours=self.enforce_open_hours,
            delivery_lat=delivery_lat,
            delivery_lng=delivery_lng,
            delivery_city=delivery_city,
            safe_dish_count=total,
        )
        message = None
        if not rest_summary.is_orderable:
            message = f"Restaurant is currently unavailable ({rest_summary.unavailable_reason})."
        elif total == 0:
            message = "No safe matching dishes found on this menu."

        return MenuResponse(
            restaurant=rest_summary,
            items=page,
            total=total,
            filtered_out_count=filtered_out,
            limit=limit,
            offset=offset,
            message=message,
        )

    def get_dish_detail(
        self,
        *,
        dish_id: str,
        profile: UserProfile | None = None,
    ) -> DishDetailResponse:
        dish = self.db.get(Dish, dish_id)
        if dish is None:
            raise NotFoundError("DISH_NOT_FOUND", f"Dish '{dish_id}' does not exist.")
        restaurant = self.db.get(Restaurant, dish.restaurant_id)
        if restaurant is None:
            raise NotFoundError(
                "RESTAURANT_NOT_FOUND",
                f"Parent restaurant '{dish.restaurant_id}' does not exist.",
            )

        delivery_lat = profile.default_lat if profile else None
        delivery_lng = profile.default_lng if profile else None
        delivery_city = profile.city if profile else restaurant.city

        dish_resp = _to_dish_response(
            dish=dish,
            restaurant=restaurant,
            profile=profile,
            clock=self.clock,
            enforce_open_hours=self.enforce_open_hours,
            delivery_lat=delivery_lat,
            delivery_lng=delivery_lng,
            delivery_city=delivery_city,
        )
        rest_summary = _to_restaurant_summary(
            restaurant=restaurant,
            clock=self.clock,
            enforce_open_hours=self.enforce_open_hours,
            delivery_lat=delivery_lat,
            delivery_lng=delivery_lng,
            delivery_city=delivery_city,
        )
        return DishDetailResponse(dish=dish_resp, restaurant=rest_summary)
