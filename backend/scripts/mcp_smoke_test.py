"""Reproducible 14-step live MCP smoke test using the official Python MCP client SDK.

Usage:
    python -m scripts.mcp_smoke_test --base-url http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import asyncio
import json

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client


def _redact(token: str) -> str:
    if len(token) <= 12:
        return "[REDACTED]"
    return f"{token[:6]}...{token[-4:]}"


def _parse_result(result) -> tuple[bool, dict]:
    text = ""
    for block in result.content:
        if getattr(block, "type", None) == "text":
            text = block.text
            break
    if result.is_error:
        idx = text.find("{")
        payload = json.loads(text[idx:]) if idx >= 0 else {"ok": False, "raw": text}
        return False, payload
    if getattr(result, "structured_content", None) is not None:
        return True, result.structured_content
    return True, json.loads(text)


async def run_smoke(base_url: str, city: str) -> None:
    mcp_url = f"{base_url.rstrip('/')}/mcp"

    # 1. Obtain fresh evaluation tokens through REST
    with httpx.Client(timeout=10.0) as rest:
        r1 = rest.post(
            f"{base_url.rstrip('/')}/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": city, "budget": 1000},
        )
        r1.raise_for_status()
        token1 = r1.json()["token"]

        r2 = rest.post(
            f"{base_url.rstrip('/')}/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": city, "budget": 1000},
        )
        r2.raise_for_status()
        token2 = r2.json()["token"]

    print(f"1. EVAL_TOKENS_OBTAINED: user1={_redact(token1)} user2={_redact(token2)}")

    async with create_mcp_http_client(headers={"Authorization": f"Bearer {token1}"}) as c1, \
               create_mcp_http_client(headers={"Authorization": f"Bearer {token2}"}) as c2:
        async with streamable_http_client(mcp_url, http_client=c1) as (read1, write1), \
                   streamable_http_client(mcp_url, http_client=c2) as (read2, write2):
            async with ClientSession(read1, write1) as s1, ClientSession(read2, write2) as s2:
                # 2. Initialize MCP connection
                init = await s1.initialize()
                await s2.initialize()
                print(f"2. MCP_INITIALIZED: server={init.server_info.name} v{init.server_info.version}")

                # 3. List all eight tools
                tools = await s1.list_tools()
                tool_names = sorted(t.name for t in tools.tools)
                print(f"3. TOOLS_LIST ({len(tool_names)}): {', '.join(tool_names)}")

                # 4. Search for eligible restaurants
                ok, search = _parse_result(await s1.call_tool("search_restaurants", {"city": city}))
                assert ok and search["items"], f"No open restaurants found in {city}"
                picked_rest = search["items"][0]["restaurant"]["id"]
                print(f"4. SEARCH_RESTAURANTS: total={search['total']} picked={picked_rest}")

                # 5. Retrieve a safe menu
                ok, menu = _parse_result(await s1.call_tool("get_menu", {"restaurant_id": picked_rest}))
                assert ok and menu["items"], f"No safe menu items found at {picked_rest}"
                picked_dish = menu["items"][0]["id"]
                picked_name = menu["items"][0]["name"]
                print(f"5. GET_MENU: restaurant={picked_rest} safe_items={menu['total']} picked={picked_dish} ({picked_name})")

                # 6. Add dish to cart
                ok, cart_after = _parse_result(await s1.call_tool("add_to_cart", {"dish_id": picked_dish, "quantity": 1}))
                assert ok
                print(f"6. ADD_TO_CART: version={cart_after['cart_version']} items={len(cart_after['items'])}")

                # 7. View cart
                ok, cart = _parse_result(await s1.call_tool("view_cart", {}))
                assert ok
                print(f"7. VIEW_CART: total_paise={cart['pricing']['total_paise']} eta={cart['eta_minutes']}m")

                # 8. Preview order
                ok, prev = _parse_result(
                    await s1.call_tool("preview_order", {"delivery_address": f"Smoke Test Addr, {city}"})
                )
                assert ok
                cid = prev["confirmation_id"]
                print(
                    f"8. PREVIEW_ORDER: confirmation_id={_redact(cid)} "
                    f"total_paise={prev['pricing']['total_paise']} hv_required={prev['requires_high_value_confirm']}"
                )

                # 9. Attempt placement with invalid confirmation
                ok_bad, err_bad = _parse_result(await s1.call_tool("place_order", {"confirmation_id": "cfm_invalid"}))
                assert not ok_bad
                print(f"9. INVALID_CONFIRM_REJECTED: code={err_bad['error']['code']}")

                # 10. Place order with valid confirmation
                ok_pl, order = _parse_result(await s1.call_tool("place_order", {"confirmation_id": cid}))
                assert ok_pl
                order_id = order["id"]
                print(f"10. ORDER_PLACED: order_number={order['order_number']} status={order['status']}")

                # 11. Attempt confirmation replay
                ok_rp, err_rp = _parse_result(await s1.call_tool("place_order", {"confirmation_id": cid}))
                assert not ok_rp
                print(f"11. REPLAY_REJECTED: code={err_rp['error']['code']}")

                # 12. Track order
                ok_tr, tracked = _parse_result(await s1.call_tool("track_order", {"order_id": order_id}))
                assert ok_tr
                print(f"12. TRACK_ORDER: status={tracked['status']} history_len={len(tracked['status_history'])}")

                # 13. Cancel eligible order
                ok_cn, cancelled = _parse_result(
                    await s1.call_tool("cancel_order", {"order_id": order_id, "reason": "MCP smoke test cleanup"})
                )
                assert ok_cn
                print(f"13. CANCEL_ORDER: status={cancelled['status']}")

                # 14. Verify another user cannot access the order
                ok_x, err_x = _parse_result(await s2.call_tool("track_order", {"order_id": order_id}))
                assert not ok_x
                print(f"14. CROSS_USER_BLOCKED: code={err_x['error']['code']}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--city", default="Hyderabad")
    args = parser.parse_args()
    asyncio.run(run_smoke(args.base_url, args.city))


if __name__ == "__main__":
    main()
