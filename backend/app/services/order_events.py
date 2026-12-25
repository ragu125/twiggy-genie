from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from datetime import datetime, timezone
from uuid import UUID

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.core.logging import redact_value
from app.models.catalog import Restaurant
from app.models.commerce import Order, OrderItem, OrderStatusHistory
from app.models.user import User
from app.services.order_simulator import (
    CANCELLABLE_STATUSES,
    TERMINAL_STATUSES,
    OrderSimulator,
    _as_utc,
    compute_remaining_eta_minutes,
)
from app.services.pricing import paise_to_rupees

STATUS_SEQUENCE_INDEX: dict[str, int] = {
    "placed": 1,
    "accepted": 2,
    "preparing": 3,
    "out_for_delivery": 4,
    "delivered": 5,
    "cancelled": 6,
}


def make_order_event_id(order_id: UUID, status: str) -> str:
    seq = STATUS_SEQUENCE_INDEX.get(status, 0)
    return f"{order_id}:{seq}:{status}"


def parse_order_event_cursor(last_event_id: str | None, order_id: UUID) -> int:
    """Return the last seen sequence index for this order, or 0 if invalid/foreign."""
    if not last_event_id:
        return 0
    parts = last_event_id.strip().split(":")
    if len(parts) != 3 or parts[0] != str(order_id):
        return 0
    try:
        seq = int(parts[1])
    except ValueError:
        return 0
    return max(0, seq)


def format_order_sse(
    event: str,
    data: dict,
    *,
    event_id: str | None = None,
    retry_ms: int | None = None,
) -> str:
    safe = redact_value(data)
    lines: list[str] = []
    if retry_ms is not None:
        lines.append(f"retry: {int(retry_ms)}")
    if event_id:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event}")
    lines.append(f"data: {json.dumps(safe, default=str)}")
    return "\n".join(lines) + "\n\n"


def _load_order_state(
    db: Session,
    *,
    order_id: UUID,
    user_id: UUID,
    settings: Settings,
    clock: Clock,
) -> tuple[Order, str | None, list[OrderStatusHistory], list[OrderItem], int, bool]:
    order = db.execute(
        select(Order).where(Order.id == order_id, Order.user_id == user_id)
    ).scalar_one_or_none()
    if order is None:
        raise NotFoundError("ORDER_NOT_FOUND", "Order not found.")

    sim = OrderSimulator(settings=settings, clock=clock)
    advanced = sim.advance_order_if_due(db, order)
    if advanced:
        db.commit()
        db.refresh(order)

    restaurant = db.get(Restaurant, order.restaurant_id)
    history = (
        db.execute(
            select(OrderStatusHistory)
            .where(OrderStatusHistory.order_id == order.id)
            .order_by(OrderStatusHistory.created_at.asc())
        )
        .scalars()
        .all()
    )
    items = (
        db.execute(
            select(OrderItem)
            .where(OrderItem.order_id == order.id)
            .order_by(OrderItem.dish_id.asc())
        )
        .scalars()
        .all()
    )
    remaining_eta = compute_remaining_eta_minutes(
        order=order,
        now_utc=clock.now_utc(),
        delivered_after_seconds=settings.sim_delivered_after_seconds,
    )
    return order, (restaurant.name if restaurant else None), history, items, remaining_eta, advanced


def _serialize_history(history: list[OrderStatusHistory]) -> list[dict]:
    return [
        {
            "from_status": ev.from_status,
            "to_status": ev.to_status,
            "note": ev.note,
            "created_at": _as_utc(ev.created_at).isoformat(),
            "event_id": make_order_event_id(ev.order_id, ev.to_status),
        }
        for ev in history
    ]


def build_order_event_payload(
    *,
    order: Order,
    restaurant_name: str | None,
    history: list[OrderStatusHistory],
    items: list[OrderItem],
    remaining_eta_minutes: int,
    now_utc: datetime,
    event_status: str | None = None,
) -> dict:
    status_for_id = event_status or order.status
    return {
        "event_id": make_order_event_id(order.id, status_for_id),
        "order_id": str(order.id),
        "order_number": order.order_number,
        "restaurant_id": order.restaurant_id,
        "restaurant_name": restaurant_name,
        "status": order.status,
        "cancellable": order.status in CANCELLABLE_STATUSES,
        "tracking_mode": "simulated",
        "eta_minutes": order.eta_minutes,
        "remaining_eta_minutes": remaining_eta_minutes,
        "delivery_address": order.delivery_address,
        "cancel_reason": order.cancel_reason,
        "cancelled_at": _as_utc(order.cancelled_at).isoformat() if order.cancelled_at else None,
        "timestamp": _as_utc(now_utc).isoformat(),
        "pricing": {
            "subtotal_paise": order.subtotal_paise,
            "tax_paise": order.tax_paise,
            "delivery_fee_paise": order.delivery_fee_paise,
            "total_paise": order.total_paise,
            "subtotal_rupees": str(paise_to_rupees(order.subtotal_paise)),
            "tax_rupees": str(paise_to_rupees(order.tax_paise)),
            "delivery_fee_rupees": str(paise_to_rupees(order.delivery_fee_paise)),
            "total_rupees": str(paise_to_rupees(order.total_paise)),
        },
        "items": [
            {
                "dish_id": it.dish_id,
                "dish_name_snapshot": it.dish_name_snapshot,
                "unit_price_paise": it.unit_price_paise,
                "unit_price_rupees": str(paise_to_rupees(it.unit_price_paise)),
                "quantity": it.quantity,
                "line_total_paise": it.line_total_paise,
                "line_total_rupees": str(paise_to_rupees(it.line_total_paise)),
            }
            for it in items
        ],
        "status_history": _serialize_history(history),
    }


def verify_order_ownership_and_snapshot(
    *,
    db: Session,
    order_id: UUID,
    user: User,
    settings: Settings,
    clock: Clock,
) -> tuple[Order, str | None, list[OrderStatusHistory], list[OrderItem], int]:
    order, rest_name, history, items, remaining_eta, _ = _load_order_state(
        db=db,
        order_id=order_id,
        user_id=user.id,
        settings=settings,
        clock=clock,
    )
    return order, rest_name, history, items, remaining_eta


async def stream_order_events(
    *,
    request: Request,
    order_id: UUID,
    user_id: UUID,
    last_event_id: str | None,
    session_factory: sessionmaker[Session],
    settings: Settings,
    clock_provider: Callable[[], Clock],
) -> AsyncIterator[str]:
    """Yield typed SSE frames strictly derived from persisted database state.

    Opens short-lived DB sessions per poll tick so connection pool slots are never
    held idle while waiting, and recovers missed transitions deterministically from
    `Last-Event-ID` across restarts and multiple workers.
    """
    poll_interval = max(0.05, float(settings.sse_poll_interval_seconds))
    heartbeat_interval = max(0.1, float(settings.sse_heartbeat_seconds))
    max_duration = max(0.5, float(settings.sse_max_stream_seconds))

    start_mono = time.monotonic()
    last_heartbeat = start_mono
    cursor_seq = parse_order_event_cursor(last_event_id, order_id)
    last_emitted_eta: int | None = None
    seen_statuses: set[str] = set()

    # Initial snapshot / missed-event catch-up
    clock = clock_provider()
    now_utc = clock.now_utc()
    try:
        with session_factory() as db:
            order, rest_name, history, items, remaining_eta, _ = _load_order_state(
                db=db,
                order_id=order_id,
                user_id=user_id,
                settings=settings,
                clock=clock,
            )
    except NotFoundError as exc:
        yield format_order_sse("error", {"code": exc.code, "message": exc.message})
        return

    # If client reconnected with Last-Event-ID, replay any missed transitions in order
    if cursor_seq > 0:
        for ev in history:
            ev_seq = STATUS_SEQUENCE_INDEX.get(ev.to_status, 0)
            seen_statuses.add(ev.to_status)
            if ev_seq > cursor_seq:
                event_name = (
                    "order_cancelled"
                    if ev.to_status == "cancelled"
                    else "order_delivered"
                    if ev.to_status == "delivered"
                    else "order_status_changed"
                )
                payload = build_order_event_payload(
                    order=order,
                    restaurant_name=rest_name,
                    history=history,
                    items=items,
                    remaining_eta_minutes=remaining_eta,
                    now_utc=now_utc,
                    event_status=ev.to_status,
                )
                payload["status"] = ev.to_status
                payload["note"] = ev.note
                yield format_order_sse(
                    event_name,
                    payload,
                    event_id=make_order_event_id(order.id, ev.to_status),
                    retry_ms=2000,
                )
    else:
        for ev in history:
            seen_statuses.add(ev.to_status)
        snap = build_order_event_payload(
            order=order,
            restaurant_name=rest_name,
            history=history,
            items=items,
            remaining_eta_minutes=remaining_eta,
            now_utc=now_utc,
        )
        yield format_order_sse(
            "order_snapshot",
            snap,
            event_id=make_order_event_id(order.id, order.status),
            retry_ms=2000,
        )

    last_emitted_eta = remaining_eta

    # If order is already terminal, emit terminal confirmation if fresh and close cleanly
    if order.status in TERMINAL_STATUSES:
        if cursor_seq == 0:
            term_event = "order_cancelled" if order.status == "cancelled" else "order_delivered"
            term_payload = build_order_event_payload(
                order=order,
                restaurant_name=rest_name,
                history=history,
                items=items,
                remaining_eta_minutes=0,
                now_utc=now_utc,
            )
            yield format_order_sse(
                term_event,
                term_payload,
                event_id=make_order_event_id(order.id, order.status),
            )
        return

    # Live loop with bounded lifetime & clean disconnect handling
    while (time.monotonic() - start_mono) < max_duration:
        if await request.is_disconnected():
            return
        await asyncio.sleep(poll_interval)
        if await request.is_disconnected():
            return

        clock = clock_provider()
        now_utc = clock.now_utc()
        try:
            with session_factory() as db:
                order, rest_name, history, items, remaining_eta, _ = _load_order_state(
                    db=db,
                    order_id=order_id,
                    user_id=user_id,
                    settings=settings,
                    clock=clock,
                )
        except NotFoundError as exc:
            yield format_order_sse("error", {"code": exc.code, "message": exc.message})
            return

        emitted_any = False
        for ev in history:
            if ev.to_status in seen_statuses:
                continue
            seen_statuses.add(ev.to_status)
            emitted_any = True
            event_name = (
                "order_cancelled"
                if ev.to_status == "cancelled"
                else "order_delivered"
                if ev.to_status == "delivered"
                else "order_status_changed"
            )
            payload = build_order_event_payload(
                order=order,
                restaurant_name=rest_name,
                history=history,
                items=items,
                remaining_eta_minutes=remaining_eta,
                now_utc=now_utc,
                event_status=ev.to_status,
            )
            payload["status"] = ev.to_status
            payload["note"] = ev.note
            yield format_order_sse(
                event_name,
                payload,
                event_id=make_order_event_id(order.id, ev.to_status),
            )

        if order.status in TERMINAL_STATUSES:
            return

        if remaining_eta != last_emitted_eta:
            last_emitted_eta = remaining_eta
            emitted_any = True
            yield format_order_sse(
                "eta_updated",
                {
                    "order_id": str(order.id),
                    "order_number": order.order_number,
                    "status": order.status,
                    "eta_minutes": order.eta_minutes,
                    "remaining_eta_minutes": remaining_eta,
                    "tracking_mode": "simulated",
                    "timestamp": _as_utc(now_utc).isoformat(),
                },
            )

        now_mono = time.monotonic()
        if not emitted_any and (now_mono - last_heartbeat) >= heartbeat_interval:
            last_heartbeat = now_mono
            yield format_order_sse(
                "heartbeat",
                {
                    "order_id": str(order.id),
                    "status": order.status,
                    "remaining_eta_minutes": remaining_eta,
                    "tracking_mode": "simulated",
                    "timestamp": _as_utc(now_utc).isoformat(),
                },
            )
