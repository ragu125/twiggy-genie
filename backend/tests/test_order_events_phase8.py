from __future__ import annotations

import asyncio
import json
from datetime import timedelta

import pytest
from starlette.requests import Request

from app.core.clock import FixedClock
from app.core.errors import ConflictError
from app.core.security import create_access_token
from app.services.order_events import (
    make_order_event_id,
    parse_order_event_cursor,
    stream_order_events,
)
from app.services.order_simulator import assert_valid_transition, compute_remaining_eta_minutes
from app.models.commerce import Order


def _parse_sse(raw: str) -> list[dict]:
    blocks = [b for b in raw.replace("\r\n", "\n").split("\n\n") if b.strip()]
    out = []
    for block in blocks:
        ev = {}
        for line in block.split("\n"):
            if line.startswith("id:"):
                ev["id"] = line[3:].strip()
            elif line.startswith("event:"):
                ev["event"] = line[6:].strip()
            elif line.startswith("data:"):
                ev["data"] = json.loads(line[5:].strip())
        if ev:
            out.append(ev)
    return out


def _eval_headers(client, diet="veg", city="Bengaluru", budget=2000):
    resp = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": [], "city": city, "budget": budget},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def _place_order(client, headers, address="12 MG Road, Bengaluru") -> dict:
    assert (
        client.post(
            "/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 1}
        ).status_code
        == 200
    )
    prev = client.post(
        "/api/orders/preview", headers=headers, json={"delivery_address": address}
    ).json()
    placed = client.post(
        "/api/orders/place",
        headers=headers,
        json={"confirmation_id": prev["confirmation_id"]},
    )
    assert placed.status_code == 201
    return placed.json()


def test_invalid_and_backward_order_transitions_rejected():
    with pytest.raises(ConflictError):
        assert_valid_transition("delivered", "preparing")
    with pytest.raises(ConflictError):
        assert_valid_transition("cancelled", "accepted")
    with pytest.raises(ConflictError):
        assert_valid_transition("out_for_delivery", "cancelled")
    with pytest.raises(ConflictError):
        assert_valid_transition("placed", "delivered")
    # Valid forward transition
    assert_valid_transition("placed", "accepted")
    assert_valid_transition("preparing", "cancelled")


def test_order_sse_auth_isolation_and_no_query_token(client, test_settings):
    h1 = _eval_headers(client)
    h2 = _eval_headers(client)
    order = _place_order(client, h1)
    oid = order["id"]

    # Missing token rejected
    assert client.get(f"/api/orders/{oid}/events").status_code == 401

    # Token passed in URL query parameter MUST NOT authenticate
    raw_tok = h1["Authorization"].split(" ", 1)[1]
    assert client.get(f"/api/orders/{oid}/events?token={raw_tok}").status_code == 401

    # Expired JWT rejected
    expired = create_access_token(
        settings=test_settings,
        user_id=order["user_id"],
        role="eval",
        scopes=["mcp", "commerce"],
        expires_minutes=-5,
    )
    assert (
        client.get(
            f"/api/orders/{oid}/events",
            headers={"Authorization": f"Bearer {expired}"},
        ).status_code
        == 401
    )

    # Cross-user SSE access returns uniform 404 before opening stream
    assert client.get(f"/api/orders/{oid}/events", headers=h2).status_code == 404


def test_order_sse_snapshot_progression_reconnect_and_terminal_close(
    client, test_clock, test_settings
):
    h = _eval_headers(client)
    order = _place_order(client, h)
    oid = order["id"]
    base = test_clock.now_ist()

    # Use fast stream parameters for deterministic unit verification
    test_settings.sse_poll_interval_seconds = 0.05
    test_settings.sse_heartbeat_seconds = 0.12
    test_settings.sse_max_stream_seconds = 0.30

    # Advance directly to delivered so stream emits snapshot + terminal event and closes
    test_clock.set(base + timedelta(seconds=200))
    resp = client.get(f"/api/orders/{oid}/events", headers=h)
    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers["content-type"]
    assert resp.headers.get("x-accel-buffering") == "no"
    events = _parse_sse(resp.text)
    assert events[0]["event"] == "order_snapshot"
    assert events[0]["data"]["tracking_mode"] == "simulated"
    assert events[0]["data"]["status"] == "delivered"
    assert events[0]["data"]["remaining_eta_minutes"] == 0
    assert events[-1]["event"] == "order_delivered"

    # Reconnect with Last-Event-ID at 'placed' (seq 1) must replay missed transitions ONLY
    cursor = make_order_event_id(order["id"], "placed")
    assert parse_order_event_cursor(cursor, order["id"]) == 1
    assert parse_order_event_cursor("other-order:1:placed", order["id"]) == 0
    replay_resp = client.get(
        f"/api/orders/{oid}/events",
        headers={**h, "Last-Event-ID": cursor},
    )
    replay_events = _parse_sse(replay_resp.text)
    replayed_statuses = [e["data"]["status"] for e in replay_events]
    assert "placed" not in replayed_statuses
    assert replayed_statuses == ["accepted", "preparing", "out_for_delivery", "delivered"]
    assert replay_events[-1]["event"] == "order_delivered"


def test_order_sse_live_progression_heartbeat_and_cancelled_terminal(
    client, test_clock, test_settings
):
    h = _eval_headers(client)
    o1 = _place_order(client, h, "Addr 1")
    o2 = _place_order(client, h, "Addr 2")
    base = test_clock.now_ist()

    # Cancel o2 while eligible, then advance clock — o2 must NEVER resume
    cancel_resp = client.post(
        f"/api/orders/{o2['id']}/cancel",
        headers=h,
        json={"reason": "Changed mind"},
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"

    # Duplicate cancellation returns 409 ORDER_NOT_CANCELLABLE
    dup_cancel = client.post(f"/api/orders/{o2['id']}/cancel", headers=h, json={})
    assert dup_cancel.status_code == 409
    assert dup_cancel.json()["error"]["code"] == "ORDER_NOT_CANCELLABLE"

    test_clock.set(base + timedelta(seconds=300))
    test_settings.sse_max_stream_seconds = 0.2
    o2_sse = _parse_sse(client.get(f"/api/orders/{o2['id']}/events", headers=h).text)
    assert o2_sse[0]["data"]["status"] == "cancelled"
    assert o2_sse[-1]["event"] == "order_cancelled"

    # Meanwhile o1 progressed independently to delivered
    assert client.get(f"/api/orders/{o1['id']}", headers=h).json()["status"] == "delivered"

    # Test live async generator emits heartbeat when status stays steady
    o3 = _place_order(client, h, "Addr 3")
    test_settings.sse_poll_interval_seconds = 0.05
    test_settings.sse_heartbeat_seconds = 0.08
    test_settings.sse_max_stream_seconds = 0.22

    async def _collect_with_heartbeat() -> list[dict]:
        scope = {"type": "http", "method": "GET", "path": "/", "headers": []}

        async def _receive():
            await asyncio.sleep(3600)
            return {"type": "http.disconnect"}

        req = Request(scope, receive=_receive)
        chunks = []
        async for chunk in stream_order_events(
            request=req,
            order_id=__import__("uuid").UUID(o3["id"]),
            user_id=__import__("uuid").UUID(o3["user_id"]),
            last_event_id=None,
            session_factory=client.app.state.session_factory,
            settings=test_settings,
            clock_provider=lambda: FixedClock(base + timedelta(seconds=301)),
        ):
            chunks.append(chunk)
        return _parse_sse("".join(chunks))

    live_events = asyncio.run(_collect_with_heartbeat())
    names = [e["event"] for e in live_events]
    assert "order_snapshot" in names
    assert "heartbeat" in names


def test_remaining_eta_scales_smoothly_and_zero_on_terminal(db_session, test_clock, client):
    h = _eval_headers(client)
    o = _place_order(client, h)
    db_order = db_session.get(Order, __import__("uuid").UUID(o["id"]))
    assert db_order is not None
    created = test_clock.now_utc()

    eta_start = compute_remaining_eta_minutes(
        order=db_order, now_utc=created, delivered_after_seconds=150
    )
    eta_mid = compute_remaining_eta_minutes(
        order=db_order, now_utc=created + timedelta(seconds=75), delivered_after_seconds=150
    )
    assert eta_start >= eta_mid >= 1

    db_order.status = "delivered"
    assert (
        compute_remaining_eta_minutes(
            order=db_order, now_utc=created + timedelta(seconds=200), delivered_after_seconds=150
        )
        == 0
    )
