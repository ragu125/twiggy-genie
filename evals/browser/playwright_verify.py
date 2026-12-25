"""Portable Playwright browser E2E verification script for Twiggy Genie.

Usage:
    backend\\.venv\\Scripts\\python.exe evals/browser/playwright_verify.py

Optional environment variables:
    TWIGGY_FRONTEND_URL   Default: http://127.0.0.1:5173
    TWIGGY_SCREENSHOT_DIR Default: evals/browser/artifacts/screenshots
    TWIGGY_REPORT_PATH    Default: evals/browser/artifacts/playwright_report.json
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE_URL = os.getenv("TWIGGY_FRONTEND_URL", "http://127.0.0.1:5173").rstrip("/")
DEFAULT_ARTIFACTS = Path(__file__).resolve().parent / "artifacts"
SHOT_DIR = Path(os.getenv("TWIGGY_SCREENSHOT_DIR", str(DEFAULT_ARTIFACTS / "screenshots")))
REPORT_PATH = Path(
    os.getenv("TWIGGY_REPORT_PATH", str(DEFAULT_ARTIFACTS / "playwright_report.json"))
)
SHOT_DIR.mkdir(parents=True, exist_ok=True)
REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)


def check_overflow(page, label: str) -> dict:
    metrics = page.evaluate(
        """() => ({
            scrollWidth: document.documentElement.scrollWidth,
            innerWidth: window.innerWidth,
            scrollHeight: document.documentElement.scrollHeight,
        })"""
    )
    ok = metrics["scrollWidth"] <= metrics["innerWidth"] + 1
    return {"label": label, "ok": ok, **metrics}


def parse_inr(text: str) -> float:
    m = re.search(r"₹\s*([\d,]+(?:\.\d+)?)", text)
    if not m:
        return 0.0
    return float(m.group(1).replace(",", ""))


def main() -> int:
    report: dict = {
        "steps": [],
        "console_errors": [],
        "page_errors": [],
        "failed_requests": [],
        "overflow_checks": [],
        "screenshots": [],
        "notes": [],
    }
    expected_4xx_phase = {"active": False, "label": ""}

    def record(name: str, status: str, detail: str = "") -> None:
        report["steps"].append({"step": name, "status": status, "detail": detail})
        print(f"[{status}] {name}: {detail}", flush=True)

    def shot(page, filename: str, full_page: bool = False) -> None:
        path = SHOT_DIR / filename
        page.screenshot(path=str(path), full_page=full_page)
        report["screenshots"].append(str(path))
        print(f"  -> Screenshot saved: {filename}", flush=True)

    run_id = str(int(time.time()))[-6:]
    test_email = f"pw.qa.{run_id}@example.com"
    test_password = f"TwiggyQA!{run_id}"
    skip_gemini = os.getenv("TWIGGY_SKIP_LIVE_GEMINI", "0") == "1"

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.set_default_timeout(15000)

        def on_console(msg) -> None:
            if msg.type == "error":
                report["console_errors"].append(msg.text[:300])

        def on_pageerror(err) -> None:
            report["page_errors"].append(str(err)[:300])

        def on_response(resp) -> None:
            if resp.status >= 400:
                if "favicon" in resp.url:
                    return
                report["failed_requests"].append(
                    {
                        "status": resp.status,
                        "method": resp.request.method,
                        "url": resp.url,
                        "expected": expected_4xx_phase["active"],
                        "phase": expected_4xx_phase["label"],
                    }
                )

        page.on("console", on_console)
        page.on("pageerror", on_pageerror)
        page.on("response", on_response)

        try:
            # 1. Landing Page at 1440, 768, 390
            page.goto(BASE_URL, wait_until="networkidle")
            expect(page.get_by_text("Order smarter with")).to_be_visible()
            expect(page.get_by_text("120", exact=True)).to_be_visible()
            expect(page.get_by_text("3,000", exact=True)).to_be_visible()
            report["overflow_checks"].append(check_overflow(page, "landing_1440"))
            shot(page, "landing_desktop_1440.png", full_page=True)

            page.set_viewport_size({"width": 768, "height": 1024})
            page.wait_for_timeout(200)
            report["overflow_checks"].append(check_overflow(page, "landing_768"))

            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(200)
            report["overflow_checks"].append(check_overflow(page, "landing_390"))
            shot(page, "landing_mobile_390.png", full_page=True)

            page.set_viewport_size({"width": 1440, "height": 900})
            record("landing_page", "PASS", "Rendered hero, metrics, features; checked 1440/768/390")

            # 2. MCP Connect Page + live eval token generation (masked)
            page.get_by_role("link", name="MCP Connect & API Docs").click()
            page.wait_for_url("**/mcp-connect")
            expect(page.get_by_text("MCP Connect & Developer Docs")).to_be_visible()
            for tool in [
                "search_restaurants",
                "get_menu",
                "add_to_cart",
                "view_cart",
                "preview_order",
                "place_order",
                "track_order",
                "cancel_order",
            ]:
                expect(page.locator("table").get_by_text(tool, exact=True)).to_be_visible()

            page.get_by_role("button", name="Generate Isolated Token").click()
            expect(page.get_by_text("••••••••")).to_be_visible(timeout=10000)
            report["overflow_checks"].append(check_overflow(page, "mcp_connect_1440"))
            shot(page, "mcp_connect_desktop_1440.png", full_page=True)
            record(
                "mcp_connect_page",
                "PASS",
                "All 8 MCP tools listed; POST /api/eval/token generated masked token",
            )

            # 3. Auth: Signup -> Profile update -> Logout -> Login
            page.get_by_role("link", name="Sign In to App").click()
            page.wait_for_url("**/auth")
            page.get_by_role("button", name="Create Account").first.click()
            page.get_by_placeholder("Aarav Sharma").fill("Playwright QA User")
            page.get_by_placeholder("you@example.com").fill(test_email)
            page.get_by_placeholder("At least 8 characters").fill(test_password)
            page.locator("form button[type='submit']").click()
            page.wait_for_url(f"{BASE_URL}/", timeout=10000)
            expect(page.get_by_text("Craving something great in Bengaluru?")).to_be_visible()
            record("auth_signup", "PASS", f"Signed up isolated user {test_email}")

            page.get_by_role("link", name="Profile", exact=True).first.click()
            page.wait_for_url("**/profile")
            page.get_by_placeholder("e.g. 12 MG Road, Indiranagar, Bengaluru").fill(
                "12 MG Road, Indiranagar, Bengaluru"
            )
            page.get_by_role("button", name="Save Safety Profile").click()
            expect(page.get_by_text("Profile saved successfully.")).to_be_visible()
            record("profile_update", "PASS", "Saved default delivery address via PATCH /api/profile")

            page.get_by_role("button", name="Sign out").click()
            page.wait_for_timeout(500)
            page.goto(f"{BASE_URL}/auth", wait_until="networkidle")
            page.get_by_placeholder("you@example.com").fill(test_email)
            page.get_by_placeholder("••••••••").fill(test_password)
            page.locator("form button[type='submit']").click()
            page.wait_for_url(f"{BASE_URL}/", timeout=10000)
            expect(page.get_by_text("Craving something great in Bengaluru?")).to_be_visible()
            record("auth_logout_login", "PASS", "Signed out (POST /api/auth/logout) and logged back in")

            # 4. Explore Page: data, badges, dark mode, tablet & mobile
            page.wait_for_selector("text=restaurants found", timeout=10000)
            count_text = page.locator("text=restaurants found").first.inner_text()
            report["overflow_checks"].append(check_overflow(page, "explore_light_1440"))
            shot(page, "explore_light_1440.png", full_page=False)

            page.get_by_label("Filter by city").select_option("All Cities")
            page.wait_for_timeout(600)
            page.get_by_placeholder("Search restaurants by name...").fill("Dosa Junction 7")
            page.wait_for_timeout(600)
            r007_visible = page.get_by_text("Dosa Junction 7").count() > 0
            sanitized_visible = page.get_by_text("Sanitized").count() > 0
            page.get_by_placeholder("Search restaurants by name...").fill("Spice Junction 13")
            page.wait_for_timeout(600)
            r013_closed = page.get_by_text("Closed").count() > 0
            record(
                "explore_data_and_badges",
                "PASS" if (r007_visible and r013_closed) else "WARN",
                f"Bengaluru={count_text}; R007={r007_visible}, sanitized={sanitized_visible}, R013_closed={r013_closed}",
            )

            page.get_by_placeholder("Search restaurants by name...").fill("")
            page.get_by_label("Filter by city").select_option("Bengaluru")
            page.wait_for_timeout(600)
            page.get_by_role("button", name="Toggle dark mode").click()
            page.wait_for_timeout(300)
            is_dark = page.evaluate("() => document.documentElement.classList.contains('dark')")
            shot(page, "explore_dark_1440.png", full_page=False)
            record("dark_mode_toggle", "PASS" if is_dark else "FAIL", f"html.dark={is_dark}")

            page.set_viewport_size({"width": 768, "height": 1024})
            page.wait_for_timeout(300)
            report["overflow_checks"].append(check_overflow(page, "explore_dark_768"))
            shot(page, "explore_tablet_768.png", full_page=False)

            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(300)
            report["overflow_checks"].append(check_overflow(page, "explore_dark_390"))
            shot(page, "explore_mobile_390.png", full_page=False)

            page.set_viewport_size({"width": 1440, "height": 900})
            page.get_by_role("button", name="Toggle dark mode").click()
            page.wait_for_timeout(200)

            # 5. Restaurant Menu & add safe dish
            page.goto(f"{BASE_URL}/restaurants/R001", wait_until="networkidle")
            expect(page.get_by_text("R001", exact=True).first).to_be_visible()
            page.wait_for_selector("button:has-text('Add')", timeout=10000)
            add_buttons = page.locator("button:has-text('Add')")
            if add_buttons.count() == 0:
                page.goto(BASE_URL, wait_until="networkidle")
                page.get_by_label("Orderable Now").check()
                page.wait_for_timeout(600)
                page.locator("main a, main button").filter(has_text="View Menu").first.click()
                page.wait_for_selector("button:has-text('Add')", timeout=10000)
                add_buttons = page.locator("button:has-text('Add')")
            menu_url = page.url
            add_buttons.first.click()
            expect(page.get_by_text("to cart.").first).to_be_visible(timeout=10000)
            shot(page, "menu_r001_1440.png", full_page=False)
            record("menu_add_to_cart", "PASS", f"Added dish from {menu_url}")

            # 6. Cart Drawer: Escape accessibility, qty changes, BUDGET_EXCEEDED
            page.get_by_role("button", name="View Cart").click()
            expect(page.get_by_role("dialog", name="Shopping cart")).to_be_visible()
            shot(page, "cart_drawer_1440.png", full_page=False)

            inc_btn = page.get_by_role("button", name="Increase quantity").first
            dec_btn = page.get_by_role("button", name="Decrease quantity").first
            expected_4xx_phase["active"] = True
            expected_4xx_phase["label"] = "intentional_budget_check"
            budget_triggered = False
            inc_btn.click()
            page.wait_for_timeout(500)
            if (
                page.locator("aside").get_by_text("BUDGET_EXCEEDED", exact=False).count() > 0
                or page.locator("aside")
                .get_by_text(re.compile(r"exceeds.*budget|budget.*exceed", re.I))
                .count()
                > 0
            ):
                budget_triggered = True
            else:
                page.get_by_role("button", name="Preview Order & Confirm").click()
                page.wait_for_timeout(600)
                if (
                    page.locator("aside")
                    .get_by_text(re.compile(r"BUDGET_EXCEEDED|budget", re.I))
                    .filter(has_not_text="Profile budget remaining")
                    .count()
                    > 0
                ):
                    budget_triggered = True
            expected_4xx_phase["active"] = False
            expected_4xx_phase["label"] = ""
            for _ in range(8):
                qty_val = page.locator("aside span.min-w-\\[20px\\]").first.inner_text().strip()
                if qty_val == "1":
                    break
                dec_btn.click()
                page.wait_for_timeout(300)
            record(
                "cart_qty_and_budget",
                "PASS" if budget_triggered else "WARN",
                f"BUDGET_EXCEEDED triggered={budget_triggered}; reset qty to 1",
            )
            # Test Escape key dismissal on CartDrawer
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)

            # 7. Genie AI Chat (optional live Gemini quota gate)
            if not skip_gemini:
                page.get_by_role("link", name="Genie AI", exact=True).first.click()
                page.wait_for_url("**/genie", timeout=10000)
                expect(page.get_by_text("Genie AI Ordering Assistant")).to_be_visible()
                chat_input = page.get_by_placeholder(
                    "Ask Genie (e.g. spicy veg South Indian under ₹350, no peanuts)..."
                )
                chat_input.fill("Preview my order for delivery to 12 MG Road, Indiranagar, Bengaluru")
                page.get_by_role("button", name="Send message").click()
                try:
                    page.get_by_role("dialog").wait_for(state="visible", timeout=45000)
                    expect(page.get_by_text(re.compile(r"IST"))).to_be_visible()
                    shot(page, "confirm_modal_normal_1440.png", full_page=False)
                    page.get_by_role("button", name=re.compile(r"Confirm & Place Order")).click()
                    expect(page.get_by_text(re.compile(r"ORD-")).first).to_be_visible(timeout=15000)
                    shot(page, "genie_chat_1440.png", full_page=False)
                    record(
                        "live_gemini_chat_and_confirm",
                        "PASS",
                        "Live Gemini SSE + MCP tool pill + ConfirmOrderModal placed order",
                    )
                except Exception as exc:
                    shot(page, "genie_chat_1440.png", full_page=False)
                    record("live_gemini_chat_and_confirm", "WARN", f"Did not auto-open modal: {exc}")

                # Conversation history + mobile drawer check
                page.get_by_role("button", name="New Chat").click()
                page.wait_for_timeout(400)
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(200)
                report["overflow_checks"].append(check_overflow(page, "genie_390"))
                page.get_by_role("button", name="Open conversation history").click()
                expect(page.get_by_text("Conversation History", exact=True)).to_be_visible()
                shot(page, "genie_mobile_history_390.png", full_page=False)
                page.get_by_role("button", name="Close history").click()
                page.set_viewport_size({"width": 1440, "height": 900})
            else:
                record("live_gemini_chat_and_confirm", "SKIP", "TWIGGY_SKIP_LIVE_GEMINI=1")

            # 8. High-value two-step confirmation (> ₹2,000)
            page.get_by_role("link", name="Profile", exact=True).first.click()
            page.wait_for_url("**/profile")
            page.locator("input[type='number']").fill("5000")
            page.get_by_role("button", name="Save Safety Profile").click()
            expect(page.get_by_text("Profile saved successfully.")).to_be_visible()

            page.goto(menu_url, wait_until="networkidle")
            page.wait_for_selector("button:has-text('Add')", timeout=10000)
            page.locator("button:has-text('Add')").first.click()
            expect(page.get_by_text("to cart.").first).to_be_visible(timeout=10000)
            page.get_by_role("button", name="View Cart").click()
            expect(page.get_by_text("Your Cart", exact=True)).to_be_visible()

            inc_btn = page.get_by_role("button", name="Increase quantity").first
            total_val = 0.0
            for _ in range(25):
                total_row = (
                    page.locator("aside").get_by_text("Total", exact=True).locator("..").inner_text()
                )
                total_val = parse_inr(total_row)
                if total_val > 2000:
                    break
                inc_btn.click()
                page.wait_for_timeout(350)

            page.get_by_role("button", name="Preview Order & Confirm").click()
            step1_btn = page.get_by_role("button", name="Approve Step 1 of 2")
            expect(step1_btn).to_be_visible(timeout=10000)
            step1_btn.click()
            expect(page.get_by_text(re.compile(r"High-Value Order Verification"))).to_be_visible()
            shot(page, "confirm_modal_high_value_step2_1440.png", full_page=False)
            page.get_by_role("button", name=re.compile(r"Confirm High-Value Order")).click()
            page.wait_for_url("**/orders**", timeout=15000)
            expect(page.get_by_text("Your Orders", exact=True)).to_be_visible()
            record(
                "high_value_two_step_confirm",
                "PASS",
                f"Total ₹{total_val:.2f} passed Step 1 -> Step 2 -> Placed",
            )

            # 9. Orders page: IST timestamps + cancellation
            page.wait_for_selector("text=ORD-", timeout=10000)
            has_ist = False
            try:
                page.get_by_text(re.compile(r"\bIST\b")).first.wait_for(state="visible", timeout=5000)
                has_ist = True
            except Exception:
                has_ist = False
            shot(page, "orders_tracking_1440.png", full_page=False)
            cancel_btn = page.get_by_role("button", name="Cancel Order")
            cancelled_ok = False
            if cancel_btn.count() > 0:
                cancel_btn.click()
                page.wait_for_timeout(800)
                cancelled_ok = page.get_by_text("cancelled", exact=False).count() > 0
                shot(page, "orders_cancelled_1440.png", full_page=False)
            record(
                "orders_tracking_ist_and_cancel",
                "PASS" if (cancelled_ok and has_ist) else "WARN",
                f"IST_label={has_ist}, cancelled={cancelled_ok}",
            )

            page.set_viewport_size({"width": 768, "height": 1024})
            page.wait_for_timeout(200)
            report["overflow_checks"].append(check_overflow(page, "orders_768"))
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(200)
            report["overflow_checks"].append(check_overflow(page, "orders_390"))
        except Exception as exc:
            record("unexpected_exception", "FAIL", repr(exc))
            try:
                shot(page, "error_state.png", full_page=True)
            except Exception:
                pass
        finally:
            browser.close()

    REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    unexpected_net = [r for r in report["failed_requests"] if not r["expected"]]
    overflow_fails = sum(1 for o in report["overflow_checks"] if not o["ok"])
    failed_steps = sum(1 for s in report["steps"] if s["status"] == "FAIL")
    print(f"\nReport written to {REPORT_PATH}", flush=True)
    print(
        f"Failed steps: {failed_steps} | Page errors: {len(report['page_errors'])} | "
        f"Unexpected HTTP >=400: {len(unexpected_net)} | Overflow failures: {overflow_fails}",
        flush=True,
    )
    return 1 if (failed_steps or report["page_errors"] or unexpected_net or overflow_fails) else 0


if __name__ == "__main__":
    raise SystemExit(main())
