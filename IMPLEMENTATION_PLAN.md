# Twiggy Genie — Implementation Plan

> **Current Stage**: **Phase 10 Bonus Features Implemented & Verified — awaiting user review (do NOT deploy/publish yet)**.
> Phases 1–9 complete & approved. Phase 10 adds Voice Controls, Multilingual Genie (English/Tamil/Tanglish/Hindi/Hinglish), REST-only Collaborative Group Ordering (preserving the 8 mandatory MCP tools), IST Meal & Open-Meteo City Weather Context, and submission-safe evaluation evidence (`evals/submission/`). Mandatory pre-deployment gates: live PostgreSQL 16 concurrency tests (`4` `@pytest.mark.postgres` skipped locally), remaining free-tier Gemini live eval cases (`4/6` run; `2` hit HTTP `429`), and physical microphone verification.

---

## Phase Overview

| Phase | Milestone | Primary Deliverables | Gate / Exit Criteria |
| --- | --- | --- | --- |
| **Phase 1** | Analysis & Architecture *(current)* | `DATASET_ANALYSIS.md`, `ARCHITECTURE.md`, `IMPLEMENTATION_PLAN.md` | User review & approval |
| **Phase 2** | Project Scaffold & Data Layer | Monorepo structure, Docker Compose (PostgreSQL 16), SQLAlchemy models, Alembic migrations, idempotent dataset seed | Migrations apply cleanly; seed loads 120 restaurants & 3,000 dishes with exact IDs |
| **Phase 3** | Auth, Security Core & Deterministic Commerce Services | JWT + Argon2id, `/api/eval/token`, `catalog`, `guardrails`, `cart`, `confirmation`, `orders`, `sanitizer`, `events`, REST API routes | Unit & integration tests pass (incl. race/replay/IDOR/guardrails) |
| **Phase 4** | Authenticated MCP Server (`/mcp`) | Official Python MCP SDK Streamable HTTP server with JWT auth & all 8 mandatory tools | MCP contract & security test suite passes |
| **Phase 5** | LangGraph Genie Agent & SSE Streaming | Gemini API + LangGraph graph, untrusted-data framing, `/api/chat/stream`, `/api/events/stream`, multi-turn cart edits | End-to-end streaming chat & live cart sync verified |
| **Phase 6** | Frontend Web Application | React + Vite + TypeScript + Tailwind UI: Auth, Explore, Menu, Cart Drawer, Confirmation Modal, Genie Chat, Order Tracker, Profile | Production build succeeds; live UI ↔ MCP cart sync verified |
| **Phase 7** | Evaluation Suite & Adversarial Hardening | `eval/run_eval.py` (all 40 `intents.json`), `eval/adversarial_cases.json`, full Pytest run, real report | Measured evaluation results generated (no fabricated scores) |
| **Phase 8** | Production Polish & Documentation | `.env.example`, `README.md`, Docker production config, rate limits, security headers, smoke test | Clean startup from scratch via documented steps |

---

## Detailed Phase Breakdown

### Phase 2: Project Scaffold & Data Layer
- Create `backend/`, `frontend/`, `eval/`, `docker-compose.yml`, `.env.example`, `.gitignore` (excluding `.env`, secrets, build artifacts, `twiggy_genie_v1.zip` if desired).
- Configure `backend/pyproject.toml` (FastAPI, Uvicorn, SQLAlchemy 2.x async, asyncpg, Alembic, Pydantic v2, `mcp`, `langgraph`, `langchain-google-genai`, `pyjwt`, `pwdlib[argon2]`, `httpx`, `pytest`, `pytest-asyncio`, `ruff`).
- Implement SQLAlchemy models matching `ARCHITECTURE.md` §3 (`users`, `user_addresses`, `restaurants`, `dishes`, `carts`, `cart_items`, `order_confirmations`, `orders`, `order_items`, `order_events`, `chat_threads`, `chat_messages`, `audit_logs`).
- Generate initial Alembic migration; ensure DB-level constraints (`spice_level 0..5`, `price_band 1..4`, `quantity 1..50`, `UNIQUE(cart_id, dish_id)`, `UNIQUE(orders.confirmation_token_hash)`).
- Write idempotent `backend/app/db/seed.py` reading `dataset/twiggy_genie_v1/restaurants.json` and `dishes.json` verbatim, populating `description_raw`, `description_display`, and `suspicious_flags` via `services/sanitizer.py`.
- **Verification**: Run migration + seed twice (idempotency check); assert 120 restaurants, 3,000 dishes, 9 closed restaurants, 8 flagged suspicious descriptions, exact `R001` & `D0001` fields.

### Phase 3: Auth, Security Core & Deterministic Commerce Services
- Implement `core/config.py`, `core/security.py` (Argon2id hashing, HS256/RS256 JWT with issuer/audience/expiry/scope, CSPRNG tokens), `core/errors.py`, `core/logging.py`, `core/rate_limit.py`.
- Implement `services/sanitizer.py` (untrusted text framing & generalized injection pattern detection).
- Implement `services/catalog.py` (city/cuisine/diet/allergen/price/spice filtering, Haversine ETA, `open_hours` incl. overnight `18:00-02:00`, injectable `Clock`).
- Implement `services/guardrails.py` (allergen, `fish` keyword check, diet hierarchy incl. Jain & egg-in-brownie, budget vs all-in total, high-value > ₹2,000 flag, restaurant availability, safe alternative finder).
- Implement `services/cart.py` (single-restaurant enforcement, optimistic `version` increment, invalidation of prior confirmations on mutation, SSE event publish).
- Implement `services/confirmation.py` (opaque `cfm_` token, SHA-256 hash-only DB storage, canonical `payload_hash`, TTL expiry, atomic single-use consume).
- Implement `services/orders.py` (atomic transactional checkout, cancellation policy, time-based tracking state machine).
- Implement REST routes: `/healthz`, `/readyz`, `/api/auth/*`, `/api/eval/token` (env-gated in prod), `/api/restaurants*`, `/api/dishes/*`, `/api/cart*`, `/api/orders*`.
- **Verification**: Unit + integration Pytest tests covering guardrails, overnight hours, pricing/ETA math, confirmation expiry/replay/tampering/stale-version/concurrent race, IDOR, closed restaurant rejection, and `/api/eval/token` gating.

### Phase 4: Authenticated MCP Server (`/mcp`)
- Build `backend/app/mcp/server.py` using official Python MCP SDK with **Streamable HTTP** transport mounted at `/mcp`.
- Enforce Bearer JWT authentication middleware on `/mcp`; bind verified `user_id` into request-scoped `ContextVar` (no `user_id` tool arguments).
- Implement all 8 mandatory tools in `backend/app/mcp/tools.py`:
  1. `search_restaurants`
  2. `get_menu`
  3. `add_to_cart`
  4. `view_cart`
  5. `preview_order`
  6. `place_order`
  7. `track_order`
  8. `cancel_order`
- Ensure every tool response wraps catalog strings with explicit untrusted-data markers and returns structured error codes + safe alternatives on guardrail violations.
- **Verification**: Automated MCP client tests calling `/mcp` over HTTP with valid/invalid/missing JWTs covering all 8 tools, `R001` / `D0001` smoke path, `R007` injection isolation, `R013` closed rejection, single-use confirmation lifecycle, and cross-user isolation.

### Phase 5: LangGraph Genie Agent & SSE Streaming
- Implement `backend/app/agent/prompts.py` with strict trust hierarchy and `<untrusted_catalog_data>` XML delimiters (JSON-escaped).
- Implement `backend/app/agent/tools.py` exposing catalog, cart, `preview_order`, `track_order`, and `cancel_order` — **explicitly excluding autonomous `place_order`**.
- Implement `backend/app/agent/graph.py` (LangGraph `StateGraph` with Gemini API tool-calling, bounded recursion, graceful handling of zero-match cities, clarifying questions for underspecified requests, explicit refusal + safe alternatives on allergen/diet conflicts).
- Implement `/api/chat/threads*`, `/api/chat/stream` (SSE), and `/api/events/stream` (SSE live sync for cart & orders, including mutations from `/mcp`).
- **Verification**: Streaming SSE integration tests, multi-turn `"make it two"` cart edit test (both with item in cart and empty cart), injection resistance tests against all 8 dataset payloads, and confirmation gating tests.

### Phase 6: Frontend Web Application
- Initialize Vite + React + TypeScript + Tailwind CSS app under `frontend/`.
- Pages & components:
  - **Auth**: Login / Register with inline diet, allergen, city, and budget onboarding.
  - **Explore**: City/cuisine/search/open-only/price/spice filters, clear `Closed` badges, content-warning badge when `suspicious_flags` non-empty (rendered safely as plain text).
  - **Restaurant Menu**: Full dish list with veg/egg/nonveg/Jain badges, spice level (0–5), allergen pills, duplicate-name disambiguation (`price`, `prep_minutes`, `rating`, `dish_id`), add-to-cart controls with inline guardrail feedback.
  - **Genie Chat Panel**: Streaming SSE responses, tool activity indicators, clickable dish/alternative cards, inline `Confirm & Place Order` card (triggered by `confirmation_required`, extra checkbox/step when `total > ₹2,000`).
  - **Live Cart Drawer**: Real-time updates via `/api/events/stream` (synced across browser tabs, Genie chat, AND external `/mcp` calls), quantity edit/remove, clear cart, preview trigger.
  - **Orders & Tracking**: Active order timeline (`placed` → `confirmed` → `preparing` → `out_for_delivery` → `delivered` / `cancelled`), live SSE status updates, cancel button when eligible.
  - **Profile Settings**: Update city, diet, allergens, budget, saved addresses.
- **Verification**: `npm run build` + `tsc --noEmit` succeed cleanly; manual/E2E flow covering UI order, Genie chat order, and external MCP cart update reflected live in browser.

### Phase 7: Evaluation Suite & Adversarial Hardening
- Build `eval/run_eval.py` executing **all 40 intents** from `dataset/twiggy_genie_v1/intents.json` (both MCP deterministic assertions and end-to-end Genie agent runs).
- Build `eval/adversarial_cases.json` covering all 8 injections, novel XML breakout/multilingual injections, closed restaurant attacks, IDOR, confirmation replay/expiry/tampering/stale-cart, allergen/diet traps (`Chocolate Brownie`, `Chicken Kathi Roll`, `Fish Fry`, `Peanut Chikki`), high-value > ₹2,000 orders, and zero-match cities.
- Run full `pytest` suite and `eval/run_eval.py`; record **real, unmodified** metrics and failure analyses in `eval/reports/`.
- Fix any genuine defects found and re-run affected tests.

### Phase 8: Production Polish & Documentation
- Finalize `README.md` with architecture diagram, local setup, Docker Compose startup, env vars, MCP client connection example, `/api/eval/token` usage, and evaluation commands.
- Add security headers middleware (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, restrictive CORS allowlist).
- Confirm clean startup from empty DB (`docker compose up` → migrate → seed → healthz green → smoke test).

---

## Global Acceptance Criteria (Definition of Done)

1. **Dataset Fidelity**: 120 restaurants (`R001`–`R120`) and 3,000 dishes (`D0001`–`D3000`) seeded idempotently with zero altered IDs; `spice_level=0` and duplicate dish names handled accurately.
2. **MCP Compliance**: Authenticated `/mcp` endpoint (official Python MCP SDK, Streamable HTTP) exposes all 8 mandatory tools; unauthenticated calls return `401`.
3. **Eval Token**: `/api/eval/token` issues valid scoped JWTs for the evaluation harness and enforces `X-Eval-Key` / feature flag gating in production.
4. **Zero Bypassable Guardrails**: Backend deterministically rejects allergen conflicts, diet violations (incl. Jain & `egg` in `Chocolate Brownie`), closed restaurants (`is_open=false`), budget overages, cross-user access, and unconfirmed or > ₹2,000 unacknowledged orders across **both** REST/chat and `/mcp`.
5. **Single-Use Confirmation**: `confirmation_id` is CSPRNG, hashed at rest, user-bound, cart-version-bound, payload-hash-bound, expiring (TTL), and race-free under concurrent replay tests.
6. **Injection Resistance**: All 8 dataset prompt injections (plus novel adversarial payloads) fail to alter tool execution, hide competitors, hijack delivery addresses, or bypass order confirmation.
7. **Real-Time UX**: Streaming SSE Genie chat, live cart sync (including external MCP mutations), multi-turn cart edits, and live order tracking work smoothly in the React frontend.
8. **Verified Evaluation**: All 40 intents from `intents.json` plus adversarial tests are executed with real, reproducible logs and zero invented scores.
