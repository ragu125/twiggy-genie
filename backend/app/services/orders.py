from __future__ import annotations

import secrets
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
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
from app.core.security import sha256_hex
from app.models.catalog import Restaurant
from app.models.commerce import (
    CartItem,
    Order,
    OrderConfirmation,
    OrderItem,
    OrderStatusHistory,
)
from app.models.user import User
from app.repositories.audit import AuditRepository
from app.schemas.cart import PriceBreakdownResponse
from app.schemas.orders import (
    OrderDetailResponse,
    OrderItemResponse,
    OrderListResponse,
    OrderStatusEventResponse,
    OrderSummaryResponse,
)
from app.services.cart import get_or_create_cart
from app.services.confirmation import (
    atomic_consume_confirmation,
    load_validated_cart_snapshot,
)
from app.services.order_simulator import (
    CANCELLABLE_STATUSES,
    OrderSimulator,
    compute_remaining_eta_minutes,
)
from app.services.pricing import paise_to_rupees


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _generate_order_number(now: datetime) -> str:
    return f"ORD-{now.strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"


class OrderService:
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
        self.simulator = OrderSimulator(settings=settings, clock=clock)

    def _to_detail(self, order: Order) -> OrderDetailResponse:
        restaurant = self.db.get(Restaurant, order.restaurant_id)
        items = self.db.execute(
            select(OrderItem)
            .where(OrderItem.order_id == order.id)
            .order_by(OrderItem.dish_id.asc())
        ).scalars().all()
        history = self.db.execute(
            select(OrderStatusHistory)
            .where(OrderStatusHistory.order_id == order.id)
            .order_by(OrderStatusHistory.created_at.asc())
        ).scalars().all()

        return OrderDetailResponse(
            id=order.id,
            order_number=order.order_number,
            user_id=order.user_id,
            restaurant_id=order.restaurant_id,
            restaurant_name=restaurant.name if restaurant else None,
            status=order.status,
            cancellable=order.status in CANCELLABLE_STATUSES,
            pricing=PriceBreakdownResponse(
                subtotal_paise=order.subtotal_paise,
                tax_paise=order.tax_paise,
                delivery_fee_paise=order.delivery_fee_paise,
                total_paise=order.total_paise,
                subtotal_rupees=paise_to_rupees(order.subtotal_paise),
                tax_rupees=paise_to_rupees(order.tax_paise),
                delivery_fee_rupees=paise_to_rupees(order.delivery_fee_paise),
                total_rupees=paise_to_rupees(order.total_paise),
                requires_high_value_confirm=order.total_paise
                > self.settings.high_value_order_threshold_paise,
            ),
            prep_minutes=order.prep_minutes,
            travel_minutes=order.travel_minutes,
            eta_minutes=order.eta_minutes,
            remaining_eta_minutes=compute_remaining_eta_minutes(
                order=order,
                now_utc=self.clock.now_utc(),
                delivered_after_seconds=self.settings.sim_delivered_after_seconds,
            ),
            tracking_mode="simulated",
            delivery_address=order.delivery_address,
            delivery_lat=order.delivery_lat,
            delivery_lng=order.delivery_lng,
            cancel_reason=order.cancel_reason,
            cancelled_at=order.cancelled_at,
            items=[
                OrderItemResponse(
                    dish_id=it.dish_id,
                    dish_name_snapshot=it.dish_name_snapshot,
                    unit_price_paise=it.unit_price_paise,
                    unit_price_rupees=paise_to_rupees(it.unit_price_paise),
                    quantity=it.quantity,
                    line_total_paise=it.line_total_paise,
                    line_total_rupees=paise_to_rupees(it.line_total_paise),
                )
                for it in items
            ],
            status_history=[
                OrderStatusEventResponse(
                    from_status=ev.from_status,
                    to_status=ev.to_status,
                    note=ev.note,
                    created_at=ev.created_at,
                )
                for ev in history
            ],
            created_at=order.created_at,
            updated_at=order.updated_at,
        )

    def place_order(
        self,
        *,
        user: User,
        confirmation_id: str | None,
        ip_address: str | None = None,
    ) -> OrderDetailResponse:
        if not confirmation_id or not confirmation_id.strip():
            raise UnprocessableError(
                code="CONFIRMATION_REQUIRED",
                message="A valid confirmation_id from order preview is required to place an order.",
            )

        token_hash = sha256_hex(confirmation_id.strip())
        stmt = select(OrderConfirmation).where(OrderConfirmation.token_hash == token_hash)
        if self.db.bind is not None and self.db.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        confirmation = self.db.execute(stmt).scalar_one_or_none()

        # Unknown OR belongs to another user -> uniform error (prevents token probing)
        if confirmation is None or confirmation.user_id != user.id:
            self.audit.record(
                source="rest",
                event_type="order.place",
                outcome="blocked",
                user_id=user.id,
                reason_code="CONFIRMATION_INVALID",
                ip_address=ip_address,
            )
            self.db.commit()
            raise AppError(
                code="CONFIRMATION_INVALID",
                message="Invalid confirmation ID.",
                status_code=400,
            )

        now = self.clock.now_utc()
        if confirmation.status == "consumed":
            self.audit.record(
                source="rest",
                event_type="order.place",
                outcome="blocked",
                user_id=user.id,
                resource_type="order_confirmation",
                resource_id=str(confirmation.id),
                reason_code="CONFIRMATION_REPLAY",
                ip_address=ip_address,
            )
            self.db.commit()
            raise ConflictError(
                code="CONFIRMATION_INVALID",
                message="This confirmation ID has already been used.",
                details={"reason": "already_consumed"},
            )

        if confirmation.status == "invalidated":
            raise ConflictError(
                code="CART_CHANGED",
                message="Cart or order constraints changed since preview. Please preview again.",
            )

        if _as_utc(confirmation.expires_at) <= now or confirmation.status == "expired":
            confirmation.status = "expired"
            confirmation.updated_at = now
            self.audit.record(
                source="rest",
                event_type="order.place",
                outcome="blocked",
                user_id=user.id,
                resource_type="order_confirmation",
                resource_id=str(confirmation.id),
                reason_code="CONFIRMATION_EXPIRED",
                ip_address=ip_address,
            )
            self.db.commit()
            raise GoneError(
                code="CONFIRMATION_EXPIRED",
                message="Confirmation ID has expired. Please preview your order again.",
            )

        cart = get_or_create_cart(self.db, user.id, for_update=True)
        if cart.id != confirmation.cart_id or cart.version != confirmation.cart_version:
            raise ConflictError(
                code="CART_CHANGED",
                message="Cart was modified since preview. Please preview your order again.",
            )

        # Re-validate all live safety constraints, prices, address, profile, and payload hash
        (
            restaurant,
            item_responses,
            resolved_address,
            resolved_lat,
            resolved_lng,
            eta,
            breakdown,
            _profile_hash,
            recomputed_payload_hash,
        ) = load_validated_cart_snapshot(
            db=self.db,
            user=user,
            cart=cart,
            delivery_address_override=confirmation.delivery_address,
            delivery_lat_override=confirmation.delivery_lat,
            delivery_lng_override=confirmation.delivery_lng,
            max_budget_inr=None,
            clock=self.clock,
            settings=self.settings,
        )

        if recomputed_payload_hash != confirmation.payload_hash:
            raise ConflictError(
                code="CART_CHANGED",
                message="Order payload, prices, address, or profile changed since preview.",
            )

        # Enforce server-side second-step confirmation for orders strictly above INR 2,000
        if (
            confirmation.requires_high_value_confirm
            or breakdown.requires_high_value_confirm
        ) and confirmation.high_value_confirmed_at is None:
            self.audit.record(
                source="rest",
                event_type="order.place",
                outcome="blocked",
                user_id=user.id,
                resource_type="order_confirmation",
                resource_id=str(confirmation.id),
                reason_code="HIGH_VALUE_CONFIRMATION_REQUIRED",
                ip_address=ip_address,
                details={"total_paise": breakdown.total_paise},
            )
            self.db.commit()
            raise ConflictError(
                code="HIGH_VALUE_CONFIRMATION_REQUIRED",
                message=(
                    "Orders above INR 2,000 require explicit high-value confirmation via "
                    "/api/orders/confirm-high-value before placement."
                ),
                details={"total_paise": breakdown.total_paise},
            )

        # Atomic conditional consume + unique FK order insert inside ONE transaction
        try:
            consumed = atomic_consume_confirmation(
                db=self.db,
                confirmation=confirmation,
                user_id=user.id,
                cart_version=cart.version,
                now=now,
            )
            if not consumed:
                self.db.rollback()
                raise ConflictError(
                    code="CONFIRMATION_INVALID",
                    message="Confirmation ID could not be consumed (already used, expired, or stale).",
                )

            order = Order(
                order_number=_generate_order_number(now),
                user_id=user.id,
                restaurant_id=restaurant.id,
                confirmation_id=confirmation.id,
                status="placed",
                subtotal_paise=breakdown.subtotal_paise,
                tax_paise=breakdown.tax_paise,
                delivery_fee_paise=breakdown.delivery_fee_paise,
                total_paise=breakdown.total_paise,
                prep_minutes=eta.prep_minutes,
                travel_minutes=eta.travel_minutes,
                eta_minutes=eta.eta_minutes,
                delivery_address=resolved_address,
                delivery_lat=resolved_lat if resolved_lat is not None else float(restaurant.lat),
                delivery_lng=resolved_lng if resolved_lng is not None else float(restaurant.lng),
                created_at=now,
                updated_at=now,
            )
            self.db.add(order)
            self.db.flush()

            for item in item_responses:
                self.db.add(
                    OrderItem(
                        order_id=order.id,
                        dish_id=item.dish_id,
                        dish_name_snapshot=item.name,
                        unit_price_paise=item.unit_price_paise,
                        quantity=item.quantity,
                        line_total_paise=item.line_total_paise,
                        created_at=now,
                        updated_at=now,
                    )
                )

            self.db.add(
                OrderStatusHistory(
                    order_id=order.id,
                    from_status=None,
                    to_status="placed",
                    note="Order placed successfully.",
                    created_at=now,
                )
            )

            # Clear cart atomically and bump version
            self.db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
            cart.restaurant_id = None
            cart.version += 1
            cart.updated_at = now

            self.audit.record(
                source="rest",
                event_type="order.placed",
                outcome="allowed",
                user_id=user.id,
                resource_type="order",
                resource_id=str(order.id),
                ip_address=ip_address,
                details={
                    "order_number": order.order_number,
                    "restaurant_id": restaurant.id,
                    "total_paise": order.total_paise,
                },
            )
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError(
                code="CONFIRMATION_INVALID",
                message="Confirmation ID has already been consumed for another order.",
            ) from exc

        return self._to_detail(order)

    def list_orders(
        self,
        *,
        user: User,
        limit: int = 20,
        offset: int = 0,
    ) -> OrderListResponse:
        total = int(
            self.db.execute(
                select(func.count(Order.id)).where(Order.user_id == user.id)
            ).scalar_one()
        )
        orders = (
            self.db.execute(
                select(Order)
                .where(Order.user_id == user.id)
                .order_by(Order.created_at.desc(), Order.id.asc())
                .limit(limit)
                .offset(offset)
            )
            .scalars()
            .all()
        )
        dirty = False
        for order in orders:
            if self.simulator.advance_order_if_due(self.db, order):
                dirty = True
        if dirty:
            self.db.commit()

        summaries: list[OrderSummaryResponse] = []
        for order in orders:
            rest = self.db.get(Restaurant, order.restaurant_id)
            item_count = int(
                self.db.execute(
                    select(func.coalesce(func.sum(OrderItem.quantity), 0)).where(
                        OrderItem.order_id == order.id
                    )
                ).scalar_one()
            )
            summaries.append(
                OrderSummaryResponse(
                    id=order.id,
                    order_number=order.order_number,
                    restaurant_id=order.restaurant_id,
                    restaurant_name=rest.name if rest else None,
                    status=order.status,
                    total_paise=order.total_paise,
                    total_rupees=paise_to_rupees(order.total_paise),
                    eta_minutes=order.eta_minutes,
                    remaining_eta_minutes=compute_remaining_eta_minutes(
                        order=order,
                        now_utc=self.clock.now_utc(),
                        delivered_after_seconds=self.settings.sim_delivered_after_seconds,
                    ),
                    tracking_mode="simulated",
                    item_count=item_count,
                    created_at=order.created_at,
                    updated_at=order.updated_at,
                )
            )
        return OrderListResponse(items=summaries, total=total, limit=limit, offset=offset)

    def get_order(self, *, user: User, order_id: UUID) -> OrderDetailResponse:
        order = self.db.execute(
            select(Order).where(Order.id == order_id, Order.user_id == user.id)
        ).scalar_one_or_none()
        if order is None:
            # Uniform 404 prevents cross-user existence probing
            raise NotFoundError("ORDER_NOT_FOUND", "Order not found.")

        if self.simulator.advance_order_if_due(self.db, order):
            self.db.commit()
        return self._to_detail(order)

    def cancel_order(
        self,
        *,
        user: User,
        order_id: UUID,
        reason: str | None = None,
        ip_address: str | None = None,
    ) -> OrderDetailResponse:
        stmt = select(Order).where(Order.id == order_id, Order.user_id == user.id)
        if self.db.bind is not None and self.db.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        order = self.db.execute(stmt).scalar_one_or_none()
        if order is None:
            raise NotFoundError("ORDER_NOT_FOUND", "Order not found.")

        # Catch up simulator first so an already out-for-delivery/delivered order cannot be cancelled
        if self.simulator.advance_order_if_due(self.db, order):
            self.db.flush()

        if order.status not in CANCELLABLE_STATUSES:
            self.db.commit()
            raise ConflictError(
                code="ORDER_NOT_CANCELLABLE",
                message=f"Order cannot be cancelled while status is '{order.status}'.",
                details={
                    "order_id": str(order.id),
                    "current_status": order.status,
                    "cancellable_statuses": sorted(CANCELLABLE_STATUSES),
                },
            )

        now = self.clock.now_utc()
        prev_status = order.status
        res = self.db.execute(
            update(Order)
            .where(
                Order.id == order.id,
                Order.user_id == user.id,
                Order.status.in_(tuple(CANCELLABLE_STATUSES)),
            )
            .values(
                status="cancelled",
                cancel_reason=reason.strip() if reason else "Cancelled by user.",
                cancelled_at=now,
                updated_at=now,
            )
        )
        if (res.rowcount or 0) != 1:
            self.db.rollback()
            raise ConflictError(
                code="ORDER_NOT_CANCELLABLE",
                message="Order state changed and can no longer be cancelled.",
            )

        self.db.add(
            OrderStatusHistory(
                order_id=order.id,
                from_status=prev_status,
                to_status="cancelled",
                note=reason.strip() if reason else "Cancelled by user.",
                created_at=now,
            )
        )
        self.audit.record(
            source="rest",
            event_type="order.cancelled",
            outcome="allowed",
            user_id=user.id,
            resource_type="order",
            resource_id=str(order.id),
            ip_address=ip_address,
            details={"from_status": prev_status},
        )
        self.db.commit()
        self.db.refresh(order)
        return self._to_detail(order)
