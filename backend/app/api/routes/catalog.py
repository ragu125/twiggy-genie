from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_catalog_service, get_optional_user
from app.models.user import User
from app.schemas.catalog import (
    DishDetailResponse,
    MenuResponse,
    RestaurantListResponse,
)
from app.services.catalog import CatalogService

router = APIRouter(prefix="/api", tags=["catalog"])


@router.get("/restaurants", response_model=RestaurantListResponse)
def list_restaurants(
    city: str | None = Query(default=None, max_length=60),
    name: str | None = Query(default=None, max_length=160),
    cuisine: str | None = Query(default=None, max_length=80),
    dish_name: str | None = Query(default=None, max_length=160),
    diet: Literal["veg", "jain", "eggetarian", "nonveg"] | None = Query(default=None),
    allergens: list[str] | None = Query(default=None),
    jain_only: bool = Query(default=False),
    min_price: int | None = Query(default=None, ge=0),
    max_price: int | None = Query(default=None, ge=0),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, ge=1, le=240),
    open_only: bool = Query(default=True),
    sort_by: Literal["rating_desc", "rating_asc", "name_asc", "eta_asc", "price_asc"] = Query(
        default="rating_desc"
    ),
    limit: int = Query(default=20, ge=1, le=120),
    offset: int = Query(default=0, ge=0),
    current_user: User | None = Depends(get_optional_user),
    catalog_service: CatalogService = Depends(get_catalog_service),
) -> RestaurantListResponse:
    return catalog_service.search_restaurants(
        profile=current_user.profile if current_user else None,
        city=city,
        name=name,
        cuisine=cuisine,
        dish_name=dish_name,
        diet=diet,
        allergens=allergens,
        jain_only=jain_only,
        min_price=min_price,
        max_price=max_price,
        min_rating=min_rating,
        min_spice=min_spice,
        max_spice=max_spice,
        max_eta_minutes=max_eta_minutes,
        open_only=open_only,
        sort_by=sort_by,
        limit=limit,
        offset=offset,
    )


@router.get("/restaurants/{restaurant_id}/menu", response_model=MenuResponse)
def get_restaurant_menu(
    restaurant_id: str,
    dish_name: str | None = Query(default=None, max_length=160),
    diet: Literal["veg", "jain", "eggetarian", "nonveg"] | None = Query(default=None),
    allergens: list[str] | None = Query(default=None),
    jain_only: bool = Query(default=False),
    min_price: int | None = Query(default=None, ge=0),
    max_price: int | None = Query(default=None, ge=0),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, ge=1, le=240),
    sort_by: Literal["id_asc", "price_asc", "price_desc", "rating_desc", "eta_asc"] = Query(
        default="id_asc"
    ),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User | None = Depends(get_optional_user),
    catalog_service: CatalogService = Depends(get_catalog_service),
) -> MenuResponse:
    return catalog_service.get_restaurant_menu(
        restaurant_id=restaurant_id,
        profile=current_user.profile if current_user else None,
        dish_name=dish_name,
        diet=diet,
        allergens=allergens,
        jain_only=jain_only,
        min_price=min_price,
        max_price=max_price,
        min_rating=min_rating,
        min_spice=min_spice,
        max_spice=max_spice,
        max_eta_minutes=max_eta_minutes,
        sort_by=sort_by,
        limit=limit,
        offset=offset,
    )


@router.get("/dishes/{dish_id}", response_model=DishDetailResponse)
def get_dish(
    dish_id: str,
    current_user: User | None = Depends(get_optional_user),
    catalog_service: CatalogService = Depends(get_catalog_service),
) -> DishDetailResponse:
    return catalog_service.get_dish_detail(
        dish_id=dish_id,
        profile=current_user.profile if current_user else None,
    )
