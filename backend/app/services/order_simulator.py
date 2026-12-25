from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ConflictError
from app.models.commerce import Order, OrderStatusHistory

FORWARD_LIFECYCLE: tuple[str, ...] = (
    "placed",
    "accepted",
    "preparing",
    "out_for_delivery",
    "delivered",
)
CANCELLABLE_STATUSES: frozenset[str] = frozenset({"placed", "accepted", "preparing"})
TERMINAL_STATUSES: frozenset[str] = frozenset({"delivered", "cancelled"})

VALID_TRANSITIONS: dict[str, frozenset[str]] = {
    "placed": frozenset({"accepted", "cancelled"}),
    "accepted": frozenset({"preparing", "cancelled"}),
    "preparing": frozenset({"out_for_delivery", "cancelled"}),
    "out_for_delivery": frozenset({"delivered"}),
    "delivered": frozenset(),
    "cancelled": frozenset(),
}

STATUS_NOTES: dict[str, str] = {
    "accepted": "Restaurant accepted the order.",
    "preparing": "Kitchen is preparing your order.",
    "out_for_delivery": "Order picked up and out for delivery.",
    "delivered": "Order delivered.",
}


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def assert_valid_transition(current_status: str, target_status: str) -> None:
    allowed = VALID_TRANSITIONS.get(current_status, frozenset())
    if target_status not in allowed:
        raise ConflictError(
            code="INVALID_ORDER_TRANSITION",
            message=f"Cannot transition order from '{current_status}' to '{target_status}'.",
            details={"from_status": current_status, "to_status": target_status},
        )


def compute_remaining_eta_minutes(
    *,
    order: Order,
    now_utc: datetime,
    delivered_after_seconds: int,
) -> int:
    """Compute deterministic simulated remaining ETA (minutes) without fake GPS data."""
    if order.status in TERMINAL_STATUSES:
        return 0
    created_utc = _as_utc(order.created_at)
    elapsed_sec = max(0.0, (now_utc - created_utc).total_seconds())
    # If simulation timeline is shorter than nominal ETA, scale remaining ETA smoothly
    # toward 1 min right before simulated delivery so UI progress feels truthful.
    if delivered_after_seconds > 0 and delivered_after_seconds < order.eta_minutes * 60:
        fraction_done = min(0.99, elapsed_sec / float(delivered_after_seconds))
        return max(1, int(round(order.eta_minutes * (1.0 - fraction_done))))
    elapsed_min = int(elapsed_sec // 60)
    return max(1, int(order.eta_minutes) - elapsed_min)


class OrderSimulator:
    """Deterministic, restart-safe order lifecycle simulator.

    Computes due transitions purely from persisted order.created_at + configured
    transition offsets and uses UNIQUE(order_id, to_status) on order_status_history
    so duplicate transitions cannot occur across restarts or concurrent polls.
    """

    def __init__(self, settings: Settings, clock: Clock) -> None:
        self.settings = settings
        self.clock = clock

    def _schedule(self) -> list[tuple[str, int]]:
        return [
            ("accepted", self.settings.sim_accepted_after_seconds),
            ("preparing", self.settings.sim_preparing_after_seconds),
            ("out_for_delivery", self.settings.sim_out_for_delivery_after_seconds),
            ("delivered", self.settings.sim_delivered_after_seconds),
        ]

    def advance_order_if_due(self, db: Session, order: Order) -> bool:
        if order.status in TERMINAL_STATUSES:
            return False

        created_utc = _as_utc(order.created_at)
        now_utc = self.clock.now_utc()
        elapsed_seconds = (now_utc - created_utc).total_seconds()
        if elapsed_seconds < 0:
            return False

        existing_statuses = {
            row[0]
            for row in db.execute(
                select(OrderStatusHistory.to_status).where(
                    OrderStatusHistory.order_id == order.id
                )
            ).all()
        }

        changed = False
        for target_status, offset_seconds in self._schedule():
            if elapsed_seconds < offset_seconds:
                break
            if target_status in existing_statuses:
                continue
            if target_status not in VALID_TRANSITIONS.get(order.status, frozenset()):
                continue

            prev_status = order.status
            transition_time = created_utc + timedelta(seconds=offset_seconds)
            try:
                with db.begin_nested():
                    history = OrderStatusHistory(
                        order_id=order.id,
                        from_status=prev_status,
                        to_status=target_status,
                        note=STATUS_NOTES.get(target_status, f"Order moved to {target_status}."),
                        created_at=transition_time,
                    )
                    db.add(history)
                    order.status = target_status
                    order.updated_at = transition_time
                    db.flush()
                existing_statuses.add(target_status)
                changed = True
            except IntegrityError:
                # Another worker already recorded this exact transition; stay idempotent.
                existing_statuses.add(target_status)

        return changed
