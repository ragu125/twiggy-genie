"""Real Playwright network interruption & Last-Event-ID reconnection verification.

Uses `context.set_offline(True)` / `context.set_offline(False)` against an accelerated
test-only backend (SIM_ACCEPTED=1, SIM_PREPARING=2, SIM_OUT_FOR_DELIVERY=5, SIM_DELIVERED=7).
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE_URL = os.getenv("TWIGGY_FRONTEND_URL", "http://127.0.0.1:5173").rstrip("/")
API_URL = os.getenv("TWIGGY_API_URL", "http://127.0.0.1:8000").rstrip("/")
OUT_PATH = Path(__file__).resolve().parent / "artifacts" / "offline_reconnect_report.json"
OUT_PATH.parent.mkdir(parents=True, exist_ok=True)


def http_json(method: str, url: str, payload: dict | None = None, token: str | None = None) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def main() -> int:
    run_id = str(int(time.time()))[-6:]
    _, signup = http_json(
        "POST",
        f"{API_URL}/api/auth/signup",
        {
            "email": f"offline.qa.{run_id}@example.com",
            "password": f"OfflineQA!{run_id}",
            "full_name": "Offline Reconnect QA",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": [],
            "budget": 1000,
        },
    )
    tok = signup["access_token"]
    rt = signup["refresh_token"]

    http_json("POST", f"{API_URL}/api/cart/items", {"dish_id": "D0001", "quantity": 1}, tok)
    _, prev = http_json("POST", f"{API_URL}/api/orders/preview", {"delivery_address": "MG Road, BLR"}, tok)
    _, order = http_json("POST", f"{API_URL}/api/orders/place", {"confirmation_id": prev["confirmation_id"]}, tok)
    oid = order["id"]

    observed_badges: list[str] = []
    last_event_ids_sent: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()

        def on_request(req) -> None:
            if f"/api/orders/{oid}/events" in req.url:
                lei = req.headers.get("last-event-id")
                if lei:
                    last_event_ids_sent.append(lei)

        page.on("request", on_request)

        page.goto(BASE_URL, wait_until="domcontentloaded")
        page.evaluate(
            """([a, r]) => {
                localStorage.setItem('tg_access_token', a);
                localStorage.setItem('tg_refresh_token', r);
            }""",
            [tok, rt],
        )
        page.goto(f"{BASE_URL}/orders?placed={oid}", wait_until="domcontentloaded")
        expect(page.get_by_text(order["order_number"]).first).to_be_visible(timeout=10000)

        # Wait until live stream is connected
        page.wait_for_timeout(800)
        b1 = page.get_by_test_id("sse-connection-badge").inner_text()
        observed_badges.append(f"initial:{b1}")

        # Cut real Chromium network connectivity while order advances through PREPARING/OUT_FOR_DELIVERY
        context.set_offline(True)
        page.wait_for_timeout(3200)
        b_off = page.get_by_test_id("sse-connection-badge").inner_text()
        observed_badges.append(f"offline:{b_off}")

        # Restore real Chromium network connectivity
        context.set_offline(False)

        delivered = False
        deadline = time.time() + 18
        while time.time() < deadline:
            badge_now = page.get_by_test_id("sse-connection-badge").inner_text()
            if f"post:{badge_now}" not in observed_badges:
                observed_badges.append(f"post:{badge_now}")
            txt = page.locator("main").inner_text().upper()
            if "FINALIZED" in badge_now.upper() and "DELIVERED" in txt:
                delivered = True
                break
            page.wait_for_timeout(400)

        # Confirm zero duplicate timeline cards (exactly 5 steps: Placed..Delivered)
        step_cards = page.locator("[aria-label^='Order status timeline'] > div > div").count()
        browser.close()

    report = {
        "order_id": oid,
        "observed_badges": observed_badges,
        "last_event_ids_sent": last_event_ids_sent,
        "delivered_after_reconnect": delivered,
        "timeline_step_count": step_cards,
        "saw_offline_state": any("Offline" in b or "Reconnecting" in b for b in observed_badges if b.startswith("offline:")),
        "reconnected_with_cursor": len(last_event_ids_sent) >= 1,
        "no_duplicate_steps": step_cards == 5,
    }
    OUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)
    ok = (
        report["saw_offline_state"]
        and report["delivered_after_reconnect"]
        and report["reconnected_with_cursor"]
        and report["no_duplicate_steps"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
