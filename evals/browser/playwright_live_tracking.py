"""Playwright live SSE order tracking verification for Phase 8.

Requires backend running with accelerated simulation intervals (test-only env vars):
    SIM_ACCEPTED_AFTER_SECONDS=1
    SIM_PREPARING_AFTER_SECONDS=2
    SIM_OUT_FOR_DELIVERY_AFTER_SECONDS=4
    SIM_DELIVERED_AFTER_SECONDS=6
    SSE_POLL_INTERVAL_SECONDS=0.4
    SSE_HEARTBEAT_SECONDS=2
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.request
import urllib.error
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE_URL = os.getenv("TWIGGY_FRONTEND_URL", "http://127.0.0.1:5173").rstrip("/")
API_URL = os.getenv("TWIGGY_API_URL", "http://127.0.0.1:8000").rstrip("/")
ARTIFACTS = Path(__file__).resolve().parent / "artifacts"
SHOT_DIR = ARTIFACTS / "screenshots_phase8"
REPORT_PATH = ARTIFACTS / "phase8_tracking_report.json"
SHOT_DIR.mkdir(parents=True, exist_ok=True)


def http_json(method: str, url: str, payload: dict | None = None, token: str | None = None) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8")
        try:
            return exc.code, json.loads(body)
        except Exception:
            return exc.code, {"raw": body}


def main() -> int:
    report: dict = {"steps": [], "page_errors": [], "console_errors": [], "screenshots": [], "observed_statuses": []}

    def record(name: str, status: str, detail: str = "") -> None:
        report["steps"].append({"step": name, "status": status, "detail": detail})
        print(f"[{status}] {name}: {detail}", flush=True)

    def shot(page, name: str) -> None:
        path = SHOT_DIR / name
        page.screenshot(path=str(path), full_page=False)
        report["screenshots"].append(str(path))
        print(f"  -> Screenshot: {name}", flush=True)

    run_id = str(int(time.time()))[-6:]
    email = f"track.qa.{run_id}@example.com"
    password = f"TrackQA!{run_id}"

    # Create user 1 via signup & user 2 via eval token for cross-user SSE isolation test
    st1, signup = http_json(
        "POST",
        f"{API_URL}/api/auth/signup",
        {
            "email": email,
            "password": password,
            "full_name": "Phase8 Tracker",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": ["peanut"],
            "budget": 2000,
        },
    )
    assert st1 == 201, f"Signup failed: {st1} {signup}"
    tok1 = signup["access_token"]
    rt1 = signup["refresh_token"]

    st2, eval2 = http_json(
        "POST",
        f"{API_URL}/api/eval/token",
        {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000},
    )
    assert st2 == 200
    tok2 = eval2["token"]

    # Place Order 1 via REST (will progress automatically to DELIVERED over ~6s)
    assert http_json("POST", f"{API_URL}/api/cart/items", {"dish_id": "D0001", "quantity": 1}, tok1)[0] == 200
    _, prev1 = http_json("POST", f"{API_URL}/api/orders/preview", {"delivery_address": "12 MG Road, Bengaluru"}, tok1)
    st_o1, o1 = http_json("POST", f"{API_URL}/api/orders/place", {"confirmation_id": prev1["confirmation_id"]}, tok1)
    assert st_o1 == 201
    oid1 = o1["id"]

    # Verify cross-user SSE isolation immediately
    iso_status, _ = http_json("GET", f"{API_URL}/api/orders/{oid1}/events", token=tok2)
    record("cross_user_sse_isolation", "PASS" if iso_status == 404 else "FAIL", f"User2 GET /events -> HTTP {iso_status}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.on("pageerror", lambda e: report["page_errors"].append(str(e)[:250]))
        page.on("console", lambda m: report["console_errors"].append(m.text[:250]) if m.type == "error" else None)

        try:
            # Seed localStorage tokens so we jump straight to /orders?placed=<oid1>
            page.goto(BASE_URL, wait_until="domcontentloaded")
            page.evaluate(
                """([a, r]) => {
                    localStorage.setItem('tg_access_token', a);
                    localStorage.setItem('tg_refresh_token', r);
                }""",
                [tok1, rt1],
            )
            page.goto(f"{BASE_URL}/orders?placed={oid1}", wait_until="domcontentloaded")
            expect(page.get_by_text(o1["order_number"]).first).to_be_visible(timeout=10000)

            # Capture live in-progress screenshot
            page.wait_for_timeout(1200)
            shot(page, "tracking_live_progress_1440.png")

            # Observe automatic SSE progression to DELIVERED WITHOUT refreshing!
            seen_states: list[str] = []
            deadline = time.time() + 18
            delivered = False
            while time.time() < deadline:
                txt = page.locator("main").inner_text().upper()
                for st_name in ["PLACED", "ACCEPTED", "PREPARING", "OUT FOR DELIVERY", "DELIVERED"]:
                    if st_name in txt and st_name not in seen_states:
                        seen_states.append(st_name)
                badge_text = page.get_by_test_id("sse-connection-badge").inner_text()
                if "FINALIZED" in badge_text.upper() and "DELIVERED" in txt:
                    delivered = True
                    break
                page.wait_for_timeout(400)

            report["observed_statuses"] = seen_states
            shot(page, "tracking_delivered_1440.png")
            has_ist = page.get_by_text(re.compile(r"\bIST\b")).count() > 0
            record(
                "auto_sse_to_delivered",
                "PASS" if (delivered and has_ist) else "FAIL",
                f"Observed={seen_states}; delivered={delivered}; IST={has_ist}",
            )

            # Test mobile tracking layout (390x844)
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(300)
            overflow = page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1")
            shot(page, "tracking_delivered_mobile_390.png")
            record("mobile_tracking_layout", "PASS" if overflow else "FAIL", f"no_overflow={overflow}")

            # Reset to desktop & test cancellation of a fresh order + offline/reconnect UI
            page.set_viewport_size({"width": 1440, "height": 900})
            assert http_json("POST", f"{API_URL}/api/cart/items", {"dish_id": "D0001", "quantity": 1}, tok1)[0] == 200
            _, prev2 = http_json("POST", f"{API_URL}/api/orders/preview", {"delivery_address": "12 MG Road, Bengaluru"}, tok1)
            st_o2, o2 = http_json("POST", f"{API_URL}/api/orders/place", {"confirmation_id": prev2["confirmation_id"]}, tok1)
            assert st_o2 == 201
            oid2 = o2["id"]

            page.goto(f"{BASE_URL}/orders?placed={oid2}", wait_until="domcontentloaded")
            expect(page.get_by_text(o2["order_number"]).first).to_be_visible(timeout=10000)

            # Simulate temporary offline event -> verify Offline badge -> back online -> Live/Finalized
            page.evaluate("() => window.dispatchEvent(new Event('offline'))")
            page.wait_for_timeout(300)
            off_badge = page.get_by_test_id("sse-connection-badge").inner_text()
            page.evaluate("() => window.dispatchEvent(new Event('online'))")
            page.wait_for_timeout(600)
            on_badge = page.get_by_test_id("sse-connection-badge").inner_text()
            record(
                "offline_and_reconnect",
                "PASS" if ("Offline" in off_badge and on_badge != "Offline") else "WARN",
                f"offline_badge='{off_badge}', after_online='{on_badge}'",
            )

            # Cancel order 2 while eligible and confirm it never advances afterward
            cancel_btn = page.get_by_role("button", name="Cancel Order")
            cancelled_ok = False
            if cancel_btn.count() > 0:
                cancel_btn.click()
                page.wait_for_timeout(500)
                cancelled_ok = page.get_by_text("Order Cancelled").count() > 0
                shot(page, "tracking_cancelled_1440.png")
            # Wait past full delivery interval (7s) and confirm backend status stayed cancelled
            page.wait_for_timeout(7200)
            _, o2_after = http_json("GET", f"{API_URL}/api/orders/{oid2}", token=tok1)
            stayed_cancelled = o2_after.get("status") == "cancelled"
            record(
                "cancel_and_stop_advancing",
                "PASS" if (cancelled_ok and stayed_cancelled) else "FAIL",
                f"ui_cancelled={cancelled_ok}, status_after_7s={o2_after.get('status')}",
            )
        except Exception as exc:
            record("unexpected_exception", "FAIL", repr(exc))
            try:
                shot(page, "error_phase8.png")
            except Exception:
                pass
        finally:
            browser.close()

    REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    fails = sum(1 for s in report["steps"] if s["status"] == "FAIL")
    print(f"\nPhase 8 report: {REPORT_PATH} | Fails: {fails} | Page errors: {len(report['page_errors'])}", flush=True)
    return 1 if (fails or report["page_errors"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
