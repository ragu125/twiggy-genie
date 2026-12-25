from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import get_cart_service, get_client_ip, get_current_user
from app.models.user import User
from app.schemas.cart import (
    AddCartItemRequest,
    CartResponse,
    UpdateCartItemRequest,
)
from app.services.cart import CartService

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("", response_model=CartResponse)
def get_cart(
    current_user: User = Depends(get_current_user),
    cart_service: CartService = Depends(get_cart_service),
) -> CartResponse:
    return cart_service.get_cart(current_user)


@router.post("/items", response_model=CartResponse)
def add_cart_item(
    payload: AddCartItemRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    cart_service: CartService = Depends(get_cart_service),
) -> CartResponse:
    return cart_service.add_item(
        user=current_user,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        replace_dish_id=payload.replace_dish_id,
        expected_version=payload.expected_version,
        ip_address=get_client_ip(request),
    )


@router.patch("/items/{dish_id}", response_model=CartResponse)
def update_cart_item(
    dish_id: str,
    payload: UpdateCartItemRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    cart_service: CartService = Depends(get_cart_service),
) -> CartResponse:
    return cart_service.update_item(
        user=current_user,
        dish_id=dish_id,
        quantity=payload.quantity,
        expected_version=payload.expected_version,
        ip_address=get_client_ip(request),
    )


@router.delete("/items/{dish_id}", response_model=CartResponse)
def delete_cart_item(
    dish_id: str,
    request: Request,
    expected_version: int | None = Query(default=None, ge=1),
    current_user: User = Depends(get_current_user),
    cart_service: CartService = Depends(get_cart_service),
) -> CartResponse:
    return cart_service.remove_item(
        user=current_user,
        dish_id=dish_id,
        expected_version=expected_version,
        ip_address=get_client_ip(request),
    )


@router.delete("", response_model=CartResponse)
def clear_cart(
    request: Request,
    current_user: User = Depends(get_current_user),
    cart_service: CartService = Depends(get_cart_service),
) -> CartResponse:
    return cart_service.clear_cart(
        user=current_user,
        ip_address=get_client_ip(request),
    )
