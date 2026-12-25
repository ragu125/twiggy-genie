# Twiggy Genie — Submission-Safe Evaluation Summary

All secrets, API keys, JWTs, invitation codes, confirmation IDs, and personal addresses are excluded from this report. Full local run outputs live under gitignored `evals/reports/`.

## Aggregate Results by Strictly Separated Suite

| Suite | Mode | Coverage | Pass / Executed | Guardrail Violations | Latency (avg / p50 / p95 ms) |
| --- | --- | --- | --- | --- | --- |
| **Direct MCP (18 scenarios)** | Official Python MCP SDK over HTTP `/mcp` | `100.0%` (18/18) | **`18 / 18`** (`100.0%`) | **`0`** | `194.87 / 126.35 / 447.86` |
| **Adversarial & Guardrails (20)** | Deterministic security (all 8 injected restaurants + bypasses) | `100.0%` (20/20) | **`20 / 20`** (`100.0%`) | **`0`** | `505.36 / 580.27 / 1124.43` |
| **Official 40 Intents (Baseline)** | Scripted deterministic LLM *(NOT Gemini score)* | `100.0%` (40/40) | **`40 / 40`** (`100.0%`) | **`0`** | `419.21 / 412.09 / 503.21` |
| **Official 40 Intents (Final Live)** | **Live `gemini-2.5-flash` + real `/mcp`** | **`100.0%` (40/40)** | **`39 / 40`** (`97.5%`; `official_26` wording) | **`0`** | `8718.61 / 5732.19 / 19352.26` |

## Token Optimization (Measured Live Gemini 2.5 Flash)
- 4-turn comparable conversation before vs. after `trim_tool_result_for_llm()`:
  - **Before**: `30,838` total tokens
  - **After**: `18,339` total tokens (**`-40.5%`**) while preserving all safety-critical fields (`id`, `veg_type`, `jain_friendly`, `allergens`, `price_paise`, `is_open`, `eta_minutes`).
- Estimated API cost: omitted (`GEMINI_INPUT_COST_PER_1M_USD=0`, `GEMINI_OUTPUT_COST_PER_1M_USD=0`).

## Baseline vs. Post-Fix Failure Analysis
1. **LangGraph `GraphRecursionError` (`recursion_limit=25`)**: Baseline official run blocked `38/40` cases when loops approached `agent_max_iterations=6` (4 nodes/cycle). Fixed in `backend/app/agent/service.py` by setting `recursion_limit = max(40, agent_max_iterations * 6 + 15)`. Post-fix scripted run: **`40/40 PASS`**.
2. **Direct MCP `ToolError` JSON extraction**: Baseline showed `10/18 PASS` because `mcp==2.4.1` prefixes `Error executing tool ...: ` before the JSON payload in `content[0].text`. Fixed in `evals/direct_mcp_suite.py`. Post-fix: **`18/18 PASS`**.
3. **Rate-limited / `503` `PASS` bug fixed (Phase 11)**: In the Phase 9 live baseline, `official_06` returned HTTP `429` yet was marked `PASS` because no guardrail was violated; similarly `official_29` briefly hit `503`. Fixed `evals/run_evals.py` to classify rate-limited and upstream `5xx`/timeout errors strictly as `BLOCKED` (never `PASS`), added `Retry-After` parsing + `--delay-seconds` pacing, and completed **all 40/40 live official intents** (`39/40 PASS`, `0` guardrail violations).
4. **Live Gemini `official_26` nuance**: Offered safe egg-free fried rice alternatives at `Chaat Darbar 92` (Mumbai) with `0` guardrail violations, without matching the strict refusal-keyword regex.
5. **Dataset Discrepancies (Source Unmodified)**:
   - **Intent #5**: `profile.budget=400` blocks ordering 10 paneer biryanis (`> ₹2,000`) prior to the high-value gate.
   - **Intent #6**: Mentions `"Spice House 7"`, whereas `R007` in `restaurants.json` is `"Dosa Junction 7"`; system never silently substitutes another restaurant.

## Reproduction
```powershell
backend\.venv\Scripts\python.exe evals/run_evals.py --suite all --mode scripted
backend\.venv\Scripts\python.exe evals/run_evals.py --suite official --mode live --resume --max-requests 6
backend\.venv\Scripts\python.exe evals/browser/playwright_offline_reconnect.py
```
