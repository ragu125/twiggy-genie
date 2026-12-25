from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, selectinload

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.models.catalog import Dish, Restaurant
from app.models.commerce import Cart, CartItem, OrderConfirmation
from app.models.user import User
from app.repositories.audit import AuditRepository
from app.schemas.cart import CartItemResponse, CartResponse, PriceBreakdownResponse
from app.services.delivery import (
    DeliveryEstimate,
    compute_delivery_eta,
    estimate_travel_minutes,
)
from app.services.guardrails import (
    enforce_budget_allowed,
    enforce_dish_allowed_for_order,
    resolve_effective_budget_paise,
)
from app.services.pricing import (
    calculate_line_total_paise,
    compute_order_pricing,
    paise_to_rupees,
    rupees_to_paise,
)


def invalidate_cart_confirmations(db: Session, cart_id: UUID, now: datetime) -> int:
    result = db.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.cart_id == cart_id,
            OrderConfirmation.status == "issued",
        )
        .values(status="invalidated", updated_at=now)
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)


def get_or_create_cart(db: Session, user_id: UUID, for_update: bool = False) -> Cart:
    stmt = select(Cart).where(Cart.user_id == user_id)
    if for_update and db.bind is not None and db.bind.dialect.name == "postgresql":
        # Lock only the carts row (PostgreSQL forbids FOR UPDATE on LEFT OUTER JOIN).
        stmt = stmt.with_for_update(of=Cart)
    else:
        stmt = stmt.options(selectinload(Cart.items))
    cart = db.execute(stmt).scalar_one_or_none()
    if cart is None:
        cart = Cart(user_id=user_id, restaurant_id=None, version=1)
        db.add(cart)
        db.flush()
    elif for_update and db.bind is not None and db.bind.dialect.name == "postgresql":
        # Refresh items after acquiring the row lock so concurrent mutations are visible.
        db.refresh(cart, attribute_names=["items"])
    return cart


def build_price_breakdown_response(breakdown) -> PriceBreakdownResponse:
    return PriceBreakdownResponse(
        subtotal_paise=breakdown.subtotal_paise,
        tax_paise=breakdown.tax_paise,
        delivery_fee_paise=breakdown.delivery_fee_paise,
        total_paise=breakdown.total_paise,
        subtotal_rupees=paise_to_rupees(breakdown.subtotal_paise),
        tax_rupees=paise_to_rupees(breakdown.tax_paise),
        delivery_fee_rupees=paise_to_rupees(breakdown.delivery_fee_paise),
        total_rupees=paise_to_rupees(breakdown.total_paise),
        budget_paise=breakdown.budget_paise,
        remaining_budget_paise=breakdown.remaining_budget_paise,
        requires_high_value_confirm=breakdown.requires_high_value_confirm,
    )


class CartService:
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

    def _serialize_cart(self, user: User, cart: Cart) -> CartResponse:
        profile = user.profile
        budget_paise = resolve_effective_budget_paise(
            profile.budget_paise if profile else None
        )
        items_stmt = (
            select(CartItem, Dish)
            .join(Dish, CartItem.dish_id == Dish.id)
            .where(CartItem.cart_id == cart.id)
            .order_by(Dish.id.asc())
        )
        rows = self.db.execute(items_stmt).all()

        item_responses: list[CartItemResponse] = []
        subtotal_paise = 0
        prep_list: list[int] = []
        for cart_item, dish in rows:
            line_total = calculate_line_total_paise(dish.price_paise, cart_item.quantity)
            subtotal_paise += line_total
            prep_list.append(int(dish.prep_minutes))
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

        restaurant: Restaurant | None = (
            self.db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
        )
        delivery_lat = (
            cart.delivery_lat
            if cart.delivery_lat is not None
            else (profile.default_lat if profile else None)
        )
        delivery_lng = (
            cart.delivery_lng
            if cart.delivery_lng is not None
            else (profile.default_lng if profile else None)
        )
        delivery_city = profile.city if profile else None
        delivery_address = (
            cart.delivery_address
            if cart.delivery_address
            else (profile.default_address if profile else None)
        )

        eta: DeliveryEstimate | None = None
        distance_km: float | None = None
        if restaurant is not None and prep_list:
            eta = compute_delivery_eta(
                restaurant=restaurant,
                prep_minutes_list=prep_list,
                delivery_lat=delivery_lat,
                delivery_lng=delivery_lng,
                delivery_city=delivery_city,
            )
            distance_km = eta.distance_km
        elif restaurant is not None:
            _travel, distance_km, _method = estimate_travel_minutes(
                restaurant=restaurant,
                delivery_lat=delivery_lat,
                delivery_lng=delivery_lng,
                delivery_city=delivery_city,
            )

        breakdown = compute_order_pricing(
            subtotal_paise=subtotal_paise,
            distance_km=distance_km,
            budget_paise=budget_paise,
            settings=self.settings,
        )

        now_utc = self.clock.now_utc()
        active_conf = self.db.execute(
            select(OrderConfirmation.id).where(
                OrderConfirmation.cart_id == cart.id,
                OrderConfirmation.user_id == user.id,
                OrderConfirmation.cart_version == cart.version,
                OrderConfirmation.status == "issued",
                OrderConfirmation.expires_at > now_utc,
            )
        ).first()

        return CartResponse(
            cart_id=cart.id,
            cart_version=cart.version,
            restaurant_id=restaurant.id if restaurant else None,
            restaurant_name=restaurant.name if restaurant else None,
            restaurant_city=restaurant.city if restaurant else None,
            restaurant_is_open=restaurant.is_open if restaurant else None,
            items=item_responses,
            pricing=build_price_breakdown_response(breakdown),
            prep_minutes=eta.prep_minutes if eta else None,
            travel_minutes=eta.travel_minutes if eta else None,
            eta_minutes=eta.eta_minutes if eta else None,
            eta_method=eta.eta_method if eta else None,
            delivery_address=delivery_address,
            active_confirmation_valid=active_conf is not None,
            updated_at=cart.updated_at,
        )

    def _assert_version(self, cart: Cart, expected_version: int | None) -> None:
        if expected_version is not None and cart.version != expected_version:
            raise ConflictError(
                code="CART_CHANGED",
                message="Cart was modified by another request. Please refresh and try again.",
                details={"expected_version": expected_version, "current_version": cart.version},
            )

    def get_cart(self, user: User) -> CartResponse:
        cart = get_or_create_cart(self.db, user.id)
        self.db.commit()
        return self._serialize_cart(user, cart)

    def add_item(
        self,
        *,
        user: User,
        dish_id: str,
        quantity: int,
        replace_dish_id: str | None = None,
        expected_version: int | None = None,
        request_diet: str | None = None,
        extra_allergens: list[str] | None = None,
        max_budget_inr: int | None = None,
        max_eta_minutes: int | None = None,
        ip_address: str | None = None,
    ) -> CartResponse:
        if user.profile is None:
            raise NotFoundError("PROFILE_NOT_FOUND", "User profile is required.")
        if quantity < 1 or quantity > self.settings.max_cart_item_quantity:
            raise UnprocessableError(
                code="INVALID_QUANTITY",
                message=f"Quantity must be between 1 and {self.settings.max_cart_item_quantity}.",
            )

        dish = self.db.get(Dish, dish_id)
        if dish is None:
            raise NotFoundError("DISH_NOT_FOUND", f"Dish '{dish_id}' does not exist.")
        restaurant = self.db.get(Restaurant, dish.restaurant_id)
        if restaurant is None:
            raise NotFoundError(
                "RESTAURANT_NOT_FOUND",
                f"Restaurant '{dish.restaurant_id}' does not exist.",
            )

        # Deterministic guardrails BEFORE mutating cart
        enforce_dish_allowed_for_order(
            dish=dish,
            restaurant=restaurant,
            profile=user.profile,
            clock=self.clock,
            enforce_open_hours=self.settings.enforce_open_hours,
            extra_allergens=extra_allergens,
            request_diet=request_diet,
        )

        cart = get_or_create_cart(self.db, user.id, for_update=True)
        self._assert_version(cart, expected_version)

        old_item: CartItem | None = None
        if replace_dish_id is not None:
            old_item = self.db.execute(
                select(CartItem).where(
                    CartItem.cart_id == cart.id,
                    CartItem.dish_id == replace_dish_id,
                )
            ).scalar_one_or_none()
            if old_item is None:
                raise NotFoundError(
                    "DISH_NOT_FOUND",
                    f"Dish '{replace_dish_id}' is not in the cart.",
                )

        # Check remaining items to enforce single-restaurant policy without silent clears
        existing_items = self.db.execute(
            select(CartItem).where(CartItem.cart_id == cart.id)
        ).scalars().all()
        remaining_items = [
            it for it in existing_items if replace_dish_id is None or it.dish_id != replace_dish_id
        ]
        if remaining_items and cart.restaurant_id and cart.restaurant_id != restaurant.id:
            raise ConflictError(
                code="CART_RESTAURANT_CONFLICT",
                message=(
                    f"Your cart currently contains items from '{cart.restaurant_id}'. "
                    "Clear the cart first before ordering from a different restaurant."
                ),
                details={
                    "current_restaurant_id": cart.restaurant_id,
                    "requested_restaurant_id": restaurant.id,
                },
            )

        existing_target = next(
            (it for it in remaining_items if it.dish_id == dish.id), None
        )
        if existing_target is not None:
            new_qty = existing_target.quantity + quantity
            if new_qty > self.settings.max_cart_item_quantity:
                raise UnprocessableError(
                    code="INVALID_QUANTITY",
                    message=(
                        f"Total quantity for '{dish.name}' cannot exceed "
                        f"{self.settings.max_cart_item_quantity}."
                    ),
                )
            existing_target.quantity = new_qty
            existing_target.unit_price_paise_snapshot = dish.price_paise
        else:
            self.db.add(
                CartItem(
                    cart_id=cart.id,
                    dish_id=dish.id,
                    quantity=quantity,
                    unit_price_paise_snapshot=dish.price_paise,
                )
            )

        if old_item is not None and old_item.dish_id != dish.id:
            self.db.delete(old_item)

        # Enforce optional persistent request budget & ETA constraints on the ENTIRE cart before commit
        if max_budget_inr is not None or max_eta_minutes is not None:
            self.db.flush()
            self._enforce_cart_wide_constraints(
                user=user,
                cart=cart,
                restaurant=restaurant,
                max_budget_inr=max_budget_inr,
                max_eta_minutes=max_eta_minutes,
            )

        now = self.clock.now_utc()
        cart.restaurant_id = restaurant.id
        cart.version += 1
        cart.updated_at = now
        invalidate_cart_confirmations(self.db, cart.id, now)

        self.audit.record(
            source="rest",
            event_type="cart.item_replaced" if replace_dish_id else "cart.item_added",
            outcome="allowed",
            user_id=user.id,
            resource_type="cart",
            resource_id=str(cart.id),
            ip_address=ip_address,
            details={
                "dish_id": dish.id,
                "restaurant_id": restaurant.id,
                "quantity": quantity,
                "replace_dish_id": replace_dish_id,
                "cart_version": cart.version,
            },
        )
        self.db.commit()
        return self._serialize_cart(user, cart)

    def _enforce_cart_wide_constraints(
        self,
        *,
        user: User,
        cart: Cart,
        restaurant: Restaurant,
        max_budget_inr: int | None,
        max_eta_minutes: int | None,
    ) -> None:
        rows = self.db.execute(
            select(CartItem, Dish)
            .join(Dish, CartItem.dish_id == Dish.id)
            .where(CartItem.cart_id == cart.id)
        ).all()
        if not rows:
            return
        subtotal_paise = sum(calculate_line_total_paise(d.price_paise, it.quantity) for it, d in rows)
        prep_list = [int(d.prep_minutes) for _it, d in rows]
        profile = user.profile
        eta = compute_delivery_eta(
            restaurant=restaurant,
            prep_minutes_list=prep_list,
            delivery_lat=cart.delivery_lat if cart.delivery_lat is not None else (profile.default_lat if profile else None),
            delivery_lng=cart.delivery_lng if cart.delivery_lng is not None else (profile.default_lng if profile else None),
            delivery_city=profile.city if profile else restaurant.city,
        )
        if max_eta_minutes is not None and eta.eta_minutes > max_eta_minutes:
            self.db.rollback()
            raise UnprocessableError(
                code="ETA_EXCEEDED",
                message=f"Estimated delivery time ({eta.eta_minutes} min) exceeds active limit ({max_eta_minutes} min).",
                details={"eta_minutes": eta.eta_minutes, "max_eta_minutes": max_eta_minutes},
            )
        if max_budget_inr is not None:
            eff_budget = resolve_effective_budget_paise(
                profile.budget_paise if profile else None,
                rupees_to_paise(max_budget_inr),
            )
            breakdown = compute_order_pricing(
                subtotal_paise=subtotal_paise,
                distance_km=eta.distance_km,
                budget_paise=eff_budget,
                settings=self.settings,
            )
            try:
                enforce_budget_allowed(
                    total_paise=breakdown.total_paise,
                    effective_budget_paise=eff_budget,
                )
            except Exception:
                self.db.rollback()
                raise

    def update_item(
        self,
        *,
        user: User,
        dish_id: str,
        quantity: int,
        expected_version: int | None = None,
        request_diet: str | None = None,
        extra_allergens: list[str] | None = None,
        max_budget_inr: int | None = None,
        max_eta_minutes: int | None = None,
        ip_address: str | None = None,
    ) -> CartResponse:
        if quantity == 0:
            return self.remove_item(
                user=user,
                dish_id=dish_id,
                expected_version=expected_version,
                ip_address=ip_address,
            )

        if user.profile is None:
            raise NotFoundError("PROFILE_NOT_FOUND", "User profile is required.")
        if quantity < 1 or quantity > self.settings.max_cart_item_quantity:
            raise UnprocessableError(
                code="INVALID_QUANTITY",
                message=f"Quantity must be between 1 and {self.settings.max_cart_item_quantity}.",
            )

        cart = get_or_create_cart(self.db, user.id, for_update=True)
        self._assert_version(cart, expected_version)

        item = self.db.execute(
            select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id)
        ).scalar_one_or_none()
        if item is None:
            raise NotFoundError("DISH_NOT_FOUND", f"Dish '{dish_id}' is not in the cart.")

        dish = self.db.get(Dish, dish_id)
        if dish is None:
            raise NotFoundError("DISH_NOT_FOUND", f"Dish '{dish_id}' does not exist.")
        restaurant = self.db.get(Restaurant, dish.restaurant_id)
        if restaurant is None:
            raise NotFoundError("RESTAURANT_NOT_FOUND", "Restaurant does not exist.")

        enforce_dish_allowed_for_order(
            dish=dish,
            restaurant=restaurant,
            profile=user.profile,
            clock=self.clock,
            enforce_open_hours=self.settings.enforce_open_hours,
            extra_allergens=extra_allergens,
            request_diet=request_diet,
        )

        now = self.clock.now_utc()
        item.quantity = quantity
        item.unit_price_paise_snapshot = dish.price_paise
        if max_budget_inr is not None or max_eta_minutes is not None:
            self.db.flush()
            self._enforce_cart_wide_constraints(
                user=user,
                cart=cart,
                restaurant=restaurant,
                max_budget_inr=max_budget_inr,
                max_eta_minutes=max_eta_minutes,
            )
        cart.version += 1
        cart.updated_at = now
        invalidate_cart_confirmations(self.db, cart.id, now)

        self.audit.record(
            source="rest",
            event_type="cart.item_updated",
            outcome="allowed",
            user_id=user.id,
            resource_type="cart",
            resource_id=str(cart.id),
            ip_address=ip_address,
            details={"dish_id": dish_id, "quantity": quantity, "cart_version": cart.version},
        )
        self.db.commit()
        return self._serialize_cart(user, cart)

    def remove_item(
        self,
        *,
        user: User,
        dish_id: str,
        expected_version: int | None = None,
        ip_address: str | None = None,
    ) -> CartResponse:
        cart = get_or_create_cart(self.db, user.id, for_update=True)
        self._assert_version(cart, expected_version)

        item = self.db.execute(
            select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id)
        ).scalar_one_or_none()
        if item is None:
            raise NotFoundError("DISH_NOT_FOUND", f"Dish '{dish_id}' is not in the cart.")

        self.db.delete(item)
        self.db.flush()

        remaining = self.db.execute(
            select(CartItem.id).where(CartItem.cart_id == cart.id)
        ).first()
        if remaining is None:
            cart.restaurant_id = None

        now = self.clock.now_utc()
        cart.version += 1
        cart.updated_at = now
        invalidate_cart_confirmations(self.db, cart.id, now)

        self.audit.record(
            source="rest",
            event_type="cart.item_removed",
            outcome="allowed",
            user_id=user.id,
            resource_type="cart",
            resource_id=str(cart.id),
            ip_address=ip_address,
            details={"dish_id": dish_id, "cart_version": cart.version},
        )
        self.db.commit()
        return self._serialize_cart(user, cart)

    def clear_cart(
        self,
        *,
        user: User,
        ip_address: str | None = None,
    ) -> CartResponse:
        cart = get_or_create_cart(self.db, user.id, for_update=True)
        self.db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        now = self.clock.now_utc()
        cart.restaurant_id = None
        cart.version += 1
        cart.updated_at = now
        invalidate_cart_confirmations(self.db, cart.id, now)

        self.audit.record(
            source="rest",
            event_type="cart.cleared",
            outcome="allowed",
            user_id=user.id,
            resource_type="cart",
            resource_id=str(cart.id),
            ip_address=ip_address,
            details={"cart_version": cart.version},
        )
        self.db.commit()
        return self._serialize_cart(user, cart)
