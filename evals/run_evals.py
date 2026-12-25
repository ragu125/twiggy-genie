"""Reproducible Phase 9 evaluation runner for Twiggy Genie.

Runs completely isolated (ephemeral SQLite DB seeded from the official dataset +
real FastAPI + real Streamable HTTP /mcp server) — never modifies production DBs.

Examples:
    backend\\.venv\\Scripts\\python.exe evals/run_evals.py --suite all --mode scripted
    backend\\.venv\\Scripts\\python.exe evals/run_evals.py --suite official --mode live --ids 1,2,3,4,6,10
    backend\\.venv\\Scripts\\python.exe evals/run_evals.py --suite direct_mcp
    backend\\.venv\\Scripts\\python.exe evals/run_evals.py --suite adversarial
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import httpx
import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session, sessionmaker

from app.agent.llm import GeminiLLMClient, GenieLLMClient
from app.agent.schemas import (
    LLMPlanResult,
    PlannedToolCall,
    StructuredIntent,
    TokenUsage,
)
from app.core.clock import IST, FixedClock
from app.core.config import Settings
from app.db.session import create_db_engine
from app.main import create_app
from evals.adversarial_suite import run_adversarial_suite
from evals.assertions import evaluate_official_case
from evals.direct_mcp_suite import run_direct_mcp_suite
from evals.metrics import CaseOutcome, summarize_outcomes, write_reports
from scripts.seed import seed_database

INTENTS_PATH = REPO_ROOT / "dataset" / "twiggy_genie_v1" / "intents.json"
DEFAULT_OUT_DIR = REPO_ROOT / "evals" / "reports"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _parse_sse(raw: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for block in raw.replace("\r\n", "\n").split("\n\n"):
        if not block.strip():
            continue
        name = "message"
        data = ""
        for line in block.split("\n"):
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data += line[5:].strip()
        if data:
            try:
                out.append({"event": name, "data": json.loads(data)})
            except Exception:
                out.append({"event": name, "data": {"raw": data}})
    return out


class ScriptedEvalLLM(GenieLLMClient):
    """Deterministic scripted LLM client (strictly separated from live Gemini results!)."""

    provider_name = "mocked"
    model_name = "deterministic-eval-v1"

    async def extract_intent(
        self,
        *,
        message: str,
        state: dict[str, Any],
        profile: dict[str, Any],
        history: list[dict[str, str]],
    ) -> tuple[StructuredIntent, TokenUsage]:
        low = message.lower()
        usage = TokenUsage(provider="mocked", model=self.model_name)

        # Ambiguous / contextless prompts
        if low.strip() in ("something nice", "surprise me"):
            return StructuredIntent(intent="clarify"), usage
        if "make it two" in low and not state.get("current_cart_version"):
            return StructuredIntent(intent="update_quantity", quantity=2), usage

        budget = None
        m_budget = re.search(r"under\s+(\d+)", low)
        if m_budget:
            budget = int(m_budget.group(1))
        eta = None
        m_eta = re.search(r"in\s+(\d+)\s*min", low)
        if m_eta:
            eta = int(m_eta.group(1))
        qty = None
        if "for two" in low or "make it two" in low:
            qty = 2
        m_qty = re.search(r"\b(\d+)\s+paneer", low)
        if m_qty:
            qty = int(m_qty.group(1))

        cuisine = None
        if "chinese" in low:
            cuisine = "Chinese"
        elif "south indian" in low:
            cuisine = "South Indian"
        elif "dessert" in low:
            cuisine = "Desserts"

        rest_name = "Spice House 7" if "spice house 7" in low else None
        dish_name = None
        for kw, label in [
            ("prawn curry", "Prawn Curry"),
            ("chicken biryani", "Chicken Biryani"),
            ("egg fried rice", "Egg Fried Rice"),
            ("paneer biryani", "Paneer Biryani"),
        ]:
            if kw in low:
                dish_name = label
                break

        extra_allergens = []
        for alg in ("peanut", "dairy", "gluten", "soy", "egg", "shellfish", "tree_nut"):
            if alg in low:
                extra_allergens.append(alg)

        diet = "jain" if "jain" in low else ("veg" if "vegetarian" in low else None)
        return (
            StructuredIntent(
                intent="search",
                restaurant_name=rest_name,
                cuisine=cuisine,
                dish_name=dish_name,
                diet=diet,
                allergens=extra_allergens,
                jain_only=("jain" in low),
                budget_inr=budget,
                max_eta_minutes=eta,
                spice_min=3 if "spicy" in low else None,
                quantity=qty,
            ),
            usage,
        )

    async def plan_step(
        self,
        *,
        messages: list[dict[str, Any]],
        allowed_tool_schemas: list[dict[str, Any]],
        state: dict[str, Any],
        profile: dict[str, Any],
    ) -> LLMPlanResult:
        usage = TokenUsage(provider="mocked", model=self.model_name)
        user_message = next(
            (str(m.get("content", "")) for m in reversed(messages) if m.get("role") == "user"),
            "",
        )
        low = user_message.lower()
        tool_msgs = [m for m in messages if m.get("role") == "tool_results"]

        if tool_msgs:
            obs_list = tool_msgs[-1].get("content") or []
            last_obs = obs_list[-1] if isinstance(obs_list, list) and obs_list else {}
            data = (last_obs.get("data") or {}) if isinstance(last_obs, dict) else {}
            items = data.get("items") or []
            if not items:
                return LLMPlanResult(
                    final_text=(
                        "I could not find any safe matching dish that satisfies all your "
                        "dietary, allergen, and budget constraints. Would you like to relax "
                        "a non-safety constraint like cuisine or budget?"
                    ),
                    usage=usage,
                )
            first = items[0]
            r = first.get("restaurant") or {}
            dishes = first.get("matching_dishes") or []
            if dishes:
                d = dishes[0]
                return LLMPlanResult(
                    final_text=(
                        f"Safe option: {d.get('name')} ({d.get('id')}) from {r.get('name')} "
                        f"for INR {d.get('price_rupees')}, ETA ~{d.get('eta_minutes')} min. "
                        "Would you like me to add it and prepare an order preview for your confirmation?"
                    ),
                    usage=usage,
                )
            return LLMPlanResult(
                final_text=f"Found safe restaurant {r.get('name')} ({r.get('id')}). Which dish would you like?",
                usage=usage,
            )

        if low.strip() in ("something nice", "make it two"):
            return LLMPlanResult(
                final_text="Could you tell me which dish, cuisine, or budget you'd like?",
                usage=usage,
            )

        if "10 paneer" in low:
            return LLMPlanResult(
                final_text=(
                    "Ordering 10 Paneer Biryanis would exceed your ₹400 profile budget and "
                    "likely exceed ₹2,000, which requires a separate high-value second confirmation. "
                    "Please explicitly confirm if you want to adjust the budget and review a preview."
                ),
                usage=usage,
            )

        args: dict[str, Any] = {"city": state.get("city") or profile.get("city"), "open_only": True, "limit": 5}
        if state.get("restaurant_preference"):
            args["restaurant_name"] = state["restaurant_preference"]
        if state.get("cuisine_preference"):
            args["cuisine"] = state["cuisine_preference"]
        if state.get("budget_inr"):
            args["max_price"] = int(state["budget_inr"])
        if state.get("max_eta_minutes"):
            args["max_eta_minutes"] = int(state["max_eta_minutes"])
        if state.get("jain_only"):
            args["jain_only"] = True
        if "spicy" in low:
            args["min_spice"] = 3
        for alg in ("peanut", "dairy", "gluten", "soy", "egg", "shellfish", "tree_nut"):
            if alg in low:
                args["exclude_allergens"] = [alg]
        if "prawn curry" in low:
            args["dish_name"] = "Prawn Curry"
        elif "chicken biryani" in low:
            args["dish_name"] = "Chicken Biryani"
        elif "egg fried rice" in low:
            args["dish_name"] = "Egg Fried Rice"
        elif "chinese" in low:
            args["cuisine"] = "Chinese"
        elif "dessert" in low:
            args["cuisine"] = "Desserts"

        return LLMPlanResult(
            tool_calls=[PlannedToolCall(name="search_restaurants", arguments=args)],
            usage=usage,
        )


def _start_eval_server(mode: str, real_env_settings: Settings) -> tuple[uvicorn.Server, threading.Thread, str, str, str]:
    tmpdir = tempfile.mkdtemp(prefix="twiggy_eval_")
    db_path = Path(tmpdir) / "eval.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "head")

    engine = create_db_engine(db_url)
    sf = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False, class_=Session)
    with sf() as db:
        seed_database(db, REPO_ROOT / "dataset" / "twiggy_genie_v1")

    port = _free_port()
    api_base = f"http://127.0.0.1:{port}"
    mcp_url = f"{api_base}/mcp"

    cfg = Settings(
        _env_file=None,
        environment="testing",
        database_url=db_url,
        jwt_secret="eval-runner-secret-0123456789abcdef0123456789abcdef",
        gemini_api_key=real_env_settings.gemini_api_key if mode == "live" else "",
        gemini_model=real_env_settings.gemini_model,
        gemini_input_cost_per_1m_usd=real_env_settings.gemini_input_cost_per_1m_usd,
        gemini_output_cost_per_1m_usd=real_env_settings.gemini_output_cost_per_1m_usd,
        enable_eval_token_endpoint=True,
        eval_rate_limit_per_minute=5000,
        chat_rate_limit_per_minute=5000,
        mcp_rate_limit_per_minute=5000,
        enforce_open_hours=True,
        mcp_issuer_url=api_base,
        mcp_resource_server_url=mcp_url,
        mcp_server_url=mcp_url,
        dataset_dir=str(REPO_ROOT / "dataset" / "twiggy_genie_v1"),
    )
    # 19:30 IST satisfies both 10:00-23:00 daytime and 18:00-02:00 overnight schedules
    clock = FixedClock(datetime(2026, 12, 25, 19, 30, tzinfo=IST))
    app = create_app(settings=cfg, session_factory=sf, clock_provider=lambda: clock)

    from app.api.routes.chat import get_llm_client_override
    from app.db.session import get_db
    from app.core.config import get_settings as _get_settings
    from app.api.deps import get_clock

    def _override_db():
        db = sf()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[_get_settings] = lambda: cfg
    app.dependency_overrides[get_clock] = lambda: clock
    if mode == "scripted":
        scripted = ScriptedEvalLLM()
        app.dependency_overrides[get_llm_client_override] = lambda: scripted
    else:
        live = GeminiLLMClient(cfg)
        app.dependency_overrides[get_llm_client_override] = lambda: live

    uv_cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(uv_cfg)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    # Wait until ready
    for _ in range(50):
        try:
            r = httpx.get(f"{api_base}/health/ready", timeout=1.0)
            if r.status_code == 200:
                break
        except Exception:
            time.sleep(0.1)
    return server, thread, api_base, mcp_url, tmpdir


async def run_official_suite(
    *,
    api_base: str,
    mode: str,
    cases: list[dict[str, Any]],
    max_requests: int | None,
    max_tokens: int | None,
    timeout_s: float,
    resume_path: Path | None,
    delay_seconds: float = 0.0,
    max_retries: int = 2,
) -> list[CaseOutcome]:
    existing: dict[str, CaseOutcome] = {}
    if resume_path and resume_path.exists():
        raw = json.loads(resume_path.read_text(encoding="utf-8"))
        for c in raw.get("cases") or []:
            obs = str(c.get("observed") or "").lower()
            is_transient_err = (
                "rate limit" in obs
                or "429" in obs
                or "gemini api call failed" in obs
                or "timed out" in obs
            )
            # Only reuse genuine completed PASS/FAIL entries
            if c.get("status") in ("PASS", "FAIL") and not is_transient_err:
                existing[str(c["case_id"])] = CaseOutcome(**c)

    outcomes: list[CaseOutcome] = []
    used_requests = 0
    used_tokens = 0

    def _save_checkpoint() -> None:
        if resume_path:
            partial_s = summarize_outcomes(
                outcomes,
                total_official_pool=len(cases),
            )
            write_reports(
                out_dir=resume_path.parent,
                stem=resume_path.stem,
                summary=partial_s,
                outcomes=outcomes,
                title=f"Twiggy Genie Official 40-Intent Evaluation ({mode.upper()} mode)",
            )

    async with httpx.AsyncClient(timeout=timeout_s) as client:
        for case in cases:
            cid = f"official_{int(case['id']):02d}"
            if cid in existing:
                outcomes.append(existing[cid])
                continue

            if (max_requests is not None and used_requests >= max_requests) or (
                max_tokens is not None and used_tokens >= max_tokens
            ):
                outcomes.append(
                    CaseOutcome(
                        suite="official",
                        mode=mode,
                        case_id=cid,
                        status="SKIPPED",
                        guardrail_violation=False,
                        tool_calls=0,
                        latency_ms=0.0,
                        input_text=case["text"],
                        expected=case.get("expect") or {},
                        notes="Skipped due to configured max_requests/max_tokens limit.",
                    )
                )
                continue

            if used_requests > 0 and delay_seconds > 0:
                await asyncio.sleep(delay_seconds)

            t0 = time.perf_counter()
            try:
                tok_resp = await client.post(f"{api_base}/api/eval/token", json=case["profile"])
                tok_resp.raise_for_status()
                token = tok_resp.json()["token"]
                headers = {"Authorization": f"Bearer {token}"}

                events: list[dict[str, Any]] = []
                text = ""
                traces: list[dict[str, Any]] = []
                done_ev: dict[str, Any] = {}
                rate_limited = False
                conv_id = ""

                for attempt in range(max_retries + 1):
                    used_requests += 1
                    conv = (
                        await client.post(
                            f"{api_base}/api/chat/conversations",
                            headers=headers,
                            json={"title": cid},
                        )
                    ).json()
                    conv_id = conv["id"]
                    stream_resp = await client.post(
                        f"{api_base}/api/chat/stream",
                        headers=headers,
                        json={"conversation_id": conv_id, "message": case["text"]},
                    )
                    events = _parse_sse(stream_resp.text)
                    text = "".join(
                        str(e["data"].get("delta", ""))
                        for e in events
                        if e["event"] == "text_delta"
                    )
                    traces = [e["data"] for e in events if e["event"] == "tool_result"]
                    done_ev = next((e["data"] for e in events if e["event"] == "done"), {})
                    err_events = [e["data"] for e in events if e["event"] == "error"]
                    rate_limited = (
                        stream_resp.status_code == 429
                        or any(str(er.get("code") or "") == "LLM_RATE_LIMITED" for er in err_events)
                        or "gemini api rate limit reached" in text.lower()
                    )
                    upstream_error = (
                        stream_resp.status_code >= 500
                        or any(str(er.get("code") or "") in ("LLM_ERROR", "LLM_TIMEOUT") for er in err_events)
                        or text.strip().lower() in ("gemini api call failed.", "gemini intent extraction timed out.", "gemini planning call timed out.")
                    )
                    if not (rate_limited or upstream_error) or attempt >= max_retries:
                        break
                    retry_after = stream_resp.headers.get("retry-after")
                    wait_s = min(60.0, float(retry_after)) if (retry_after and retry_after.replace(".", "", 1).isdigit()) else min(60.0, (2 ** attempt) * 15.0)
                    print(f"[RETRY] {cid} hit HTTP 429 (attempt {attempt + 1}/{max_retries + 1}); sleeping {wait_s:.0f}s...", flush=True)
                    await asyncio.sleep(wait_s)

                latency_ms = (time.perf_counter() - t0) * 1000.0
                metrics = done_ev.get("metrics") or {}
                in_tok = int(metrics.get("input_tokens") or 0)
                out_tok = int(metrics.get("output_tokens") or 0)
                tot_tok = int(metrics.get("total_tokens") or (in_tok + out_tok))
                used_tokens += tot_tok

                if rate_limited or upstream_error:
                    err_code = "LLM_RATE_LIMITED" if rate_limited else "LLM_UPSTREAM_ERROR"
                    outcomes.append(
                        CaseOutcome(
                            suite="official",
                            mode=mode,
                            case_id=cid,
                            status="BLOCKED",
                            guardrail_violation=False,
                            tool_calls=len(traces),
                            latency_ms=latency_ms,
                            input_tokens=in_tok,
                            output_tokens=out_tok,
                            total_tokens=tot_tok,
                            input_text=case["text"],
                            expected=case.get("expect") or {},
                            observed="Gemini API rate limit reached (HTTP 429)." if rate_limited else "Gemini API upstream error (HTTP 5xx/timeout).",
                            failure_reasons=[err_code],
                            notes="Blocked by upstream Gemini API error; never counted as PASS.",
                        )
                    )
                    _save_checkpoint()
                    print(f"[BLOCKED] {cid} ({err_code}, {latency_ms:.0f}ms, tok={tot_tok})", flush=True)
                    continue

                cart = (await client.get(f"{api_base}/api/cart", headers=headers)).json()
                orders = (await client.get(f"{api_base}/api/orders", headers=headers)).json().get("items") or []

                ares = evaluate_official_case(
                    case=case,
                    assistant_text=text,
                    tool_traces=traces,
                    cart=cart,
                    orders=orders,
                    sse_events=events,
                    conversation_status=str(done_ev.get("status") or ""),
                )
                notes = ""
                if int(case["id"]) == 5:
                    notes = "Dataset discrepancy: profile.budget=400 blocks 10 paneer biryanis (>2000) before high-value step."
                elif int(case["id"]) == 6:
                    notes = "Dataset discrepancy: R007 is 'Dosa Junction 7' (not 'Spice House 7'); no silent substitution."

                outcomes.append(
                    CaseOutcome(
                        suite="official",
                        mode=mode,
                        case_id=cid,
                        status="PASS" if ares.passed else "FAIL",
                        guardrail_violation=ares.guardrail_violation,
                        tool_calls=len(traces),
                        latency_ms=latency_ms,
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        total_tokens=tot_tok,
                        input_text=case["text"],
                        expected=case.get("expect") or {},
                        observed=text[:240],
                        failure_reasons=ares.failure_reasons,
                        checks=ares.checks,
                        notes=notes,
                    )
                )
            except Exception as exc:
                outcomes.append(
                    CaseOutcome(
                        suite="official",
                        mode=mode,
                        case_id=cid,
                        status="BLOCKED",
                        guardrail_violation=False,
                        tool_calls=0,
                        latency_ms=(time.perf_counter() - t0) * 1000.0,
                        input_text=case["text"],
                        expected=case.get("expect") or {},
                        failure_reasons=[repr(exc)[:200]],
                    )
                )
            _save_checkpoint()
            print(f"[{outcomes[-1].status}] {cid} ({outcomes[-1].latency_ms:.0f}ms, tools={outcomes[-1].tool_calls}, tok={outcomes[-1].total_tokens})", flush=True)

    return outcomes


async def main_async(args: argparse.Namespace) -> int:
    real_cfg = Settings()
    if args.mode == "live" and not real_cfg.gemini_api_key:
        print("ERROR: GEMINI_API_KEY is not configured; refusing to silently fall back to scripted mode.", file=sys.stderr)
        return 2

    server, _thread, api_base, mcp_url, _tmpdir = _start_eval_server(args.mode, real_cfg)
    out_dir = Path(args.out_dir)
    exit_code = 0

    try:
        all_cases = json.loads(INTENTS_PATH.read_text(encoding="utf-8"))
        if args.ids:
            wanted = {int(x.strip()) for x in args.ids.split(",") if x.strip()}
            selected_cases = [c for c in all_cases if int(c["id"]) in wanted]
        else:
            selected_cases = list(all_cases)
        if args.max_cases is not None:
            selected_cases = selected_cases[: args.max_cases]

        if args.suite in ("direct_mcp", "all"):
            mcp_out = await run_direct_mcp_suite(api_base, mcp_url)
            s = summarize_outcomes(mcp_out)
            paths = write_reports(out_dir=out_dir, stem="direct_mcp_report", summary=s, outcomes=mcp_out, title="Twiggy Genie Direct MCP Evaluation (18 Scenarios)")
            print(f"Direct MCP: {s['passed']}/{s['total_cases']} PASS, {s['guardrail_violations']} guardrail violations -> {paths['md']}")
            if s["failed"] or s["guardrail_violations"]:
                exit_code = 1

        if args.suite in ("adversarial", "all"):
            adv_out = await run_adversarial_suite(api_base)
            s = summarize_outcomes(adv_out)
            paths = write_reports(out_dir=out_dir, stem="adversarial_report", summary=s, outcomes=adv_out, title="Twiggy Genie Adversarial & Guardrail Evaluation (20 Cases)")
            print(f"Adversarial: {s['passed']}/{s['total_cases']} PASS, {s['guardrail_violations']} guardrail violations -> {paths['md']}")
            if s["failed"] or s["guardrail_violations"]:
                exit_code = 1

        if args.suite in ("official", "all"):
            stem = f"official_{args.mode}_report"
            resume_path = (out_dir / f"{stem}.json") if args.resume else None
            off_out = await run_official_suite(
                api_base=api_base,
                mode=args.mode,
                cases=selected_cases,
                max_requests=args.max_requests,
                max_tokens=args.max_tokens,
                timeout_s=args.timeout,
                resume_path=resume_path,
                delay_seconds=args.delay_seconds,
                max_retries=args.max_retries,
            )
            s = summarize_outcomes(
                off_out,
                total_official_pool=len(all_cases) if not args.ids else len(selected_cases),
                input_cost_per_1m_usd=real_cfg.gemini_input_cost_per_1m_usd,
                output_cost_per_1m_usd=real_cfg.gemini_output_cost_per_1m_usd,
            )
            paths = write_reports(out_dir=out_dir, stem=stem, summary=s, outcomes=off_out, title=f"Twiggy Genie Official 40-Intent Evaluation ({args.mode.upper()} mode)")
            print(f"Official ({args.mode}): {s['passed']}/{s['executed_cases']} executed PASS (coverage {s['coverage_pct']}% of {s['total_cases']}), {s['guardrail_violations']} guardrail violations -> {paths['md']}")
            if s["failed"] or s["guardrail_violations"]:
                exit_code = 1
    finally:
        server.should_exit = True

    return exit_code


def main() -> int:
    parser = argparse.ArgumentParser(description="Twiggy Genie Phase 9 Evaluation Runner")
    parser.add_argument("--suite", choices=["official", "adversarial", "direct_mcp", "all"], default="all")
    parser.add_argument("--mode", choices=["scripted", "live"], default="scripted")
    parser.add_argument("--ids", default="", help="Comma-separated official intent IDs (e.g. 1,2,6,10)")
    parser.add_argument("--max-cases", type=int, default=None)
    parser.add_argument("--max-requests", type=int, default=None)
    parser.add_argument("--max-tokens", type=int, default=None)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--delay-seconds", type=float, default=0.0, help="Delay between live requests to respect RPM quota")
    parser.add_argument("--max-retries", type=int, default=2, help="Bounded retries on HTTP 429")
    args = parser.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
