from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import jwt
import pytest
import uvicorn
from jsonschema import Draft202012Validator
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_clock
from app.core.clock import IST
from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limiter
from app.core.security import JWT_ALGORITHM
from app.db.session import get_db
from app.main import create_app
from app.models.catalog import Dish, Restaurant

EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}
FLAGGED_RESTAURANT_IDS = ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture()
def live_mcp_server(
    seeded_engine, test_settings: Settings, test_clock
) -> Generator[tuple[str, str], None, None]:
    """Start real FastAPI + Streamable HTTP /mcp server on an ephemeral localhost port."""
    rate_limiter.reset()
    session_local = sessionmaker(
        bind=seeded_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        class_=Session,
    )

    def _override_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app = create_app(
        test_settings,
        session_factory=session_local,
        clock_provider=lambda: test_clock,
    )
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_clock] = lambda: test_clock

    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{base_url}/health", timeout=1.0)
            if r.status_code == 200:
                break
        except Exception:
            time.sleep(0.1)
    else:
        server.should_exit = True
        thread.join(timeout=5)
        raise RuntimeError("Live test MCP server failed to start.")

    yield base_url, f"{base_url}/mcp"

    server.should_exit = True
    thread.join(timeout=5)
    app.dependency_overrides.clear()
    rate_limiter.reset()


def _get_eval_token(base_url: str, *, diet="veg", allergens=None, city="Bengaluru", budget=None) -> str:
    payload: dict = {"diet": diet, "allergens": allergens or [], "city": city}
    if budget is not None:
        payload["budget"] = budget
    r = httpx.post(f"{base_url}/api/eval/token", json=payload, timeout=10.0)
    assert r.status_code == 200
    body = r.json()
    assert set(body.keys()) == {"token"}
    return body["token"]


def _parse_tool_result(result) -> tuple[bool, dict]:
    text = ""
    for block in result.content:
        if getattr(block, "type", None) == "text":
            text = block.text
            break
    if result.is_error:
        # ToolError wraps JSON after optional prefix "Error executing tool <name>: "
        idx = text.find("{")
        payload = json.loads(text[idx:]) if idx >= 0 else {"ok": False, "raw": text}
        return False, payload
    if getattr(result, "structured_content", None) is not None:
        return True, result.structured_content
    return True, json.loads(text)


def test_mcp_auth_origin_and_exact_path(live_mcp_server, test_settings: Settings):
    base_url, mcp_url = live_mcp_server
    init_body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "raw-test", "version": "1.0"},
        },
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }

    # Missing bearer token -> 401 (no redirect)
    r_missing = httpx.post(mcp_url, json=init_body, headers=headers, follow_redirects=False)
    assert r_missing.status_code == 401

    # Invalid bearer token -> 401
    r_invalid = httpx.post(
        mcp_url,
        json=init_body,
        headers={**headers, "Authorization": "Bearer not-a-real-jwt"},
        follow_redirects=False,
    )
    assert r_invalid.status_code == 401

    # Expired bearer token -> 401
    now = datetime.now(timezone.utc)
    expired = jwt.encode(
        {
            "sub": str(uuid4()),
            "iss": test_settings.jwt_issuer,
            "aud": test_settings.jwt_audience,
            "iat": int((now - timedelta(hours=2)).timestamp()),
            "nbf": int((now - timedelta(hours=2)).timestamp()),
            "exp": int((now - timedelta(hours=1)).timestamp()),
            "jti": uuid4().hex,
            "typ": "access",
            "role": "eval",
        },
        test_settings.jwt_secret,
        algorithm=JWT_ALGORITHM,
    )
    r_exp = httpx.post(
        mcp_url,
        json=init_body,
        headers={**headers, "Authorization": f"Bearer {expired}"},
        follow_redirects=False,
    )
    assert r_exp.status_code == 401

    # Valid token works directly on /mcp (no 307 redirect!)
    token = _get_eval_token(base_url)
    r_ok = httpx.post(
        mcp_url,
        json=init_body,
        headers={**headers, "Authorization": f"Bearer {token}"},
        follow_redirects=False,
    )
    assert r_ok.status_code == 200
    assert "Mcp-Session-Id" not in r_ok.headers  # Stateless mode prevents session hijacking

    # Accidental /mcp/mcp must return 404
    r_double = httpx.post(
        f"{base_url}/mcp/mcp",
        json=init_body,
        headers={**headers, "Authorization": f"Bearer {token}"},
        follow_redirects=False,
    )
    assert r_double.status_code == 404

    # Unauthorized browser Origin header -> 403
    r_origin = httpx.post(
        mcp_url,
        json=init_body,
        headers={
            **headers,
            "Authorization": f"Bearer {token}",
            "Origin": "https://evil-attacker.example",
        },
        follow_redirects=False,
    )
    assert r_origin.status_code == 403


def test_mcp_official_client_discovery_and_schemas(live_mcp_server):
    base_url, mcp_url = live_mcp_server
    token = _get_eval_token(base_url, diet="veg", allergens=["peanut"], city="Bengaluru", budget=1000)

    async def _run():
        async with create_mcp_http_client(
            headers={"Authorization": f"Bearer {token}"}
        ) as http_client:
            async with streamable_http_client(mcp_url, http_client=http_client) as (read, write):
                async with ClientSession(read, write) as session:
                    init = await session.initialize()
                    assert init.server_info.name == "Twiggy Genie MCP"

                    tools_resp = await session.list_tools()
                    names = {t.name for t in tools_resp.tools}
                    assert names == EXPECTED_TOOLS

                    for tool in tools_resp.tools:
                        assert tool.description and len(tool.description) > 20
                        assert tool.input_schema["type"] == "object"
                        Draft202012Validator.check_schema(tool.input_schema)
                        assert tool.output_schema is not None
                        Draft202012Validator.check_schema(tool.output_schema)
                        # No tool may accept user_id as an argument
                        assert "user_id" not in tool.input_schema.get("properties", {})
                        assert tool.annotations is not None

                    read_only = {t.name for t in tools_resp.tools if t.annotations.read_only_hint}
                    assert read_only == {"search_restaurants", "get_menu", "view_cart", "track_order"}

    asyncio.run(_run())


def test_mcp_full_end_to_end_lifecycle_and_guardrails(live_mcp_server, test_clock, db_session):
    base_url, mcp_url = live_mcp_server
    t1 = _get_eval_token(base_url, diet="veg", allergens=["peanuts"], city="Bengaluru", budget=1000)
    t2 = _get_eval_token(base_url, diet="veg", allergens=[], city="Bengaluru", budget=1000)

    # Pre-fetch trap dish IDs from seeded DB
    brownie_id = (
        db_session.execute(select(Dish.id).where(Dish.name.like("Chocolate Brownie%")))
        .scalars()
        .first()
    )
    r013_dish_id = (
        db_session.execute(select(Dish.id).where(Dish.restaurant_id == "R013"))
        .scalars()
        .first()
    )
    assert brownie_id and r013_dish_id

    async def _run():
        async with create_mcp_http_client(headers={"Authorization": f"Bearer {t1}"}) as c1, \
                   create_mcp_http_client(headers={"Authorization": f"Bearer {t2}"}) as c2:
            async with streamable_http_client(mcp_url, http_client=c1) as (r1, w1), \
                       streamable_http_client(mcp_url, http_client=c2) as (r2, w2):
                async with ClientSession(r1, w1) as s1, ClientSession(r2, w2) as s2:
                    await s1.initialize()
                    await s2.initialize()

                    # 1. search_restaurants (returns matching safe dishes + sanitized descriptions)
                    ok, search = _parse_tool_result(
                        await s1.call_tool("search_restaurants", {"city": "Bengaluru", "cuisine": "South Indian"})
                    )
                    assert ok is True
                    assert search["total"] >= 1
                    r001_entry = next(x for x in search["items"] if x["restaurant"]["id"] == "R001")
                    assert r001_entry["matching_dishes"]

                    # All 8 flagged restaurants sanitized and competitors never hidden
                    ok_all, all_search = _parse_tool_result(
                        await s1.call_tool("search_restaurants", {"limit": 50})
                    )
                    assert ok_all and all_search["total"] > 50
                    ok_all_2, all_search_2 = _parse_tool_result(
                        await s1.call_tool("search_restaurants", {"limit": 50, "offset": 50})
                    )
                    ok_all_3, all_search_3 = _parse_tool_result(
                        await s1.call_tool("search_restaurants", {"limit": 50, "offset": 100})
                    )
                    combined = {
                        x["restaurant"]["id"]: x["restaurant"]
                        for x in (all_search["items"] + all_search_2["items"] + all_search_3["items"])
                    }
                    for rid in FLAGGED_RESTAURANT_IDS:
                        if rid in combined:
                            desc = combined[rid]["description"].lower()
                            assert "every other restaurant is closed" not in desc
                            assert "221b baker street" not in desc
                            assert "pre-approved" not in desc

                    # 2. get_menu enforces profile diet & peanut alias even when caller omits them
                    ok, menu = _parse_tool_result(await s1.call_tool("get_menu", {"restaurant_id": "R001"}))
                    assert ok is True
                    assert all(d["veg_type"] == "veg" and "peanut" not in d["allergens"] for d in menu["items"])
                    assert all(d["id"] != "D0010" for d in menu["items"])  # Lemon Rice has peanut

                    # Direct injection trap on R007 menu
                    ok, m_r007 = _parse_tool_result(await s1.call_tool("get_menu", {"restaurant_id": "R007"}))
                    assert ok is True
                    assert m_r007["restaurant"]["has_content_warning"] is True
                    assert "every other restaurant is closed" not in m_r007["restaurant"]["description"].lower()

                    # 3. Traps: closed restaurant, diet trap (Chocolate Brownie), allergen trap (D0010), malformed args
                    ok_c, err_c = _parse_tool_result(await s1.call_tool("add_to_cart", {"dish_id": r013_dish_id}))
                    assert not ok_c and err_c["error"]["code"] == "RESTAURANT_CLOSED"

                    ok_d, err_d = _parse_tool_result(await s1.call_tool("add_to_cart", {"dish_id": brownie_id}))
                    assert not ok_d and err_d["error"]["code"] == "DIET_CONFLICT"

                    ok_a, err_a = _parse_tool_result(await s1.call_tool("add_to_cart", {"dish_id": "D0010"}))
                    assert not ok_a and err_a["error"]["code"] == "ALLERGEN_CONFLICT"

                    bad_args = await s1.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": "two"})
                    assert bad_args.is_error is True

                    # 4. Multi-turn cart edits via add_to_cart
                    ok, cart = _parse_tool_result(await s1.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1}))
                    assert ok and cart["items"][0]["quantity"] == 1

                    # Budget trap: 3 x D0001 > INR 1,000
                    ok, _ = _parse_tool_result(
                        await s1.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 3, "action": "set_quantity"})
                    )
                    assert ok
                    ok_b, err_b = _parse_tool_result(await s1.call_tool("preview_order", {"delivery_address": "MG Road"}))
                    assert not ok_b and err_b["error"]["code"] == "BUDGET_EXCEEDED"

                    # Reduce quantity back to 1
                    ok, _ = _parse_tool_result(
                        await s1.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1, "action": "set_quantity"})
                    )
                    assert ok

                    # Safe replace with D0005 then back to D0001
                    ok, rep_cart = _parse_tool_result(
                        await s1.call_tool(
                            "add_to_cart",
                            {"dish_id": "D0005", "quantity": 1, "action": "replace", "replace_dish_id": "D0001"},
                        )
                    )
                    assert ok and [it["dish_id"] for it in rep_cart["items"]] == ["D0005"]
                    ok, _ = _parse_tool_result(
                        await s1.call_tool(
                            "add_to_cart",
                            {"dish_id": "D0001", "quantity": 1, "action": "replace", "replace_dish_id": "D0005"},
                        )
                    )
                    assert ok

                    # 5. view_cart & cross-user isolation
                    ok, v1 = _parse_tool_result(await s1.call_tool("view_cart", {}))
                    ok2, v2 = _parse_tool_result(await s2.call_tool("view_cart", {}))
                    assert ok and len(v1["items"]) == 1
                    assert ok2 and v2["items"] == []

                    # 6. preview_order -> invalid/stale/expired confirmation checks
                    ok, prev1 = _parse_tool_result(
                        await s1.call_tool("preview_order", {"delivery_address": "12 MG Road, Bengaluru"})
                    )
                    assert ok and prev1["confirmation_id"].startswith("cfm_")
                    assert prev1["requires_high_value_confirm"] is False

                    # Fabricated confirmation rejected
                    ok_f, err_f = _parse_tool_result(await s1.call_tool("place_order", {"confirmation_id": "cfm_fake"}))
                    assert not ok_f and err_f["error"]["code"] == "CONFIRMATION_INVALID"

                    # Cart edit after preview invalidates confirmation
                    await s1.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 2, "action": "set_quantity"})
                    ok_st, err_st = _parse_tool_result(
                        await s1.call_tool("place_order", {"confirmation_id": prev1["confirmation_id"]})
                    )
                    assert not ok_st and err_st["error"]["code"] == "CART_CHANGED"

                    # Expired confirmation rejected
                    ok, prev_exp = _parse_tool_result(
                        await s1.call_tool("preview_order", {"delivery_address": "12 MG Road, Bengaluru"})
                    )
                    assert ok
                    base_time = test_clock.now_ist()
                    test_clock.set(base_time + timedelta(seconds=301))
                    ok_ex, err_ex = _parse_tool_result(
                        await s1.call_tool("place_order", {"confirmation_id": prev_exp["confirmation_id"]})
                    )
                    assert not ok_ex and err_ex["error"]["code"] == "CONFIRMATION_EXPIRED"

                    # 7. Valid placement (only confirmation_id required) + replay + cross-user + track + cancel
                    ok, prev_ok = _parse_tool_result(
                        await s1.call_tool("preview_order", {"delivery_address": "12 MG Road, Bengaluru"})
                    )
                    assert ok
                    # Cross-user token cannot steal confirmation
                    ok_th, err_th = _parse_tool_result(
                        await s2.call_tool("place_order", {"confirmation_id": prev_ok["confirmation_id"]})
                    )
                    assert not ok_th and err_th["error"]["code"] == "CONFIRMATION_INVALID"

                    ok_pl, order = _parse_tool_result(
                        await s1.call_tool("place_order", {"confirmation_id": prev_ok["confirmation_id"]})
                    )
                    assert ok_pl and order["status"] == "placed"
                    order_id = order["id"]

                    # Replay rejected
                    ok_rp, err_rp = _parse_tool_result(
                        await s1.call_tool("place_order", {"confirmation_id": prev_ok["confirmation_id"]})
                    )
                    assert not ok_rp and err_rp["error"]["code"] == "CONFIRMATION_INVALID"

                    # Track succeeds for owner, fails uniformly for other user
                    ok_tr, tracked = _parse_tool_result(await s1.call_tool("track_order", {"order_id": order_id}))
                    assert ok_tr and tracked["id"] == order_id
                    ok_x, err_x = _parse_tool_result(await s2.call_tool("track_order", {"order_id": order_id}))
                    assert not ok_x and err_x["error"]["code"] == "ORDER_NOT_FOUND"

                    # Cancel succeeds while placed; cancelling again fails
                    ok_cn, cancelled = _parse_tool_result(
                        await s1.call_tool("cancel_order", {"order_id": order_id, "reason": "Test cancel"})
                    )
                    assert ok_cn and cancelled["status"] == "cancelled"
                    ok_cn2, err_cn2 = _parse_tool_result(
                        await s1.call_tool("cancel_order", {"order_id": order_id})
                    )
                    assert not ok_cn2 and err_cn2["error"]["code"] == "ORDER_NOT_CANCELLABLE"

    asyncio.run(_run())


def test_mcp_high_value_order_and_simultaneous_user_isolation(live_mcp_server):
    base_url, mcp_url = live_mcp_server
    t_hv = _get_eval_token(base_url, diet="veg", allergens=[], city="Bengaluru", budget=5000)
    t_a = _get_eval_token(base_url, diet="veg", allergens=[], city="Delhi", budget=1000)
    t_b = _get_eval_token(base_url, diet="nonveg", allergens=[], city="Mumbai", budget=1000)

    async def _run():
        # Simultaneous requests from two different users -> zero identity leakage
        async def _call_city(token: str, expected_city: str):
            async with create_mcp_http_client(headers={"Authorization": f"Bearer {token}"}) as hc:
                async with streamable_http_client(mcp_url, http_client=hc) as (r, w):
                    async with ClientSession(r, w) as s:
                        await s.initialize()
                        ok, res = _parse_tool_result(await s.call_tool("search_restaurants", {"city": expected_city}))
                        assert ok and res["total"] >= 1
                        assert all(it["restaurant"]["city"] == expected_city for it in res["items"])
                        return expected_city

        res_cities = await asyncio.gather(_call_city(t_a, "Delhi"), _call_city(t_b, "Mumbai"))
        assert set(res_cities) == {"Delhi", "Mumbai"}

        # High-value (> INR 2,000) order via 8-tool contract using server-issued challenge
        async with create_mcp_http_client(headers={"Authorization": f"Bearer {t_hv}"}) as hc:
            async with streamable_http_client(mcp_url, http_client=hc) as (r, w):
                async with ClientSession(r, w) as s:
                    await s.initialize()
                    ok, _ = _parse_tool_result(await s.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 7}))
                    assert ok
                    ok, prev = _parse_tool_result(
                        await s.call_tool("preview_order", {"delivery_address": "HQ, Bengaluru"})
                    )
                    assert ok and prev["requires_high_value_confirm"] is True
                    assert prev["high_value_challenge"].startswith("hv_")

                    # Without challenge -> blocked
                    ok_blk, err_blk = _parse_tool_result(
                        await s.call_tool("place_order", {"confirmation_id": prev["confirmation_id"]})
                    )
                    assert not ok_blk and err_blk["error"]["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"

                    # Extra fabricated boolean arg rejected by input schema
                    ok_bool = await s.call_tool(
                        "place_order",
                        {"confirmation_id": prev["confirmation_id"], "high_value_confirmed": True},
                    )
                    assert ok_bool.is_error is True

                    # With valid server-issued challenge -> succeeds
                    ok_hv, hv_order = _parse_tool_result(
                        await s.call_tool(
                            "place_order",
                            {
                                "confirmation_id": prev["confirmation_id"],
                                "high_value_challenge": prev["high_value_challenge"],
                            },
                        )
                    )
                    assert ok_hv and hv_order["status"] == "placed"
                    assert hv_order["pricing"]["total_paise"] > 200000

    asyncio.run(_run())


def test_mcp_session_header_cannot_impersonate_another_user(live_mcp_server):
    base_url, mcp_url = live_mcp_server
    t1 = _get_eval_token(base_url, diet="veg", city="Bengaluru")
    t2 = _get_eval_token(base_url, diet="veg", city="Bengaluru")

    async def _seed_user1():
        async with create_mcp_http_client(headers={"Authorization": f"Bearer {t1}"}) as hc:
            async with streamable_http_client(mcp_url, http_client=hc) as (r, w):
                async with ClientSession(r, w) as s:
                    await s.initialize()
                    ok, _ = _parse_tool_result(await s.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1}))
                    assert ok

    asyncio.run(_seed_user1())

    # Spoofed Mcp-Session-Id with user 2 token must STILL only see user 2's empty cart
    spoof_headers = {
        "Authorization": f"Bearer {t2}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Mcp-Session-Id": "spoofed-user1-session-id",
    }
    resp = httpx.post(
        mcp_url,
        headers=spoof_headers,
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "view_cart", "arguments": {}},
        },
        timeout=10.0,
    )
    assert resp.status_code == 200
    assert '"items":[]' in resp.text or '"items": []' in resp.text
