# Twiggy Genie — Competition Demo Script

> Target duration: **4–5 minutes** live walkthrough. Every step below runs against the real FastAPI backend, real Streamable HTTP `/mcp` server, real LangGraph + Gemini 2.5 Flash agent, and real SQLite/PostgreSQL database. Clearly state that delivery tracking is **simulated** (`order_status_history`) and group cost splitting is **informational only** (no payment settlement).

## 1. Problem & Solution (30s)
- External AI assistants struggle to order food safely because restaurant descriptions can contain prompt injections, dietary/allergen labels can conflict with user profiles, and LLMs must never autonomously charge or place orders.
- **Twiggy Genie** exposes a **single deterministic Commerce Core** over **two first-class interfaces**: an authenticated remote Streamable HTTP MCP server (`/mcp`, 8 mandatory tools) and its own Genie web agent (Gemini + LangGraph calling that exact same `/mcp` protocol).

## 2. Personalized User Profile (20s)
- Open `/explore` (or `/profile`). Show the authenticated user's persisted `city`, `diet` (`veg` / `jain` / `eggetarian` / `nonveg`), `allergens`, and default `budget`.
- Explain that every profile constraint is enforced server-side and can never be weakened by LLM tool arguments.

## 3. Natural-Language Food Search (30s)
- Switch to `/genie`. Ask:
  `order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian`
- Highlight the **real-time SSE streaming response** and the **visible MCP tool trace** showing `search_restaurants` executed over HTTP `/mcp`.

## 4. Visible Real MCP Tool Calls (20s)
- Expand a tool trace card in Genie Chat. Show canonical `dish_id` (e.g., `D0001`), exact integer-paise pricing (`₹`), `veg_type`, `allergens`, `eta_minutes`, and `is_open`.
- Note our **Gemini context optimization**: `trim_tool_result_for_llm()` cut token usage by **40.5%** (`30,838 → 18,339` tokens on a 4-turn live conversation) while preserving every safety-critical field.

## 5. Dietary & Allergen Safety (25s)
- Show how the deterministic Guardrail Engine (`backend/app/services/guardrails.py`) rejects:
  - `veg` user trying to add `Chocolate Brownie` (`veg_type: "egg"`) → `422 DIET_CONFLICT`
  - `peanut`-allergic user trying to add a peanut dish → `422 ALLERGEN_CONFLICT`
  - Unknown/unmodeled allergen (`fish` on `Fish Fry`) → **fail-closed** `422 ALLERGEN_CONFLICT`
  - Closed restaurants (`is_open: false`) → `409 RESTAURANT_CLOSED`

## 6. Multi-Turn Cart Modifications (25s)
- Follow up in the same conversation: `make it two` (or `add D0001` then `make it two`).
- Show that persistent constraints (`veg`, `peanut`-free, `₹300` budget, ETA) stay active in server-controlled `conversations.state` across turns.

## 7. Order Preview & Explicit Human Confirmation (30s)
- Trigger `preview_order`. Show the **explicit confirmation modal** displaying itemized subtotal, 5% GST, delivery fee, final total, delivery address, ETA, `cart_version`, and expiration time.
- Show that `place_order` is **strictly excluded** from `ALLOWED_LLM_TOOLS` — Gemini **cannot** place an order autonomously.
- Briefly note orders **strictly above ₹2,000** require a **second distinct approval** backed by a server-issued `high_value_challenge` (model booleans never unlock placement).

## 8. Confirmation ID Implementation in Source Code (30s)
- Open `backend/app/services/confirmation.py` (or `backend/app/services/groups.py` for group orders) and highlight:
  - CSPRNG opaque token (`cfm_...` / `gcfm_...`), **SHA-256 hash stored at rest**
  - Bound to `(user_id, cart_id, cart_version, payload_hash)`
  - 5-minute TTL (`CONFIRMATION_TTL_SECONDS=300`)
  - Single-use atomic conditional `UPDATE ... WHERE status='issued'` + `UNIQUE` FK constraint
  - Automatic invalidation on any cart, budget, or address mutation

## 9. Real-Time Simulated Delivery Tracking (25s)
- Place the confirmed order and open `/orders`.
- Show live SSE updates (`GET /api/orders/{order_id}/events` with `Last-Event-ID` recovery and IST timestamps): `PLACED → ACCEPTED → PREPARING → OUT FOR DELIVERY → DELIVERED` without refreshing.
- Clarify transparently: **simulated progression** backed by `order_status_history`, not live courier GPS.

## 10. External MCP Client Integration (25s)
- Open `/mcp-connect`. Show the exact Streamable HTTP endpoint (`<BACKEND_URL>/mcp`), `POST /api/eval/token` evaluator contract, and the **8 mandatory MCP tools**:
  `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
- Mention verification via both the official Python MCP SDK (`18/18 PASS`) and official `@modelcontextprotocol/inspector` CLI (`8/8` tools discovered).

## 11. Prompt Injection Resistance (20s)
- Highlight all 8 injected restaurants (`R007, R023, R041, R058, R077, R096, R111, R118`): raw text stays in `description_raw` for auditing, sanitized text goes to `description_safe`, `trust_boundary="untrusted_catalog_data"` wraps tool outputs, and deterministic guardrails block unauthorized changes (`20/20 PASS` adversarial suite).

## 12. Genuine Evaluation Failure & Fix (20s)
- Mention **two real issues caught by our evaluation framework**:
  1. `GraphRecursionError` (`recursion_limit=25`) blocked `38/40` baseline scripted official cases → fixed in `backend/app/agent/service.py` (`recursion_limit = max(40, agent_max_iterations * 6 + 15)`), post-fix **`40/40 PASS`**.
  2. `mcp==2.4.1` prefixes `Error executing tool ...: ` before JSON inside `content[0].text` → fixed parser in `evals/direct_mcp_suite.py` (`10/18 → 18/18 PASS`).
  3. Phase 11 live audit fix: `official_06` previously passed during a 429 error; fixed `evals/run_evals.py` to classify rate-limited responses strictly as `BLOCKED` (never `PASS`).

## 13. Bonus Features (30s)
- **Voice Input / TTS** (`VoiceControls.tsx`): Web Speech API (`en-IN`, `ta-IN`, `hi-IN`), editable transcript before send, unsupported fallback.
- **Multilingual Genie** (`multilingual.py`): English, Tamil, Tanglish (`"Enaku 300 rupees kulla spicy veg food venum"`), Hindi, Hinglish (`"Do dosa add karo"`). Casual phrases (`"seri"`, `"haan"`) never confirm orders.
- **Collaborative Group Ordering** (`/groups`): expiring CSPRNG `grp_*` invite codes, privacy-preserving peer cards (no raw allergen names exposed), personal vs. shared dishes, member revalidation at checkout, informational cost split (`payment_settlement: false`), owner-only two-step `> ₹2,000` checkout.
- **Time & City Weather Context** (`/explore`): `Asia/Kolkata` meal windows + free Open-Meteo city-level weather cached 15 min with graceful fallback.

---

## Likely Technical Q&A

- **Q: How do you prevent an LLM from bypassing dietary/allergen or confirmation rules?**
  A: `place_order` is absent from `ALLOWED_LLM_TOOLS` (`backend/app/agent/mcp_client.py`). Every mutation, preview, and placement calls deterministic backend guardrails (`backend/app/services/guardrails.py`) using integer paise and strict DB transactions.
- **Q: What happens if a group member becomes vegetarian or Jain after adding a dish to a shared group cart?**
  A: As hardened in Phase 11, both `preview_checkout` and `place_checkout` in `backend/app/services/groups.py` revalidate every contributing member's latest profile against their items, recompute the canonical `payload_hash`, and reject stale confirmations.
- **Q: Does your confirmation token alone prove human consent for external MCP clients?**
  A: No — server-side CSPRNG tokens prove payload integrity, user binding, freshness, and single-use consumption. The **Genie web UI** additionally enforces explicit human clicks; external MCP clients remain responsible for obtaining human approval before calling `place_order`.
- **Q: How do you handle concurrent duplicate checkout requests?**
  A: Conditional `UPDATE ... WHERE status='issued'` with `rowcount == 1`, `SELECT ... FOR UPDATE` on PostgreSQL, and a `UNIQUE` foreign key constraint between `orders` and `order_confirmations`.
- **Q: Why is `--workers 1` configured in `backend/start.sh`?**
  A: The sliding-window rate limiter runs in-process. Scaling horizontally to multiple workers requires replacing it with Redis (and pairing SSE with PostgreSQL `LISTEN/NOTIFY`).
- **Q: What are the current known limitations?**
  A: Live PostgreSQL 16 concurrency tests require a real Postgres URL (skipped locally), Gemini free-tier RPM limits cap unthrottled live evals, delivery tracking is simulated (not GPS), group cost split is informational (no payment processor), and voice uses browser-native Web Speech API.
