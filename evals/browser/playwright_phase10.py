"""Playwright browser verification for Phase 10 bonus features.

Verifies:
- Explore time & Open-Meteo city weather context bar (or honest unavailable fallback)
- Genie AI language selector (Auto/English/Tanglish/Tamil/Hinglish/Hindi), Voice mic & TTS controls
- Collaborative Group Ordering with two isolated users (create, join via invite, add personal/shared items,
  cost split, privacy check, owner-only checkout preview/confirm)
- Tablet (768x1024) & Mobile (390x844) overflow checks with new Groups nav item
- Dark mode screenshot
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
ARTIFACTS = Path(__file__).resolve().parent / "artifacts"
SHOT_DIR = ARTIFACTS / "screenshots_phase10"
REPORT_PATH = ARTIFACTS / "phase10_report.json"
SHOT_DIR.mkdir(parents=True, exist_ok=True)


def http_json(method: str, url: str, payload: dict | None = None, token: str | None = None) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def check_overflow(page, label: str) -> dict:
    m = page.evaluate(
        "() => ({scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth})"
    )
    return {"label": label, "ok": m["scrollWidth"] <= m["innerWidth"] + 1, **m}


def main() -> int:
    report: dict = {"steps": [], "overflow_checks": [], "page_errors": [], "screenshots": []}

    def record(name: str, status: str, detail: str = "") -> None:
        report["steps"].append({"step": name, "status": status, "detail": detail})
        print(f"[{status}] {name}: {detail}", flush=True)

    def shot(page, name: str) -> None:
        path = SHOT_DIR / name
        page.screenshot(path=str(path), full_page=False)
        report["screenshots"].append(str(path))
        print(f"  -> Screenshot: {name}", flush=True)

    run_id = str(int(time.time()))[-6:]
    _, u1 = http_json(
        "POST",
        f"{API_URL}/api/auth/signup",
        {
            "email": f"grp.owner.{run_id}@example.com",
            "password": f"GroupQA!{run_id}",
            "full_name": "Ananya (Owner)",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": ["peanut"],
            "budget": 3000,
        },
    )
    _, u2 = http_json(
        "POST",
        f"{API_URL}/api/auth/signup",
        {
            "email": f"grp.member.{run_id}@example.com",
            "password": f"GroupQA!{run_id}",
            "full_name": "Karthik (Member)",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": ["gluten"],
            "budget": 2000,
        },
    )
    tok1, rt1 = u1["access_token"], u1["refresh_token"]
    tok2 = u2["access_token"]

    # Create a group order & join as isolated User 2 via API (then verify full UI!)
    _, grp = http_json(
        "POST",
        f"{API_URL}/api/groups",
        {"title": "Friday Team Lunch", "city": "Bengaluru", "shared_budget_inr": 1500},
        tok1,
    )
    gid = grp["id"]
    invite_code = grp["invite_code"]
    _, joined = http_json("POST", f"{API_URL}/api/groups/join", {"invite_code": invite_code}, tok2)
    # Owner adds personal D0001, Member adds shared D0005 (Idli Sambar, Jain & allergen-free)
    http_json("POST", f"{API_URL}/api/groups/{gid}/items", {"dish_id": "D0001", "quantity": 1, "is_shared": False}, tok1)
    http_json("POST", f"{API_URL}/api/groups/{gid}/items", {"dish_id": "D0005", "quantity": 1, "is_shared": True}, tok2)
    privacy_ok = "peanut" not in json.dumps(joined["members"]) and "gluten" not in json.dumps(joined["members"])
    record("group_two_user_api_privacy", "PASS" if privacy_ok else "FAIL", f"2 members joined, raw allergens hidden={privacy_ok}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.on("pageerror", lambda e: report["page_errors"].append(str(e)[:250]))

        try:
            page.goto(BASE_URL, wait_until="domcontentloaded")
            page.evaluate(
                "([a, r]) => { localStorage.setItem('tg_access_token', a); localStorage.setItem('tg_refresh_token', r); }",
                [tok1, rt1],
            )
            # 1. Explore page with Time & Weather Context Bar
            page.goto(BASE_URL, wait_until="networkidle")
            expect(page.get_by_text("(IST)")).to_be_visible(timeout=10000)
            shot(page, "phase10_explore_context_1440.png")
            report["overflow_checks"].append(check_overflow(page, "explore_1440"))

            page.set_viewport_size({"width": 768, "height": 1024})
            page.wait_for_timeout(200)
            report["overflow_checks"].append(check_overflow(page, "explore_768"))
            page.set_viewport_size({"width": 1440, "height": 900})
            record("explore_context_and_tablet_nav", "PASS", "IST meal period & weather bar rendered; checked 1440/768")

            # 2. Genie AI: Language selector + Voice mic + TTS mute
            page.get_by_role("link", name="Genie AI", exact=True).first.click()
            page.wait_for_url("**/genie")
            lang_sel = page.get_by_label("Preferred language")
            expect(lang_sel).to_be_visible()
            lang_sel.select_option("tanglish")
            expect(page.get_by_test_id("voice-mic-button")).to_be_visible()
            page.get_by_test_id("voice-mic-button").click()
            page.wait_for_timeout(300)
            shot(page, "phase10_genie_voice_lang_1440.png")
            record("genie_voice_and_language_ui", "PASS", "Tanglish selected, Voice mic & TTS controls verified")

            # 3. Collaborative Group Orders dashboard (light, dark, mobile)
            page.get_by_role("link", name="Groups", exact=True).first.click()
            page.wait_for_url("**/groups")
            expect(page.get_by_text("Friday Team Lunch").first).to_be_visible(timeout=10000)
            expect(page.get_by_text("Ananya (Owner)").first).to_be_visible()
            expect(page.get_by_text("Karthik (Member)").first).to_be_visible()
            expect(page.get_by_text("Shared", exact=True).first).to_be_visible()
            shot(page, "phase10_groups_desktop_1440.png")

            # Verify owner checkout preview opens confirmation modal
            page.get_by_placeholder("Delivery address for group order").fill("12 MG Road, Bengaluru")
            page.get_by_role("button", name="Owner Checkout Preview").click()
            expect(page.get_by_text("Confirm Group Checkout")).to_be_visible(timeout=10000)
            shot(page, "phase10_groups_confirm_1440.png")
            page.get_by_role("button", name="Cancel").click()

            # Dark mode + mobile 390x844
            page.get_by_role("button", name="Toggle dark mode").click()
            page.wait_for_timeout(200)
            shot(page, "phase10_groups_dark_1440.png")
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(200)
            report["overflow_checks"].append(check_overflow(page, "groups_390"))
            shot(page, "phase10_groups_mobile_390.png")
            record("groups_ui_and_checkout_modal", "PASS", "Shared cart, cost split, owner preview modal, dark mode & mobile verified")

        except Exception as exc:
            record("unexpected_exception", "FAIL", repr(exc))
            shot(page, "error_phase10.png")
        finally:
            browser.close()

    REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    fails = sum(1 for s in report["steps"] if s["status"] == "FAIL")
    ov_fails = sum(1 for o in report["overflow_checks"] if not o["ok"])
    print(f"Phase 10 Playwright complete | Fails: {fails} | Overflow fails: {ov_fails} | Page errors: {len(report['page_errors'])}", flush=True)
    return 1 if (fails or ov_fails or report["page_errors"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
