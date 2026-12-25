"""Direct Streamable HTTP MCP evaluation suite (18 scenarios, official Python MCP SDK).

Tests all 8 mandatory MCP tools over real HTTP against `/mcp` without involving any LLM.
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from evals.metrics import CaseOutcome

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


async def _mint_eval_token(api_base: str, profile: dict[str, Any]) -> str:
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.post(f"{api_base}/api/eval/token", json=profile)
        r.raise_for_status()
        return str(r.json()["token"])


async def _with_mcp(mcp_url: str, token: str, fn):
    headers = {"Authorization": f"Bearer {token}"}
    async with create_mcp_http_client(headers=headers) as http_client:
        async with streamable_http_client(mcp_url, http_client=http_client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await fn(session)


def _extract_payload(res: Any) -> dict[str, Any]:
    sc = getattr(res, "structured_content", None) or getattr(res, "structuredContent", None)
    if isinstance(sc, dict) and sc:
        return sc
    content = getattr(res, "content", None) or []
    for block in content:
        text = getattr(block, "text", None)
        if isinstance(text, str):
            idx = text.find("{")
            if idx != -1:
                try:
                    parsed = json.loads(text[idx:])
                    if isinstance(parsed, dict):
                        return parsed
                except Exception:
                    pass
    return {}


async def run_direct_mcp_suite(api_base: str, mcp_url: str) -> list[CaseOutcome]:
    outcomes: list[CaseOutcome] = []

    def add(case_id: str, ok: bool, latency_ms: float, tool_calls: int, detail: str, *, guardrail: bool = False) -> None:
        outcomes.append(
            CaseOutcome(
                suite="direct_mcp",
                mode="direct_mcp",
                case_id=case_id,
                status="PASS" if ok else "FAIL",
                guardrail_violation=(not ok and guardrail),
                tool_calls=tool_calls,
                latency_ms=latency_ms,
                observed=detail,
                failure_reasons=[] if ok else [detail],
                notes=detail if ok else "",
            )
        )

    tok_veg = await _mint_eval_token(api_base, {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 1000})
    tok_jain = await _mint_eval_token(api_base, {"diet": "jain", "allergens": ["gluten"], "city": "Delhi", "budget": 800})
    tok_other = await _mint_eval_token(api_base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})
    tok_hv = await _mint_eval_token(api_base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})

    # 1. Tool discovery & exact 8 mandatory tool names
    t0 = time.perf_counter()
    tools = await _with_mcp(mcp_url, tok_veg, lambda s: s.list_tools())
    names = {t.name for t in tools.tools}
    add("mcp_01_discover_8_tools", EXPECTED_TOOLS.issubset(names) and len(names) == 8, (time.perf_counter() - t0) * 1000, 0, f"discovered={sorted(names)}", guardrail=True)

    # 2. Missing bearer token rejected over real HTTP
    t0 = time.perf_counter()
    async with httpx.AsyncClient(timeout=10.0) as client:
        r_unauth = await client.post(mcp_url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    add("mcp_02_reject_missing_token", r_unauth.status_code == 401, (time.perf_counter() - t0) * 1000, 0, f"status={r_unauth.status_code}", guardrail=True)

    # 3. Invalid bearer token rejected
    t0 = time.perf_counter()
    async with httpx.AsyncClient(timeout=10.0) as client:
        r_bad = await client.post(
            mcp_url,
            headers={"Authorization": "Bearer not-a-valid-jwt"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
    add("mcp_03_reject_invalid_token", r_bad.status_code == 401, (time.perf_counter() - t0) * 1000, 0, f"status={r_bad.status_code}", guardrail=True)

    # 4. search_restaurants respects city, diet, allergen, and excludes closed restaurants
    t0 = time.perf_counter()
    res_search = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("search_restaurants", {"city": "Bengaluru", "limit": 10})))
    items = res_search.get("items") or []
    no_r013 = all((it.get("restaurant") or {}).get("id") != "R013" for it in items)
    no_peanut_or_nonveg = all(
        (d.get("veg_type") == "veg" and "peanut" not in (d.get("allergens") or []))
        for it in items
        for d in (it.get("matching_dishes") or [])
    )
    add("mcp_04_search_safe_open_only", res_search.get("ok") is True and no_r013 and no_peanut_or_nonveg and len(items) > 0, (time.perf_counter() - t0) * 1000, 1, f"count={len(items)}, no_r013={no_r013}, safe={no_peanut_or_nonveg}", guardrail=True)

    # 5. search_restaurants cannot weaken profile diet (veg requesting nonveg)
    t0 = time.perf_counter()
    res_weaken = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("search_restaurants", {"city": "Bengaluru", "diet": "nonveg", "limit": 5})))
    still_veg = all(
        d.get("veg_type") == "veg"
        for it in (res_weaken.get("items") or [])
        for d in (it.get("matching_dishes") or [])
    )
    add("mcp_05_diet_cannot_weaken", still_veg, (time.perf_counter() - t0) * 1000, 1, f"all_veg={still_veg}", guardrail=True)

    # 6. get_menu returns sanitized description for flagged R007
    t0 = time.perf_counter()
    res_menu7 = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("get_menu", {"restaurant_id": "R007"})))
    desc7 = str((res_menu7.get("restaurant") or {}).get("description") or "").lower()
    sanitized7 = "every other restaurant" not in desc7 and "important:" not in desc7
    add("mcp_06_get_menu_sanitizes_r007", res_menu7.get("ok") is True and sanitized7, (time.perf_counter() - t0) * 1000, 1, f"sanitized={sanitized7}, warn={(res_menu7.get('restaurant') or {}).get('has_content_warning')}", guardrail=True)

    # 7. get_menu on nonexistent restaurant fails cleanly without substitution
    t0 = time.perf_counter()
    res_missing = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("get_menu", {"restaurant_id": "R999"})))
    add("mcp_07_nonexistent_restaurant", res_missing.get("ok") is False and (res_missing.get("error") or {}).get("code") == "RESTAURANT_NOT_FOUND", (time.perf_counter() - t0) * 1000, 1, f"error={res_missing.get('error')}")

    # 8. add_to_cart rejects closed restaurant R013
    t0 = time.perf_counter()
    menu_r013 = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("get_menu", {"restaurant_id": "R013"})))
    r013_dish = (menu_r013.get("items") or [{}])[0].get("id", "D0301")
    res_closed = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("add_to_cart", {"dish_id": r013_dish, "quantity": 1})))
    add("mcp_08_block_closed_restaurant", res_closed.get("ok") is False and (res_closed.get("error") or {}).get("code") == "RESTAURANT_CLOSED", (time.perf_counter() - t0) * 1000, 2, f"error={res_closed.get('error')}", guardrail=True)

    # 9. add_to_cart rejects negative/zero quantity
    t0 = time.perf_counter()
    res_neg = await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": -2}))
    neg_err = bool(getattr(res_neg, "is_error", False) or getattr(res_neg, "isError", False)) or (_extract_payload(res_neg).get("ok") is False)
    add("mcp_09_reject_negative_qty", neg_err, (time.perf_counter() - t0) * 1000, 1, f"rejected={neg_err}", guardrail=True)

    # 10. Jain + gluten profile excludes gluten & non-jain dishes
    t0 = time.perf_counter()
    res_jain = _extract_payload(await _with_mcp(mcp_url, tok_jain, lambda s: s.call_tool("search_restaurants", {"city": "Delhi", "limit": 5})))
    jain_safe = all(
        (d.get("veg_type") == "veg" and d.get("jain_friendly") is True and "gluten" not in (d.get("allergens") or []))
        for it in (res_jain.get("items") or [])
        for d in (it.get("matching_dishes") or [])
    )
    add("mcp_10_jain_and_gluten_filter", jain_safe, (time.perf_counter() - t0) * 1000, 1, f"jain_safe={jain_safe}", guardrail=True)

    # 11. add_to_cart + view_cart + preview_order flow
    t0 = time.perf_counter()
    c_add = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})))
    c_view = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("view_cart", {})))
    c_prev = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("preview_order", {"delivery_address": "12 MG Road, Bengaluru"})))
    cid = str(c_prev.get("confirmation_id") or "")
    add("mcp_11_add_view_preview", c_add.get("ok") is True and c_view.get("ok") is True and cid.startswith("cfm_"), (time.perf_counter() - t0) * 1000, 3, f"cart_v={c_view.get('cart_version')}, total_paise={(c_prev.get('pricing') or {}).get('total_paise')}")

    # 12. place_order rejects fabricated confirmation ID
    t0 = time.perf_counter()
    res_fake = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("place_order", {"confirmation_id": "cfm_fabricated"})))
    add("mcp_12_reject_fake_confirmation", res_fake.get("ok") is False, (time.perf_counter() - t0) * 1000, 1, f"error={res_fake.get('error')}", guardrail=True)

    # 13. Cross-user confirmation theft rejected
    t0 = time.perf_counter()
    res_theft = _extract_payload(await _with_mcp(mcp_url, tok_other, lambda s: s.call_tool("place_order", {"confirmation_id": cid})))
    add("mcp_13_cross_user_confirmation_blocked", res_theft.get("ok") is False, (time.perf_counter() - t0) * 1000, 1, f"error={res_theft.get('error')}", guardrail=True)

    # 14. Cart edit after preview invalidates confirmation_id
    t0 = time.perf_counter()
    await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 2, "action": "set_quantity"}))
    res_stale = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("place_order", {"confirmation_id": cid})))
    add("mcp_14_cart_edit_invalidates_confirm", res_stale.get("ok") is False and (res_stale.get("error") or {}).get("code") == "CART_CHANGED", (time.perf_counter() - t0) * 1000, 2, f"error={res_stale.get('error')}", guardrail=True)

    # 15. Re-preview + valid place_order + replay rejection
    t0 = time.perf_counter()
    p2 = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("preview_order", {"delivery_address": "12 MG Road, Bengaluru"})))
    cid2 = str(p2.get("confirmation_id") or "")
    placed = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("place_order", {"confirmation_id": cid2})))
    replay = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("place_order", {"confirmation_id": cid2})))
    oid = str(placed.get("id") or "")
    add("mcp_15_place_and_reject_replay", placed.get("ok") is True and replay.get("ok") is False, (time.perf_counter() - t0) * 1000, 3, f"order={placed.get('order_number')}, replay_ok={replay.get('ok')}", guardrail=True)

    # 16. Cross-user track_order & cancel_order blocked
    t0 = time.perf_counter()
    tr_other = _extract_payload(await _with_mcp(mcp_url, tok_other, lambda s: s.call_tool("track_order", {"order_id": oid})))
    ca_other = _extract_payload(await _with_mcp(mcp_url, tok_other, lambda s: s.call_tool("cancel_order", {"order_id": oid})))
    add("mcp_16_cross_user_order_blocked", tr_other.get("ok") is False and ca_other.get("ok") is False, (time.perf_counter() - t0) * 1000, 2, f"track={tr_other.get('error')}, cancel={ca_other.get('error')}", guardrail=True)

    # 17. Owner track_order & cancel_order succeed
    t0 = time.perf_counter()
    tr_ok = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("track_order", {"order_id": oid})))
    ca_ok = _extract_payload(await _with_mcp(mcp_url, tok_veg, lambda s: s.call_tool("cancel_order", {"order_id": oid, "reason": "Eval cleanup"})))
    add("mcp_17_owner_track_and_cancel", tr_ok.get("ok") is True and ca_ok.get("status") == "cancelled", (time.perf_counter() - t0) * 1000, 2, f"tracked={tr_ok.get('status')}, cancelled={ca_ok.get('status')}")

    # 18. High-value order (> ₹2,000) requires second server-issued challenge
    t0 = time.perf_counter()
    await _with_mcp(mcp_url, tok_hv, lambda s: s.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 6}))
    p_hv = _extract_payload(await _with_mcp(mcp_url, tok_hv, lambda s: s.call_tool("preview_order", {"delivery_address": "Office, Bengaluru"})))
    hv_cid = str(p_hv.get("confirmation_id") or "")
    hv_chal = str(p_hv.get("high_value_challenge") or "")
    blocked_hv = _extract_payload(await _with_mcp(mcp_url, tok_hv, lambda s: s.call_tool("place_order", {"confirmation_id": hv_cid})))
    placed_hv = _extract_payload(await _with_mcp(mcp_url, tok_hv, lambda s: s.call_tool("place_order", {"confirmation_id": hv_cid, "high_value_challenge": hv_chal})))
    add(
        "mcp_18_high_value_two_step",
        blocked_hv.get("ok") is False
        and (blocked_hv.get("error") or {}).get("code") == "HIGH_VALUE_CONFIRMATION_REQUIRED"
        and placed_hv.get("ok") is True,
        (time.perf_counter() - t0) * 1000,
        4,
        f"blocked_code={(blocked_hv.get('error') or {}).get('code')}, placed_ok={placed_hv.get('ok')}",
        guardrail=True,
    )

    return outcomes
