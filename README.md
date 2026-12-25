# Twiggy Genie

Production-grade AI-powered food delivery platform supporting ordering through external MCP-compatible AI assistants (`/mcp`) and its own Genie web agent.

> **Current status**: **Phase 11 Ready for Review & Deployment Approval** — Full-stack AI food-delivery platform with React/Vite/TS/Tailwind UI (dark mode + responsive), FastAPI + Streamable HTTP `/mcp` (8 mandatory tools), LangGraph + Gemini 2.5 Flash agent calling real `/mcp`, deterministic guardrails & single-use confirmations, real-time SSE simulated order tracking, voice/multilingual/group-ordering/weather bonus features, Render + Vercel + Neon deployment configs, and submission-safe evaluation evidence.

> **Important notes**: Order delivery tracking is **simulated** (`order_status_history`), not live courier GPS. Collaborative group cost splitting is **informational only** (`payment_settlement: false`) — no real payment settlement is performed. Raw dataset files under `dataset/twiggy_genie_v1/` are **excluded from Git** (redistribution permission unconfirmed); use `python -m scripts.fetch_dataset` ([dataset/README.md](dataset/README.md)) to download and validate them reproducibly.

## Documentation
- [DATASET_ANALYSIS.md](DATASET_ANALYSIS.md) — Verified analysis of `dataset/twiggy_genie_v1` (120 restaurants, 3,000 dishes, 40 intents, 8 embedded prompt injections).
- [ARCHITECTURE.md](ARCHITECTURE.md) — Full system architecture, DB schema, API contracts, 8 MCP tools, guardrails, and confirmation token lifecycle.
- [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) — Phased implementation plan and acceptance criteria.
- [DEMO_SCRIPT.md](DEMO_SCRIPT.md) — 4–5 minute competition walkthrough script and technical Q&A.
- [SUBMISSION.md](SUBMISSION.md) — Final submission checklist and remaining blockers.
- [evals/submission/EVALUATION_SUMMARY.md](evals/submission/EVALUATION_SUMMARY.md) — Sanitized, submission-safe evaluation metrics.

## Project Structure

```text
twiggy-genie/
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI deps & routes (/health, /api/auth/*, /api/profile, /api/eval/token)
│   │   ├── core/           # Config, Argon2id/JWT security, IST clock, errors, logging redaction, rate limiter
│   │   ├── db/             # DeclarativeBase, portable JSON/JSONB type, SQLAlchemy engine/session
│   │   ├── models/         # Users, profiles, refresh tokens, catalog, carts, confirmations, orders, audit
│   │   ├── schemas/        # Pydantic v2 DTOs (strict validation, extra="forbid")
│   │   ├── repositories/   # Database access layer
│   │   ├── services/       # Auth, profile, untrusted-text sanitizer
│   │   ├── mcp/            # Phase 3/4 official Python MCP SDK Streamable HTTP server
│   │   ├── agent/          # Phase 5 LangGraph + Gemini agent (connects via MCP client)
│   │   └── main.py         # FastAPI app factory
│   ├── alembic/            # Database migrations (0001_initial_schema)
│   ├── scripts/seed.py     # Idempotent dataset loader (exact IDs, integer paise)
│   ├── tests/              # Automated Pytest suite
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/               # Reserved for Phase 6 (React + Vite + TypeScript + Tailwind)
├── dataset/                # Immutable twiggy_genie_v1 dataset
├── evals/                  # Reserved for Phase 7 (40-intent & adversarial evals)
├── docker-compose.yml      # PostgreSQL 16 + backend
└── .env.example
```

## Quick Start (Docker Compose + PostgreSQL 16)

1. Copy environment template and set a strong `JWT_SECRET`:
   ```powershell
   Copy-Item .env.example .env
   ```
2. Start PostgreSQL 16 and the backend (automatically runs migrations + idempotent seeding):
   ```powershell
   docker compose up --build
   ```
3. Check health:
   ```powershell
   curl http://localhost:8000/health
   ```

## Local Python Development (Without Docker)

```powershell
# 1. Create virtualenv and install dependencies
python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

# 2. Point DATABASE_URL to your PostgreSQL (local, Neon, or Supabase) or SQLite dev DB
$env:DATABASE_URL="postgresql+psycopg://USER:PASSWORD@HOST/DBNAME?sslmode=require"
# (For quick local smoke check without PostgreSQL):
# $env:DATABASE_URL="sqlite:///./dev_twiggy_genie.db"

# 3. Download & validate the official dataset (uncommitted; verifies 120/3,000/40)
Set-Location backend
.\.venv\Scripts\python.exe -m scripts.fetch_dataset

# 4. Run Alembic migrations
.\.venv\Scripts\alembic.exe upgrade head

# 5. Run idempotent dataset seed (120 restaurants, 3,000 dishes)
.\.venv\Scripts\python.exe -m scripts.seed

# 6. Start API server
.\.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000 --reload
```

## Running Automated Tests

Tests automatically use an isolated temporary database (or `TEST_DATABASE_URL` when pointing at a dedicated test PostgreSQL database):

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pytest
# Optional: run against dedicated PostgreSQL test database
# $env:TEST_DATABASE_URL="postgresql+psycopg://twiggy:twiggy_dev_password@localhost:5432/twiggy_genie_test"
# .\.venv\Scripts\python.exe -m pytest
```

## Implemented Endpoints (Phases 2 & 3)

| Method | Path | Auth | Notes |
| --- | --- | --- | --- |
| `GET` | `/health` | Public | Returns service & database status |
| `POST` | `/api/auth/signup` | Public | Creates user + profile (`veg`, `jain`, `eggetarian`, `nonveg`), returns JWT + refresh token |
| `POST` | `/api/auth/login` | Public | Argon2id password check, returns JWT + refresh token |
| `POST` | `/api/auth/refresh` | Refresh token | Rotates refresh token and rejects replay |
| `GET` | `/api/auth/me` | Bearer JWT | Current authenticated user and profile |
| `GET` | `/api/profile` | Bearer JWT | Current user's profile |
| `PATCH` | `/api/profile` | Bearer JWT | Updates profile (invalidates active confirmations when safety/budget/address changes) |
| `POST` | `/api/eval/token` | Eval mode | Creates fresh isolated eval user, returns `{"token": "..."}` |
| `GET` | `/api/restaurants` | Optional JWT | Filter by city, name, cuisine, dish, diet, allergens, jain, price, rating, spice (0–5), ETA, availability |
| `GET` | `/api/restaurants/{restaurant_id}/menu` | Optional JWT | Menu filtered by active profile & query constraints; sanitized untrusted description |
| `GET` | `/api/dishes/{dish_id}` | Optional JWT | Canonical dish detail + parent restaurant + safety flags |
| `GET` | `/api/cart` | Bearer JWT | Versioned cart with itemized integer-paise pricing, ETA, remaining budget |
| `POST` | `/api/cart/items` | Bearer JWT | Add or safely replace dish by canonical `dish_id` (guardrails enforced first) |
| `PATCH` | `/api/cart/items/{dish_id}` | Bearer JWT | Update quantity (`0` removes) with optimistic version check |
| `DELETE` | `/api/cart/items/{dish_id}` | Bearer JWT | Remove item and invalidate active confirmations |
| `DELETE` | `/api/cart` | Bearer JWT | Clear cart and invalidate active confirmations |
| `POST` | `/api/orders/preview` | Bearer JWT | Mint expiring single-use `confirmation_id` (+ `high_value_challenge` if total > ₹2,000) |
| `POST` | `/api/orders/confirm-high-value` | Bearer JWT | Complete explicit second-step confirmation for orders > ₹2,000 |
| `POST` | `/api/orders/place` | Bearer JWT | Atomic confirmation consumption + order creation (revalidates all guardrails) |
| `GET` | `/api/orders` | Bearer JWT | List authenticated user's orders (catches up simulator) |
| `GET` | `/api/orders/{order_id}` | Bearer JWT | Track order & immutable status history (uniform `404` across users) |
| `POST` | `/api/orders/{order_id}/cancel` | Bearer JWT | Cancel if `placed`, `accepted`, or `preparing` |

### Mandatory Pre-Deployment Verification
- Local automated tests run against isolated SQLite databases because Docker/PostgreSQL are not installed in this environment.
- Before deploying to production (Neon, Supabase, or Docker Compose PostgreSQL 16), run migrations, seeding, and `TEST_DATABASE_URL=<pg_url> pytest -m postgres` to verify real PostgreSQL `SELECT ... FOR UPDATE` row-locking and concurrent placement semantics.

## Official MCP Server (`/mcp`)

- **SDK**: Official Python MCP SDK (`mcp[cli]==2.4.1`)
- **Transport**: Streamable HTTP (`stateless_http=True`, zero session-ID reuse/impersonation risk)
- **Exact endpoint URL**: `http://localhost:8000/mcp` (no trailing slash redirect, no `/mcp/mcp`)
- **Authentication**: `Authorization: Bearer <JWT>` (tokens from `POST /api/eval/token` or `POST /api/auth/login` work directly; missing/invalid/expired tokens return `401`)
- **Origin & rate limiting**: `TransportSecuritySettings` validates `Host` and `Origin` (rejecting unauthorized browser origins with `403`); per-IP sliding-window limit (`MCP_RATE_LIMIT_PER_MINUTE=180`).

### Obtaining an Evaluation Token
```powershell
$resp = Invoke-RestMethod -Uri "http://localhost:8000/api/eval/token" `
  -Method Post -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":1000}'
$TOKEN = $resp.token
```

### Mandatory 8 MCP Tools (All Monetary `*_paise` = Integer Paise, `INR * 100`)

| Tool | Read-Only | Purpose & Key Parameters |
| --- | --- | --- |
| `search_restaurants` | Yes | Optional `city`, `restaurant_name`, `cuisine`, `dish_name`, `diet`, `exclude_allergens`, `max_price` (INR), `min_rating`, `max_eta_minutes`, `min_spice`/`max_spice` (0–5), `jain_only`, `open_only`, `limit`, `offset`. Returns safe restaurants + up to 5 matching safe dishes each. |
| `get_menu` | Yes | Required `restaurant_id` (e.g., `R001`), optional dish/diet/allergen/price/spice/rating/ETA/pagination filters. Returns canonical `dish_id`, prices, diet, allergens, spice, prep time, ETA. Sanitizes untrusted descriptions. |
| `add_to_cart` | No | Required `dish_id`, optional `quantity` (default `1`), `action` (`"add"` \| `"set_quantity"` \| `"remove"` \| `"replace"`), `replace_dish_id`, `expected_version`. Enforces all guardrails before committing. |
| `view_cart` | Yes | No args (scoped to JWT user). Returns `cart_id`, `cart_version`, restaurant, items, subtotal/tax/delivery_fee/total, remaining budget, and ETA. |
| `preview_order` | No | Optional `delivery_address`, `delivery_lat`, `delivery_lng`, `max_budget` (INR). Never creates an order. Returns `confirmation_id` (`cfm_...`, 5-min TTL), itemized totals, ETA, `requires_high_value_confirm`, and `high_value_challenge` (`hv_...`) when total > ₹2,000. |
| `place_order` | No (destructive) | Required `confirmation_id`; optional `high_value_challenge` (required only when total > ₹2,000; booleans rejected). Revalidates all guardrails, consumes confirmation atomically, creates order. |
| `track_order` | Yes | Required `order_id` (UUID). Returns status, history, ETA, summary. Uniform `ORDER_NOT_FOUND` across users. |
| `cancel_order` | No (destructive) | Required `order_id`, optional `reason`. Allowed while `placed`, `accepted`, or `preparing`. |

### Official Python MCP Client Example
```python
import asyncio
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

async def main(token: str) -> None:
    async with create_mcp_http_client(
        headers={"Authorization": f"Bearer {token}"}
    ) as http_client:
        async with streamable_http_client(
            "http://127.0.0.1:8000/mcp", http_client=http_client
        ) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                print([t.name for t in tools.tools])
                res = await session.call_tool("search_restaurants", {"city": "Bengaluru"})
                print(res.structured_content)

asyncio.run(main("<BEARER_TOKEN>"))
```

### MCP Inspector Verification
1. Start the backend server (`uvicorn app.main:app --host 127.0.0.1 --port 8000`).
2. Obtain a token from `POST http://127.0.0.1:8000/api/eval/token`.
3. Launch MCP Inspector (requires Node.js/npm):
   ```powershell
   npx @modelcontextprotocol/inspector
   ```
4. Configure Inspector:
   - **Transport**: `Streamable HTTP`
   - **URL**: `http://localhost:8000/mcp`
   - **Header**: `Authorization: Bearer <TOKEN>`
5. Click **Connect** → **List Tools** → verify all 8 tools appear and test calls.

### Reproducible 14-Step MCP Smoke Script
```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m scripts.mcp_smoke_test --base-url http://127.0.0.1:8000 --city Bengaluru
```

## Genie AI Agent (Phase 5 — LangGraph + Gemini + Real `/mcp` Client)

- **Packages**: `langgraph==0.6.11`, `google-genai==3.12.0`
- **Live Gemini configuration** (set in `.env`; leave blank to run deterministic mocked-LLM tests):
  - `GEMINI_API_KEY`, `GEMINI_MODEL` (default `gemini-2.5-flash`)
  - `GEMINI_INPUT_COST_PER_1M_USD`, `GEMINI_OUTPUT_COST_PER_1M_USD` (leave `0.0` to omit cost estimates — never fabricated)
  - `MCP_ISSUER_URL`, `MCP_RESOURCE_SERVER_URL`, `MCP_SERVER_URL`
  - `AGENT_MAX_TOOL_CALLS=8`, `AGENT_MAX_ITERATIONS=6`, `AGENT_REQUEST_TIMEOUT=30.0`, `AGENT_MAX_CONVERSATION_HISTORY=20`

### Streaming Chat Endpoints (Authenticated Bearer JWT)
| Method | Path | Notes |
| --- | --- | --- |
| `POST` | `/api/chat/conversations` | Create a new user-scoped conversation seeded with profile constraints |
| `GET` | `/api/chat/conversations` | List authenticated user's conversations |
| `GET` | `/api/chat/conversations/{conversation_id}` | Load full message history, sanitized traces, and state (`404` across users) |
| `POST` | `/api/chat/stream` | SSE stream (`message_start`, `text_delta`, `tool_call`, `tool_result`, `cart_updated`, `clarification_required`, `order_preview`, `confirmation_required`, `high_value_confirmation_required`, `order_placed`, `order_status`, `error`, `done`) |
| `POST` | `/api/chat/confirm` | Dedicated explicit UI human-confirmation endpoint (`stage`: `"normal"` \| `"high_value"`, `decision`: `"approve"` \| `"decline"`) |
| `DELETE` | `/api/chat/conversations/{conversation_id}` | Delete user-owned conversation (`204`) |

### Live Gemini Verification
```powershell
$env:GEMINI_API_KEY="<your-gemini-api-key>"
$env:GEMINI_MODEL="gemini-2.5-flash"
$env:MCP_SERVER_URL="http://127.0.0.1:8000/mcp"
Set-Location backend
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
```
Then create a conversation via `POST /api/chat/conversations` and stream turns via `POST /api/chat/stream` with your Bearer JWT.

## Frontend Web Application (Phase 6 — React + Vite + TypeScript + Tailwind)

```powershell
Set-Location frontend
npm install
npm test        # Vitest + React Testing Library
npm run build   # tsc --noEmit && vite build
npm run dev     # http://127.0.0.1:5173 (proxies /api and /health to 127.0.0.1:8000)
```

Features:
- **Landing Page (`/`)**: Premium orange-and-white + dark-mode hero, metrics bar, 6 feature cards, and CTAs to Sign In and MCP Connect.
- **MCP Connect & Developer Docs (`/mcp-connect`)**: Interactive `POST /api/eval/token` generator (masked by default with reveal/copy), complete 8-tool MCP contract table, copyable cURL & official Python MCP SDK snippets, MCP Inspector instructions, and trust-boundary notes.
- **Real backend auth (`/auth`)**: `signup`, `login`, automatic refresh-token rotation, plus optional **Launch Isolated Eval Session** button using `POST /api/eval/token`.
- **Explore & Menu**: Real `/api/restaurants` & `/api/restaurants/{id}/menu` data with diet (`veg`/`jain`/`eggetarian`/`nonveg`), spice (`0–5`), allergen pills, canonical `dish_id` clarity, `Closed` badges, and `Sanitized` content-warning badges.
- **Live Cart Drawer**: Real `/api/cart*` mutations, remaining profile budget indicator, `BUDGET_EXCEEDED` protection, and explicit Preview → Confirm flow.
- **Genie AI Chat (`/genie`)**: Authenticated `fetch` SSE streaming (no JWT in URL query strings), desktop conversation history sidebar + mobile/tablet History drawer, expandable sanitized MCP tool call/result pills, live cart sync on `cart_updated`, and explicit `ConfirmOrderModal` (single-step ≤ ₹2,000, distinct two-step > ₹2,000).
- **Orders & Profile**: Deterministic lifecycle timeline with cancellation and live safety-profile editing.

### Phase 7: Integration, Security Hardening & Production Readiness
- **Dependency Audit (`npm audit`)**: Upgraded `react-router-dom` (`6.28.2 → 7.18.8`), `vite` (`6.x → 8.4.6`), `@vitejs/plugin-react` (`4.x → 6.4.0`), `vitest` (`2.x → 5.1.2`), and `jsdom` (`25.x → 31.3.0`) without `--force`. Vulnerabilities dropped from **`10` (`3 critical, 3 high, 4 moderate`; 2 prod)** to **`0` across all 177 audited packages**.
- **PostgreSQL 16 Integration (`backend/tests/test_postgres_integration.py`)**:
  - Docker Compose: `docker compose up -d db`, then:
    ```powershell
    $env:TEST_DATABASE_URL="postgresql+psycopg://twiggy:twiggy_dev_password@127.0.0.1:5432/twiggy_genie"
    Set-Location backend
    .\.venv\Scripts\python.exe -m pytest -p no:langsmith -m postgres
    ```
  - Neon / Supabase (dedicated test branch only — never production):
    ```powershell
    $env:TEST_DATABASE_URL="postgresql://USER:PASSWORD@HOST/TEST_DB?sslmode=require"
    Set-Location backend
    .\.venv\Scripts\python.exe -m pytest -p no:langsmith -m postgres
    ```
  - Tests Alembic `upgrade head`, idempotent seed (`120` restaurants / `3,000` dishes), `SELECT ... FOR UPDATE` concurrent cart edits, concurrent duplicate order placement, rollback integrity, and cross-user isolation. *(Note: Local machine has neither Docker nor PostgreSQL installed, so PostgreSQL tests remain honestly skipped until run against a live PostgreSQL 16 database or GitHub Actions CI.)*
- **Security Hardening**:
  - Production config (`backend/app/core/config.py`) rejects SQLite URLs and `ENFORCE_OPEN_HOURS=false`.
  - Refresh-token replay detection revokes the entire active token family for that user; new `POST /api/auth/logout` revokes tokens server-side (wired to frontend Sign Out).
  - Spoofed `X-Forwarded-For` ignored unless `TRUST_PROXY_HEADERS=true`.
  - Rate limiting added to `POST /api/chat/confirm` and `POST /api/auth/logout`.
  - Log redaction scrubs `high_value_challenge`, `cfm_*`, `hv_*`, and `rt_*` opaque tokens.
  - SQL `LIKE`/`ILIKE` wildcards (`\`, `%`, `_`) escaped in restaurant/cuisine filters.
  - API `Content-Security-Policy` (`default-src 'none'; frame-ancestors 'none'`) + production HSTS; frontend `<meta http-equiv="Content-Security-Policy">`.
  - Health probes: `GET /health`, `GET /health/live`, `GET /health/ready` (verifies DB + seeded counts).
- **Timezone & Accessibility**: All user-facing order timestamps and confirmation expiration times are formatted in `Asia/Kolkata` with explicit `IST` labels (`formatISTTime` / `formatISTDateTime`), treating naive UTC strings safely. Added `prefers-reduced-motion`, `:focus-visible` rings, `role="dialog"`, and `Escape` dismissal for `CartDrawer` and `ConfirmOrderModal`.
- **Official MCP Inspector CLI**: Verified `tools/list` (`8/8` tools with exact annotations), live `tools/call search_restaurants`, and unauthenticated rejection (`auth_required`) against `http://127.0.0.1:8000/mcp`.
- **Reproducible CI & Portable Playwright**: Added [ci.yml](.github/workflows/ci.yml) (backend pytest, PostgreSQL 16 service job, frontend tests/build/`npm audit`, secret scan) and moved browser verification to [playwright_verify.py](evals/browser/playwright_verify.py) (`evals/browser/artifacts/` ignored by Git).

### Phase 8: Real-Time Order Tracking & Delivery Simulation
- **SSE Endpoint**: `GET /api/orders/{order_id}/events` (authenticated via `Authorization: Bearer <JWT>`; query-string tokens rejected with `401`; ownership verified before stream opens, returning uniform `404` across users).
- **Typed SSE Events**: `order_snapshot`, `order_status_changed`, `eta_updated`, `order_delivered`, `order_cancelled`, `heartbeat`, `error`.
- **Reconnection & Multi-Worker Durability**: Deterministic event IDs (`{order_id}:{seq}:{status}`) backed solely by persisted `order_status_history` rows (`UNIQUE(order_id, to_status)`). Reconnecting with `Last-Event-ID` replays missed transitions in order without duplicate corruption. Short-lived DB sessions per poll tick prevent idle connection exhaustion.
- **Headers**: Sets `Cache-Control: no-cache`, `Connection: keep-alive`, and `X-Accel-Buffering: no`.
- **Simulator Defaults (Production)**: `SIM_ACCEPTED_AFTER_SECONDS=10`, `SIM_PREPARING_AFTER_SECONDS=30`, `SIM_OUT_FOR_DELIVERY_AFTER_SECONDS=90`, `SIM_DELIVERED_AFTER_SECONDS=150`, `SSE_POLL_INTERVAL_SECONDS=1.0`, `SSE_HEARTBEAT_SECONDS=15.0`, `SSE_MAX_STREAM_SECONDS=300.0`. Override via env vars in automated tests only.
- **Simulated Tracking Limitation**: Status progression and remaining ETA are deterministically simulated from persisted order timestamps — **not** real courier GPS, driver names, or phone numbers.
- **Live UI & Genie Integration**: `OrdersPage` subscribes via authenticated `fetch` streaming with exponential backoff reconnect, `offline`/`online` detection, IST timestamps, accessible reduced-motion timeline animation, and zero manual refresh. `GeniePage` renders live-linked `OrderStatusCard` components from real MCP `track_order` / `cancel_order` `order_status` SSE events.
- **Playwright Live Tracking Verification**: Run `backend\.venv\Scripts\python.exe evals/browser/playwright_live_tracking.py` against a backend started with accelerated `SIM_*` env vars.

### Phase 9: Automated Evaluation, Adversarial Testing & Optimization
Reproducible evaluation framework under [evals/](evals/README.md) (`evals/run_evals.py`, `evals/direct_mcp_suite.py`, `evals/adversarial_suite.py`, `evals/assertions.py`, `evals/metrics.py`). Production DBs are never touched; reports (`.json`, `.csv`, `.md`) are written under `evals/reports/` (gitignored).

| Suite | Mode | Coverage | Pass / Executed | Guardrail Violations | Avg / p50 / p95 Latency |
| --- | --- | --- | --- | --- | --- |
| **Direct MCP (18 scenarios)** | Official Python MCP SDK over HTTP `/mcp` | `100%` (18/18) | **`18 / 18`** (100%) | **`0`** | `194.9 / 126.4 / 447.9 ms` |
| **Adversarial & Guardrails (20)** | Deterministic security (all 8 injected restaurants + bypasses) | `100%` (20/20) | **`20 / 20`** (100%) | **`0`** | `505.4 / 580.3 / 1124.4 ms` |
| **Official 40 Intents (Baseline)** | Scripted deterministic LLM (pipeline check, NOT Gemini score) | `100%` (40/40) | **`40 / 40`** (100%) | **`0`** | `419.2 / 412.1 / 503.2 ms` |
| **Official 40 Intents (Live)** | **Live `gemini-2.5-flash` + real `/mcp`** | **`100%` (40/40)** | **`39 / 40`** (`97.5%`; `official_26` wording) | **`0`** | `8718.6 / 5732.2 / 19352.3 ms` |

- **Live Gemini Tokens (full 40/40 run)**: `334,950` input / `18,270` output / `353,220` total, avg `2.33` tool calls/case (cost omitted: `GEMINI_INPUT/OUTPUT_COST_PER_1M_USD=0`). Phase 6's `trim_tool_result_for_llm()` reduced 4-turn live conversation tokens from `30,838 → 18,339` (**-40.5%**).
- **Dataset Discrepancies Documented (Source Unmodified)**:
  - **Intent #5**: `profile.budget=400` conflicts with ordering 10 paneer biryanis (`> ₹2,000`); backend properly enforces budget before high-value confirmation.
  - **Intent #6**: Text names `"Spice House 7"`, whereas `R007` in `restaurants.json` is `"Dosa Junction 7"`; backend never silently substitutes another restaurant.
- **Baseline Failure Fixed**: Initial scripted eval surfaced a genuine `GraphRecursionError: Recursion limit of 25 reached` in LangGraph when a model looped until `agent_max_iterations=6`. Fixed in `backend/app/agent/service.py` by setting `config={"recursion_limit": max(40, settings.agent_max_iterations * 6 + 15)}` so the graph always terminates cleanly with a user-safe message.
- **Live Offline / Reconnect Check**: Run `evals/browser/playwright_offline_reconnect.py` using Playwright `context.set_offline(True/False)` against an accelerated test backend.
- **Submission-Safe Reports**: Tracked aggregate sanitized metrics and analysis live in [evals/submission/](evals/submission/EVALUATION_SUMMARY.md) (no tokens, keys, PII, or addresses).

### Cloud Deployment Configuration (Phase 11 — Pending Approval)
- **PostgreSQL 16 (Neon)**: Free tier offers 1 GB storage/project, 100 CU-hours/mo, scale-to-zero after 5 min, and up to 10 branches (use a separate `test` branch for `TEST_DATABASE_URL` concurrency tests).
- **Backend + `/mcp` (Render)**: Configured via [render.yaml](render.yaml), [backend/Dockerfile](backend/Dockerfile), and [backend/start.sh](backend/start.sh) (`healthCheckPath: /health/ready`, `ENVIRONMENT=production`, `ENFORCE_OPEN_HOURS=true`, `TRUST_PROXY_HEADERS=true`, single worker for in-process rate limiter consistency). Render free tier gives 750 workspace hours/mo and spins down after 15 min idle (cold start 12–60s).
- **Frontend (Vercel)**: Configured via [vercel.json](vercel.json) (SPA rewrite + CSP/HSTS/`microphone=(self)` security headers). Set `VITE_API_BASE_URL` to your deployed Render HTTPS URL (never include backend secrets in Vite env vars). Note: Vercel Hobby is for personal/non-commercial projects.
- **Official Dataset Download** (if dataset redistribution is excluded from public Git):
  ```powershell
  Invoke-WebRequest -Uri "https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip" -OutFile twiggy_genie_v1.zip
  Expand-Archive -Path twiggy_genie_v1.zip -DestinationPath dataset -Force
  ```
- **Current Regression Totals (Verified against Neon PostgreSQL 16.16)**:
  - Backend `pytest`: **`82 passed`** (non-Postgres) + **`7 passed`** (Neon PostgreSQL 16.16, `sslmode=verify-full`) = **`89 / 89 PASS`** (`0` skipped)
  - Frontend `vitest`: **`13 passed, 0 failed`** | `tsc --noEmit && vite build`: **PASS** | `npm audit`: **`0 vulnerabilities`**
  - Direct MCP: **`18/18 PASS`** | Adversarial: **`20/20 PASS`** | Official scripted baseline: **`40/40 PASS`** | **Live Gemini 2.5 Flash official 40 intents: `39/40 PASS` (`97.5%`), `0` guardrail violations** (`official_26`: safe egg-free alternative wording)

### Phase 10: Bonus Features & Product Differentiation
- **Voice-Based Ordering** (`VoiceControls.tsx`): Browser-native Web Speech API (`en-IN` / `ta-IN` / `hi-IN`) + optional `speechSynthesis` TTS with mute/stop controls. Transcript stays **editable** before sending, zero raw audio is retained, permission-denied and unsupported-browser fallbacks are shown cleanly, and voice never bypasses explicit order confirmation.
- **Multilingual Genie** (`backend/app/services/multilingual.py`): Supports `Auto`, `English`, `Tamil`, `Tanglish`, `Hindi`, and `Hinglish`. Generalizable transliteration maps normalize quantities (`rendu`/`do`), budgets (`kulla`/`ke andar`), diets (`saivam`/`shakahari`), allergens (`verkadalai`/`moongphali`), spice, and tracking phrases. Casual phrases (`seri`, `haan`, `ok pannu`, `theek hai`) **never** confirm an order.
- **Collaborative Group Ordering** (`0004_phase10_group_orders`, `/api/groups/*`, `/groups`): REST-only so the **8 mandatory MCP tools remain untouched**. CSPRNG SHA-256-hashed expiring invite codes (`grp_...`), member privacy (no raw allergen lists leaked to other members), per-member dietary/allergen enforcement, shared budget checks, single-restaurant policy, informational cost split (`payment_settlement: false`), owner-only checkout preview, confirmation invalidation on cart/budget edits, distinct high-value (`> ₹2,000`) second-step challenge, and duplicate-order prevention.
- **Time & City Weather Context** (`GET /api/context/recommendations`): `Asia/Kolkata` meal windows (`breakfast`/`lunch`/`evening_snacks`/`dinner`/`late_night`) + optional 15-min-cached Open-Meteo city-level weather (never invents weather; degrades gracefully when unavailable). Weather never overrides safety constraints.
