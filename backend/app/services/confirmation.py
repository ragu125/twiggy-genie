from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import (
    AppError,
    ConflictError,
    GoneError,
    NotFoundError,
    UnprocessableError,
)
from app.core.security import constant_time_equals, generate_opaque_token, sha256_hex
from app.models.catalog import Dish, Restaurant
from app.models.commerce import Cart, CartItem, OrderConfirmation
from app.models.user import User, UserProfile
from app.repositories.audit import AuditRepository
from app.schemas.cart import CartItemResponse
from app.schemas.orders import ConfirmHighValueResponse, PreviewOrderResponse
from app.services.cart import (
    build_price_breakdown_response,
    get_or_create_cart,
    invalidate_cart_confirmations,
)
from app.services.delivery import compute_delivery_eta
from app.services.guardrails import (
    enforce_budget_allowed,
    enforce_dish_allowed_for_order,
    normalize_allergen_set,
    resolve_effective_budget_paise,
)
from app.services.pricing import (
    calculate_line_total_paise,
    compute_order_pricing,
    paise_to_rupees,
    rupees_to_paise,
)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_profile_hash(profile: UserProfile) -> str:
    canonical = {
        "diet": profile.diet.strip().lower(),
        "allergens": sorted(normalize_allergen_set(profile.allergens)),
        "budget_paise": profile.budget_paise,
    }
    return sha256_hex(json.dumps(canonical, sort_keys=True, separators=(",", ":")))


def compute_payload_hash(
    *,
    user_id: UUID,
    cart_id: UUID,
    cart_version: int,
    restaurant_id: str,
    items: list[tuple[str, int, int]],  # (dish_id, quantity, unit_price_paise)
    delivery_address: str,
    delivery_lat: float | None,
    delivery_lng: float | None,
    subtotal_paise: int,
    tax_paise: int,
    delivery_fee_paise: int,
    total_paise: int,
    profile_hash: str,
) -> str:
    canonical = {
        "user_id": str(user_id),
        "cart_id": str(cart_id),
        "cart_version": int(cart_version),
        "restaurant_id": restaurant_id,
        "items": [
            {"dish_id": did, "quantity": int(qty), "unit_price_paise": int(price)}
            for did, qty, price in sorted(items, key=lambda x: x[0])
        ],
        "delivery_address": delivery_address,
        "delivery_lat": delivery_lat,
        "delivery_lng": delivery_lng,
        "subtotal_paise": int(subtotal_paise),
        "tax_paise": int(tax_paise),
        "delivery_fee_paise": int(delivery_fee_paise),
        "total_paise": int(total_paise),
        "profile_hash": profile_hash,
    }
    return sha256_hex(json.dumps(canonical, sort_keys=True, separators=(",", ":")))


def load_validated_cart_snapshot(
    *,
    db: Session,
    user: User,
    cart: Cart,
    delivery_address_override: str | None,
    delivery_lat_override: float | None,
    delivery_lng_override: float | None,
    max_budget_inr: int | None,
    clock: Clock,
    settings: Settings,
    request_diet: str | None = None,
    extra_allergens: list[str] | None = None,
    max_eta_minutes: int | None = None,
):
    profile = user.profile
    if profile is None:
        raise NotFoundError("PROFILE_NOT_FOUND", "User profile is required.")

    rows = db.execute(
        select(CartItem, Dish)
        .join(Dish, CartItem.dish_id == Dish.id)
        .where(CartItem.cart_id == cart.id)
        .order_by(Dish.id.asc())
    ).all()
    if not rows or not cart.restaurant_id:
        raise UnprocessableError("EMPTY_CART", "Cannot preview or place an empty cart.")

    restaurant = db.get(Restaurant, cart.restaurant_id)
    if restaurant is None:
        raise NotFoundError("RESTAURANT_NOT_FOUND", "Restaurant no longer exists.")

    item_responses: list[CartItemResponse] = []
    item_tuples: list[tuple[str, int, int]] = []
    subtotal_paise = 0
    prep_list: list[int] = []

    for cart_item, dish in rows:
        enforce_dish_allowed_for_order(
            dish=dish,
            restaurant=restaurant,
            profile=profile,
            clock=clock,
            enforce_open_hours=settings.enforce_open_hours,
            extra_allergens=extra_allergens,
            request_diet=request_diet,
        )
        if dish.restaurant_id != restaurant.id:
            raise ConflictError(
                "CART_RESTAURANT_CONFLICT",
                "Cart contains dishes from multiple restaurants.",
            )
        line_total = calculate_line_total_paise(dish.price_paise, cart_item.quantity)
        subtotal_paise += line_total
        prep_list.append(int(dish.prep_minutes))
        item_tuples.append((dish.id, cart_item.quantity, dish.price_paise))
        item_responses.append(
            CartItemResponse(
                dish_id=dish.id,
                name=dish.name,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=list(dish.allergens or []),
                unit_price_paise=dish.price_paise,
                unit_price_rupees=paise_to_rupees(dish.price_paise),
                quantity=cart_item.quantity,
                line_total_paise=line_total,
                line_total_rupees=paise_to_rupees(line_total),
                prep_minutes=dish.prep_minutes,
            )
        )

    delivery_address = (
        delivery_address_override.strip()
        if delivery_address_override and delivery_address_override.strip()
        else (
            cart.delivery_address
            or profile.default_address
            or f"{profile.city} (default locality)"
        )
    )
    delivery_lat = (
        delivery_lat_override
        if delivery_lat_override is not None
        else (cart.delivery_lat if cart.delivery_lat is not None else profile.default_lat)
    )
    delivery_lng = (
        delivery_lng_override
        if delivery_lng_override is not None
        else (cart.delivery_lng if cart.delivery_lng is not None else profile.default_lng)
    )

    eta = compute_delivery_eta(
        restaurant=restaurant,
        prep_minutes_list=prep_list,
        delivery_lat=delivery_lat,
        delivery_lng=delivery_lng,
        delivery_city=profile.city,
    )
    if max_eta_minutes is not None and eta.eta_minutes > max_eta_minutes:
        raise UnprocessableError(
            code="ETA_EXCEEDED",
            message=f"Estimated delivery time ({eta.eta_minutes} min) exceeds active limit ({max_eta_minutes} min).",
            details={"eta_minutes": eta.eta_minutes, "max_eta_minutes": max_eta_minutes},
        )
    request_budget_paise = rupees_to_paise(max_budget_inr) if max_budget_inr is not None else None
    effective_budget_paise = resolve_effective_budget_paise(
        profile.budget_paise,
        request_budget_paise,
    )
    breakdown = compute_order_pricing(
        subtotal_paise=subtotal_paise,
        distance_km=eta.distance_km,
        budget_paise=effective_budget_paise,
        settings=settings,
    )
    enforce_budget_allowed(
        total_paise=breakdown.total_paise,
        effective_budget_paise=effective_budget_paise,
    )

    profile_hash = compute_profile_hash(profile)
    payload_hash = compute_payload_hash(
        user_id=user.id,
        cart_id=cart.id,
        cart_version=cart.version,
        restaurant_id=restaurant.id,
        items=item_tuples,
        delivery_address=delivery_address,
        delivery_lat=delivery_lat,
        delivery_lng=delivery_lng,
        subtotal_paise=breakdown.subtotal_paise,
        tax_paise=breakdown.tax_paise,
        delivery_fee_paise=breakdown.delivery_fee_paise,
        total_paise=breakdown.total_paise,
        profile_hash=profile_hash,
    )
    return (
        restaurant,
        item_responses,
        delivery_address,
        delivery_lat,
        delivery_lng,
        eta,
        breakdown,
        profile_hash,
        payload_hash,
    )


class ConfirmationService:
    def __init__(
        self,
        db: Session,
        settings: Settings,
        clock: Clock,
        audit: AuditRepository,
    ) -> None:
        self.db = db
        self.settings = settings
        self.clock = clock
        self.audit = audit

    def preview_order(
        self,
        *,
        user: User,
        delivery_address: str | None = None,
        delivery_lat: float | None = None,
        delivery_lng: float | None = None,
        max_budget_inr: int | None = None,
        request_diet: str | None = None,
        extra_allergens: list[str] | None = None,
        max_eta_minutes: int | None = None,
        ip_address: str | None = None,
    ) -> PreviewOrderResponse:
        cart = get_or_create_cart(self.db, user.id, for_update=True)
        (
            restaurant,
            item_responses,
            resolved_address,
            resolved_lat,
            resolved_lng,
            eta,
            breakdown,
            profile_hash,
            payload_hash,
        ) = load_validated_cart_snapshot(
            db=self.db,
            user=user,
            cart=cart,
            delivery_address_override=delivery_address,
            delivery_lat_override=delivery_lat,
            delivery_lng_override=delivery_lng,
            max_budget_inr=max_budget_inr,
            clock=self.clock,
            settings=self.settings,
            request_diet=request_diet,
            extra_allergens=extra_allergens,
            max_eta_minutes=max_eta_minutes,
        )

        # Invalidate any previously issued confirmations for this cart
        now = self.clock.now_utc()
        invalidate_cart_confirmations(self.db, cart.id, now)

        # Persist address snapshot on cart if caller explicitly supplied it
        if delivery_address and delivery_address.strip():
            cart.delivery_address = resolved_address
            cart.delivery_lat = resolved_lat
            cart.delivery_lng = resolved_lng

        raw_token = generate_opaque_token(prefix="cfm_", nbytes=32)
        expires_at = now + timedelta(seconds=self.settings.confirmation_ttl_seconds)

        raw_hv_challenge: str | None = None
        hv_token_hash: str | None = None
        if breakdown.requires_high_value_confirm:
            raw_hv_challenge = generate_opaque_token(prefix="hv_", nbytes=32)
            hv_token_hash = sha256_hex(raw_hv_challenge)

        record = OrderConfirmation(
            user_id=user.id,
            cart_id=cart.id,
            cart_version=cart.version,
            token_hash=sha256_hex(raw_token),
            payload_hash=payload_hash,
            subtotal_paise=breakdown.subtotal_paise,
            tax_paise=breakdown.tax_paise,
            delivery_fee_paise=breakdown.delivery_fee_paise,
            total_paise=breakdown.total_paise,
            requires_high_value_confirm=breakdown.requires_high_value_confirm,
            high_value_token_hash=hv_token_hash,
            high_value_confirmed_at=None,
            delivery_address=resolved_address,
            delivery_lat=resolved_lat,
            delivery_lng=resolved_lng,
            prep_minutes=eta.prep_minutes,
            travel_minutes=eta.travel_minutes,
            eta_minutes=eta.eta_minutes,
            profile_hash=profile_hash,
            status="issued",
            expires_at=expires_at,
        )
        self.db.add(record)
        self.audit.record(
            source="rest",
            event_type="order.preview_created",
            outcome="allowed",
            user_id=user.id,
            resource_type="order_confirmation",
            resource_id=str(record.id),
            ip_address=ip_address,
            details={
                "cart_version": cart.version,
                "total_paise": breakdown.total_paise,
                "requires_high_value_confirm": breakdown.requires_high_value_confirm,
            },
        )
        self.db.commit()

        consent_notice = (
            "Order exceeds INR 2,000. Complete explicit high-value confirmation using "
            "high_value_challenge before calling place_order."
            if breakdown.requires_high_value_confirm
            else "Review the summary carefully. Possessing this confirmation_id does not imply consent until the user explicitly confirms placement."
        )
        return PreviewOrderResponse(
            confirmation_id=raw_token,
            expires_at=expires_at,
            cart_version=cart.version,
            restaurant_id=restaurant.id,
            restaurant_name=restaurant.name,
            restaurant_city=restaurant.city,
            items=item_responses,
            pricing=build_price_breakdown_response(breakdown),
            delivery_address=resolved_address,
            delivery_lat=resolved_lat,
            delivery_lng=resolved_lng,
            prep_minutes=eta.prep_minutes,
            travel_minutes=eta.travel_minutes,
            eta_minutes=eta.eta_minutes,
            eta_method=eta.eta_method,
            prep_aggregation=eta.prep_aggregation,
            requires_high_value_confirm=breakdown.requires_high_value_confirm,
            high_value_challenge=raw_hv_challenge,
            consent_notice=consent_notice,
        )

    def confirm_high_value(
        self,
        *,
        user: User,
        confirmation_id: str,
        high_value_challenge: str,
        ip_address: str | None = None,
    ) -> ConfirmHighValueResponse:
        token_hash = sha256_hex(confirmation_id.strip())
        stmt = select(OrderConfirmation).where(
            OrderConfirmation.token_hash == token_hash,
            OrderConfirmation.user_id == user.id,
        )
        if self.db.bind is not None and self.db.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        record = self.db.execute(stmt).scalar_one_or_none()
        if record is None:
            raise AppError(
                code="CONFIRMATION_INVALID",
                message="Invalid confirmation ID.",
                status_code=400,
            )

        now = self.clock.now_utc()
        if record.status == "invalidated":
            raise ConflictError("CART_CHANGED", "Order details changed since preview.")
        if record.status == "consumed":
            raise ConflictError("CONFIRMATION_INVALID", "Confirmation ID has already been used.")
        if _as_utc(record.expires_at) <= now or record.status == "expired":
            record.status = "expired"
            self.db.commit()
            raise GoneError("CONFIRMATION_EXPIRED", "Confirmation ID has expired.")
        if not record.requires_high_value_confirm or not record.high_value_token_hash:
            raise UnprocessableError(
                "HIGH_VALUE_NOT_REQUIRED",
                "This confirmation does not require high-value verification.",
            )

        presented_hash = sha256_hex(high_value_challenge.strip())
        if not constant_time_equals(record.high_value_token_hash, presented_hash):
            self.audit.record(
                source="rest",
                event_type="order.high_value_confirm",
                outcome="blocked",
                user_id=user.id,
                resource_type="order_confirmation",
                resource_id=str(record.id),
                reason_code="HIGH_VALUE_CHALLENGE_INVALID",
                ip_address=ip_address,
            )
            self.db.commit()
            raise AppError(
                code="CONFIRMATION_INVALID",
                message="Invalid high-value confirmation challenge.",
                status_code=400,
            )

        # Ensure cart version hasn't shifted before marking high-value confirmed
        cart = get_or_create_cart(self.db, user.id, for_update=True)
        if cart.version != record.cart_version:
            raise ConflictError("CART_CHANGED", "Cart was modified since preview.")

        record.high_value_confirmed_at = now
        record.updated_at = now
        self.audit.record(
            source="rest",
            event_type="order.high_value_confirm",
            outcome="allowed",
            user_id=user.id,
            resource_type="order_confirmation",
            resource_id=str(record.id),
            ip_address=ip_address,
            details={"total_paise": record.total_paise},
        )
        self.db.commit()

        return ConfirmHighValueResponse(
            confirmation_id=confirmation_id,
            high_value_confirmed=True,
            high_value_confirmed_at=now,
            total_paise=record.total_paise,
            total_rupees=paise_to_rupees(record.total_paise),
        )


def atomic_consume_confirmation(
    *,
    db: Session,
    confirmation: OrderConfirmation,
    user_id: UUID,
    cart_version: int,
    now: datetime,
) -> bool:
    result = db.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.id == confirmation.id,
            OrderConfirmation.user_id == user_id,
            OrderConfirmation.status == "issued",
            OrderConfirmation.cart_version == cart_version,
            OrderConfirmation.expires_at > now,
        )
        .values(status="consumed", consumed_at=now, updated_at=now)
        .execution_options(synchronize_session=False)
    )
    return (result.rowcount or 0) == 1
