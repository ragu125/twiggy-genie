# Twiggy Genie — Final Competition Submission Checklist

> **Status**: Local verification, security hardening, and deployment configs ready. **STOPPED at Phase 11 Approval Gate** — public GitHub publishing and cloud deployment await explicit user approval. No unverified or invented URLs are included below.

## 1. Deployment & Repository URLs (Populate ONLY after verified live deployment)

| Item | Status | URL / Value |
| --- | --- | --- |
| Public GitHub Repository (`twiggy-genie`) | Pending approval | _Not yet published (local repo ready)_ |
| Public Frontend URL (Vercel) | Pending deployment | _Not yet deployed_ |
| Public Backend URL (Render) | Pending deployment | _Not yet deployed_ |
| Public HTTPS MCP Endpoint | Pending deployment | _`<BACKEND_URL>/mcp` (exact path, Streamable HTTP)_ |
| Evaluation Token Endpoint | Pending deployment | _`<BACKEND_URL>/api/eval/token`_ |
| Demo Video / Walkthrough | Script ready | [DEMO_SCRIPT.md](DEMO_SCRIPT.md) |

## 2. Evaluator Authentication Contract
- Endpoint: `POST <BACKEND_URL>/api/eval/token`
- Body: `{"diet": "veg"|"jain"|"eggetarian"|"nonveg", "allergens": ["peanut"], "city": "Chennai", "budget": 500}`
- Response: `{"token": "<bearer-jwt>"}`
- No undocumented credentials (`X-Eval-Key`, login, or cookies) required when `ENABLE_EVAL_TOKEN_ENDPOINT=true`.
- Pass `Authorization: Bearer <token>` on every Streamable HTTP request to `<BACKEND_URL>/mcp`.
- Mandatory 8 tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

## 3. Evaluation Evidence Paths
- Submission-safe summary: [evals/submission/EVALUATION_SUMMARY.md](evals/submission/EVALUATION_SUMMARY.md)
- Submission-safe aggregate JSON: [evals/submission/aggregate_metrics.json](evals/submission/aggregate_metrics.json)
- Architecture & security design: [ARCHITECTURE.md](ARCHITECTURE.md)
- Dataset analysis: [DATASET_ANALYSIS.md](DATASET_ANALYSIS.md)
- Full setup & API docs: [README.md](README.md)

## 4. Verification Status Snapshot
- Backend `pytest` (non-Postgres): **`82 passed, 7 deselected, 17 warnings`** (`49.70s`, plus post-redaction `test_security_phase7.py`: **`6/6 PASS`**)
- **Neon PostgreSQL 16.16 Integration & Concurrency (`-m postgres`, `sslmode=verify-full`)**: **`7 passed, 0 failed, 0 skipped, 3 warnings`** (`236.32s`) — migrations `0001..0004` + downgrade/upgrade (`0004 → 0003 → head`), `19` tables / `29` FKs / `69` indexes / `16` unique constraints, idempotent seed (`120` restaurants / `3,000` dishes), `FOR UPDATE OF carts`, duplicate checkout prevention, rollback, group member revalidation, and cancellation race
- **Combined Backend Total**: **`89 / 89 PASS`** (`0` skipped when `TEST_DATABASE_URL` points to Neon PostgreSQL 16.16)
- Frontend Vitest / Build / `npm audit`: **`13 passed, 0 failed`** | `tsc --noEmit && vite build`: **PASS** (`1.77s`) | **`0 vulnerabilities`**
- Direct MCP (18 scenarios): **`18/18 PASS`**, `0` guardrail violations
- Adversarial & Guardrails (20 cases): **`20/20 PASS`**, `0` guardrail violations
- Official 40 Intents (Scripted deterministic baseline — NOT Gemini): **`40/40 PASS`**, `0` guardrail violations
- **Official 40 Intents (Live `gemini-2.5-flash` + real `/mcp`)**: **`39/40 PASS` (`97.5%`)**, **`1` evaluator wording false negative (`official_26`)**, **`0` BLOCKED, `0` SKIPPED, `0` guardrail violations**, `353,220` total tokens

## 5. Remaining Blockers Before Final Submission
1. **GitHub repo creation & push**: Confirm repo `twiggy-genie` exists under your authenticated account and verify GitHub Actions CI passes.
2. **Cloud deployment approval**: Configure Neon production (`DATABASE_URL` — currently clean, `0` tables), Render (`render.yaml`, backend + `/mcp` — fetches dataset via `scripts.fetch_dataset`), and Vercel (`vercel.json` + `VITE_API_BASE_URL`), then run live HTTPS smoke + official MCP Inspector CLI tests against `<BACKEND_URL>/mcp`.
3. **Frontend token storage note**: Tokens currently use `localStorage` for cross-tab persistence; consider migrating to `HttpOnly` SameSite cookies if moving beyond a single-origin competition demo.
