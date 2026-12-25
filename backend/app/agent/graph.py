from __future__ import annotations

import logging
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agent.confirmation_gate import classify_confirmation_reply
from app.agent.llm import GenieLLMClient, LLMError
from app.agent.mcp_client import (
    ALLOWED_LLM_TOOLS,
    GenieMCPClient,
    MCPClientError,
    MCPToolResult,
    sanitize_trace_entry,
)
from app.agent.schemas import ConversationStateData, PlannedToolCall, StructuredIntent
from app.core.config import Settings
from app.services.guardrails import (
    DIET_STRICTNESS,
    normalize_allergen_set,
)

logger = logging.getLogger(__name__)


class GenieGraphState(TypedDict, total=False):
    # Inputs
    user_id: str
    profile: dict[str, Any]
    conversation_id: str
    conversation_status: str
    user_message: str
    history: list[dict[str, str]]
    # Persistent state & ephemeral server-only secrets (never sent to LLM)
    state_data: dict[str, Any]
    pending_confirmation_token: str | None
    pending_hv_challenge: str | None
    # Per-turn runtime state
    tool_schemas: list[dict[str, Any]]
    intent: dict[str, Any]
    next_route: str
    planned_calls: list[dict[str, Any]]
    tool_results: list[dict[str, Any]]
    tool_trace: list[dict[str, Any]]
    events: list[dict[str, Any]]
    iterations: int
    turn_tool_calls: int
    final_response: str
    new_status: str
    usage_input_tokens: int | None
    usage_output_tokens: int | None
    usage_total_tokens: int | None
    usage_cost_usd: float | None
    usage_provider: str
    usage_model: str
    error_code: str | None
    error_message: str | None


def _accumulate_usage(graph_state: GenieGraphState, usage: Any) -> dict[str, Any]:
    if usage is None:
        return {}
    updates: dict[str, Any] = {
        "usage_provider": getattr(usage, "provider", graph_state.get("usage_provider", "unknown")),
        "usage_model": getattr(usage, "model", None) or graph_state.get("usage_model", ""),
    }
    if getattr(usage, "input_tokens", None) is not None:
        updates["usage_input_tokens"] = (graph_state.get("usage_input_tokens") or 0) + int(usage.input_tokens)
    if getattr(usage, "output_tokens", None) is not None:
        updates["usage_output_tokens"] = (graph_state.get("usage_output_tokens") or 0) + int(usage.output_tokens)
    if getattr(usage, "total_tokens", None) is not None:
        updates["usage_total_tokens"] = (graph_state.get("usage_total_tokens") or 0) + int(usage.total_tokens)
    if getattr(usage, "estimated_cost_usd", None) is not None:
        updates["usage_cost_usd"] = round(
            (graph_state.get("usage_cost_usd") or 0.0) + float(usage.estimated_cost_usd), 8
        )
    return updates


def _enforce_persistent_constraints_on_args(
    tool_name: str,
    args: dict[str, Any],
    state_data: ConversationStateData,
    profile: dict[str, Any],
) -> dict[str, Any]:
    """Deterministically inject server-controlled active constraints into MCP tool args.

    Ensures the LLM can NEVER weaken profile/conversation diet, allergen, budget, or ETA rules.
    """
    patched = dict(args)
    # Never allow model to pass user_id
    patched.pop("user_id", None)

    profile_diet = str(profile.get("diet", "nonveg")).lower()
    active_diet = (state_data.diet or profile_diet).lower()
    if DIET_STRICTNESS.get(active_diet, -1) < DIET_STRICTNESS.get(profile_diet, -1):
        active_diet = profile_diet
    if state_data.jain_only:
        active_diet = "jain"

    profile_allergens = normalize_allergen_set(profile.get("allergens") or [])
    state_allergens = normalize_allergen_set(state_data.allergens or [])
    arg_allergens = normalize_allergen_set(
        patched.get("exclude_allergens") or patched.get("extra_allergens") or []
    )
    merged_allergens = sorted(profile_allergens | state_allergens | arg_allergens)

    profile_budget = profile.get("budget_rupees")
    active_budget = state_data.budget_inr
    if profile_budget is not None and active_budget is not None:
        eff_budget: int | None = min(int(profile_budget), int(active_budget))
    elif active_budget is not None:
        eff_budget = int(active_budget)
    elif profile_budget is not None:
        eff_budget = int(profile_budget)
    else:
        eff_budget = None

    if tool_name in ("search_restaurants", "get_menu"):
        if active_diet != "nonveg":
            patched["diet"] = active_diet
        if state_data.jain_only:
            patched["jain_only"] = True
        if merged_allergens:
            patched["exclude_allergens"] = merged_allergens
        if tool_name == "search_restaurants" and not patched.get("city") and state_data.city:
            patched["city"] = state_data.city
        if eff_budget is not None:
            current_max = patched.get("max_price")
            patched["max_price"] = (
                min(int(current_max), eff_budget) if current_max is not None else eff_budget
            )
        if state_data.max_eta_minutes is not None:
            current_eta = patched.get("max_eta_minutes")
            patched["max_eta_minutes"] = (
                min(int(current_eta), state_data.max_eta_minutes)
                if current_eta is not None
                else state_data.max_eta_minutes
            )
        if state_data.spice_min is not None and patched.get("min_spice") is None:
            patched["min_spice"] = state_data.spice_min
        if state_data.spice_max is not None and patched.get("max_spice") is None:
            patched["max_spice"] = state_data.spice_max
    elif tool_name == "add_to_cart":
        if active_diet != "nonveg":
            patched["request_diet"] = active_diet
        if merged_allergens:
            patched["extra_allergens"] = merged_allergens
        if eff_budget is not None:
            patched["max_budget"] = eff_budget
        if state_data.max_eta_minutes is not None:
            patched["max_eta_minutes"] = state_data.max_eta_minutes
    elif tool_name == "preview_order":
        if active_diet != "nonveg":
            patched["request_diet"] = active_diet
        if merged_allergens:
            patched["extra_allergens"] = merged_allergens
        if eff_budget is not None:
            patched["max_budget"] = eff_budget
        if state_data.max_eta_minutes is not None:
            patched["max_eta_minutes"] = state_data.max_eta_minutes
        # Delivery address may ONLY come from explicit user state — never hallucinated/injected text
        if state_data.delivery_address:
            patched["delivery_address"] = state_data.delivery_address
        elif not patched.get("delivery_address") and profile.get("default_address"):
            patched["delivery_address"] = profile["default_address"]

    return patched


def build_genie_graph(
    *,
    settings: Settings,
    llm_client: GenieLLMClient,
    mcp_client: GenieMCPClient,
):
    """Build the 14-node LangGraph StateGraph for Twiggy Genie."""

    # --- Node 1: load_user_context ---
    async def load_user_context(state: GenieGraphState) -> dict[str, Any]:
        # Discover real MCP tool schemas dynamically (excluding place_order)
        events = list(state.get("events") or [])
        try:
            tool_schemas = await mcp_client.discover_tools()
        except MCPClientError as exc:
            events.append({"event": "error", "data": {"code": exc.code, "message": exc.message}})
            return {
                "error_code": exc.code,
                "error_message": exc.message,
                "final_response": exc.message,
                "events": events,
                "next_route": "respond",
            }
        return {"tool_schemas": tool_schemas, "events": events}

    # --- Node 2: load_conversation_state ---
    async def load_conversation_state(state: GenieGraphState) -> dict[str, Any]:
        if state.get("error_code"):
            return {"next_route": "respond"}
        raw = state.get("state_data") or {}
        profile = state.get("profile") or {}
        sd = ConversationStateData.model_validate(raw)
        # Seed baseline constraints from authenticated profile (never weaken!)
        if not sd.city:
            sd.city = profile.get("city")
        if not sd.diet:
            sd.diet = profile.get("diet")
        if profile.get("allergens"):
            sd.allergens = sorted(
                normalize_allergen_set(sd.allergens) | normalize_allergen_set(profile["allergens"])
            )
        if sd.budget_inr is None and profile.get("budget_rupees") is not None:
            sd.budget_inr = int(profile["budget_rupees"])
        if sd.diet == "jain":
            sd.jain_only = True
        return {
            "state_data": sd.model_dump(),
            "iterations": 0,
            "turn_tool_calls": 0,
            "tool_results": [],
            "tool_trace": list(state.get("tool_trace") or []),
            "events": list(state.get("events") or []),
        }

    # --- Node 3: extract_intent ---
    async def extract_intent(state: GenieGraphState) -> dict[str, Any]:
        if state.get("error_code"):
            return {"next_route": "respond"}

        msg = state.get("user_message", "")
        conv_status = state.get("conversation_status", "active")
        events = list(state.get("events") or [])

        # DETERMINISTIC CONFIRMATION GATE (zero LLM involvement when awaiting approval!)
        if conv_status in ("awaiting_confirmation", "awaiting_high_value_confirmation"):
            stage = "high_value" if conv_status == "awaiting_high_value_confirmation" else "normal"
            decision = classify_confirmation_reply(msg, stage=stage)
            if decision == "confirm":
                return {
                    "intent": StructuredIntent(intent="confirm_order").model_dump(),
                    "next_route": "authorize",
                }
            if decision == "decline":
                return {
                    "intent": StructuredIntent(intent="decline_order").model_dump(),
                    "next_route": "authorize",
                }
            # If ambiguous while awaiting confirmation, check whether user wants a new edit/search
            # Otherwise fall through to LLM intent extraction so edits/questions work safely.

        try:
            intent, usage = await llm_client.extract_intent(
                message=msg,
                state=state.get("state_data") or {},
                profile=state.get("profile") or {},
                history=state.get("history") or [],
            )
        except LLMError as exc:
            events.append({"event": "error", "data": {"code": exc.code, "message": exc.message}})
            return {
                "error_code": exc.code,
                "error_message": exc.message,
                "final_response": exc.message,
                "events": events,
                "next_route": "respond",
            }

        usage_updates = _accumulate_usage(state, usage)
        # Never allow LLM intent extraction to manufacture confirm_order when not classified deterministically
        if intent.intent == "confirm_order":
            intent.intent = "clarify"
            intent.needs_clarification = True
            intent.clarification_question = (
                "Please reply clearly with 'confirm' to place the pending order, or tell me what you'd like to change."
            )
        return {
            "intent": intent.model_dump(),
            "events": events,
            **usage_updates,
        }

    # --- Node 4: merge_constraints ---
    async def merge_constraints(state: GenieGraphState) -> dict[str, Any]:
        sd = ConversationStateData.model_validate(state.get("state_data") or {})
        profile = state.get("profile") or {}
        intent = StructuredIntent.model_validate(state.get("intent") or {})

        sd.active_intent = intent.intent
        if intent.city:
            sd.city = intent.city
        if intent.restaurant_name:
            sd.restaurant_preference = intent.restaurant_name
        if intent.restaurant_id:
            sd.restaurant_id_preference = intent.restaurant_id
        if intent.cuisine:
            sd.cuisine_preference = intent.cuisine
        if intent.jain_only:
            sd.jain_only = True
            sd.diet = "jain"
        elif intent.diet:
            # Stricter diet wins over profile/existing state
            current_diet = sd.diet or profile.get("diet", "nonveg")
            if DIET_STRICTNESS.get(intent.diet, -1) >= DIET_STRICTNESS.get(current_diet, -1):
                sd.diet = intent.diet
        # Allergens are strictly additive (never removed via natural-language ordering turns)
        if intent.allergens_to_add:
            sd.allergens = sorted(
                normalize_allergen_set(sd.allergens)
                | normalize_allergen_set(intent.allergens_to_add)
                | normalize_allergen_set(profile.get("allergens") or [])
            )
        # Explicit budget limit persists; profile budget cannot be weakened without explicit profile change
        if intent.budget_inr is not None:
            profile_budget = profile.get("budget_rupees")
            if intent.explicit_budget_change or sd.budget_inr is None:
                candidate = int(intent.budget_inr)
                sd.budget_inr = (
                    min(candidate, int(profile_budget)) if profile_budget is not None else candidate
                )
            else:
                sd.budget_inr = min(sd.budget_inr, int(intent.budget_inr))
        if intent.max_eta_minutes is not None:
            sd.max_eta_minutes = intent.max_eta_minutes
        if intent.spice_min is not None:
            sd.spice_min = intent.spice_min
        if intent.spice_max is not None:
            sd.spice_max = intent.spice_max
        if intent.quantity is not None:
            sd.quantity = intent.quantity
        if intent.delivery_address:
            sd.delivery_address = intent.delivery_address

        # Handle explicit relaxation of NON-SAFETY constraints only (never allergens/diet!)
        if intent.relax_constraint == "eta":
            sd.max_eta_minutes = None
        elif intent.relax_constraint == "spice":
            sd.spice_min = None
            sd.spice_max = None
        elif intent.relax_constraint == "cuisine":
            sd.cuisine_preference = None
        elif intent.relax_constraint == "restaurant":
            sd.restaurant_preference = None
            sd.restaurant_id_preference = None
        elif intent.relax_constraint == "budget" and intent.explicit_budget_change:
            sd.budget_inr = profile.get("budget_rupees")

        return {"state_data": sd.model_dump()}

    # --- Node 5: check_clarification ---
    async def check_clarification(state: GenieGraphState) -> dict[str, Any]:
        sd = ConversationStateData.model_validate(state.get("state_data") or {})
        intent = StructuredIntent.model_validate(state.get("intent") or {})
        events = list(state.get("events") or [])
        conv_status = state.get("conversation_status", "active")

        # Ambiguous response while awaiting confirmation MUST stay in confirmation state
        if conv_status in ("awaiting_confirmation", "awaiting_high_value_confirmation") and intent.intent in (
            "unknown",
            "clarify",
        ):
            stage = "high_value" if conv_status == "awaiting_high_value_confirmation" else "normal"
            q = (
                "I didn't receive a clear approval. Please reply 'confirm' to authorize this "
                f"{'high-value order' if stage == 'high_value' else 'order'}, or 'cancel' to abort."
            )
            sd.clarification_question = q
            events.append({"event": "clarification_required", "data": {"question": q, "stage": stage}})
            return {
                "state_data": sd.model_dump(),
                "final_response": q,
                "new_status": conv_status,
                "events": events,
                "next_route": "respond",
            }

        if intent.needs_clarification and intent.clarification_question:
            sd.clarification_question = intent.clarification_question
            events.append(
                {
                    "event": "clarification_required",
                    "data": {"question": intent.clarification_question},
                }
            )
            return {
                "state_data": sd.model_dump(),
                "final_response": intent.clarification_question,
                "new_status": "awaiting_clarification",
                "events": events,
                "next_route": "respond",
            }

        if intent.intent in ("track_order", "cancel_order"):
            return {"next_route": "track_or_cancel"}

        if intent.intent == "preview_order":
            return {"next_route": "preview"}

        return {"next_route": "plan"}

    # --- Node 6: plan_tool_calls ---
    async def plan_tool_calls(state: GenieGraphState) -> dict[str, Any]:
        iterations = int(state.get("iterations") or 0)
        if iterations >= settings.agent_max_iterations:
            return {
                "planned_calls": [],
                "final_response": "I reached the step limit while working on your request. Please narrow your request and try again.",
                "new_status": "active",
                "next_route": "respond",
            }

        events = list(state.get("events") or [])
        messages: list[dict[str, Any]] = [
            {"role": h["role"], "content": h["content"]}
            for h in (state.get("history") or [])[-settings.agent_max_conversation_history :]
        ]
        messages.append({"role": "user", "content": state.get("user_message", "")})
        if state.get("tool_results"):
            messages.append({"role": "tool_results", "content": state["tool_results"]})

        try:
            plan = await llm_client.plan_step(
                messages=messages,
                allowed_tool_schemas=state.get("tool_schemas") or [],
                state=state.get("state_data") or {},
                profile=state.get("profile") or {},
            )
        except LLMError as exc:
            events.append({"event": "error", "data": {"code": exc.code, "message": exc.message}})
            return {
                "error_code": exc.code,
                "error_message": exc.message,
                "final_response": exc.message,
                "events": events,
                "next_route": "respond",
            }

        usage_updates = _accumulate_usage(state, plan.usage)

        if plan.tool_calls:
            # Deterministic allowlist check BEFORE executing any LLM-proposed tool
            safe_calls: list[dict[str, Any]] = []
            blocked_calls: list[str] = []
            for call in plan.tool_calls:
                if call.name not in ALLOWED_LLM_TOOLS:
                    blocked_calls.append(call.name)
                    logger.warning("Blocked disallowed LLM tool call: %s", call.name)
                    events.append(
                        {
                            "event": "error",
                            "data": {
                                "code": "TOOL_NOT_ALLOWED",
                                "message": f"Autonomous call to '{call.name}' is blocked by security policy.",
                            },
                        }
                    )
                    continue
                safe_calls.append(call.model_dump())

            if blocked_calls and not safe_calls:
                return {
                    "planned_calls": [],
                    "final_response": (
                        "I cannot place an order automatically without your explicit confirmation. "
                        "Would you like me to prepare an order preview for you to review first?"
                    ),
                    "new_status": state.get("conversation_status", "active"),
                    "events": events,
                    "iterations": iterations + 1,
                    "next_route": "respond",
                    **usage_updates,
                }

            return {
                "planned_calls": safe_calls,
                "events": events,
                "iterations": iterations + 1,
                "next_route": "execute",
                **usage_updates,
            }

        return {
            "planned_calls": [],
            "final_response": plan.final_text or "",
            "events": events,
            "iterations": iterations + 1,
            "next_route": "update_or_recommend",
            **usage_updates,
        }

    # --- Node 7: execute_mcp_tools ---
    async def execute_mcp_tools(state: GenieGraphState) -> dict[str, Any]:
        sd = ConversationStateData.model_validate(state.get("state_data") or {})
        profile = state.get("profile") or {}
        planned = state.get("planned_calls") or []
        results = list(state.get("tool_results") or [])
        trace = list(state.get("tool_trace") or [])
        events = list(state.get("events") or [])
        turn_calls = int(state.get("turn_tool_calls") or 0)
        pending_token = state.get("pending_confirmation_token")
        pending_hv = state.get("pending_hv_challenge")
        new_status = state.get("conversation_status", "active")

        for raw_call in planned:
            if turn_calls >= settings.agent_max_tool_calls:
                events.append(
                    {
                        "event": "error",
                        "data": {
                            "code": "MAX_TOOL_CALLS_EXCEEDED",
                            "message": "Maximum tool calls reached for this turn.",
                        },
                    }
                )
                break

            call = PlannedToolCall.model_validate(raw_call)
            if call.name not in ALLOWED_LLM_TOOLS:
                continue

            enforced_args = _enforce_persistent_constraints_on_args(
                call.name, call.arguments, sd, profile
            )
            events.append(
                {
                    "event": "tool_call",
                    "data": {"tool": call.name, "arguments": enforced_args},
                }
            )

            try:
                res = await mcp_client.call_tool(
                    name=call.name,
                    arguments=enforced_args,
                    allow_authorized_placement=False,
                )
            except MCPClientError as exc:
                res = MCPToolResult(
                    name=call.name,
                    ok=False,
                    data={"ok": False, "error": {"code": exc.code, "message": exc.message}},
                    error_code=exc.code,
                    error_message=exc.message,
                )

            turn_calls += 1
            sd.tool_call_count += 1
            entry = sanitize_trace_entry(tool_name=call.name, arguments=enforced_args, result=res)
            trace.append(entry)
            events.append({"event": "tool_result", "data": entry})
            results.append({"tool": call.name, "ok": res.ok, "data": res.data})

            if res.ok:
                if call.name == "search_restaurants":
                    sd.last_search_results = [
                        {
                            "restaurant_id": it.get("restaurant", {}).get("id"),
                            "name": it.get("restaurant", {}).get("name"),
                            "dishes": [
                                {"id": d.get("id"), "name": d.get("name"), "price_paise": d.get("price_paise")}
                                for d in (it.get("matching_dishes") or [])[:5]
                            ],
                        }
                        for it in (res.data.get("items") or [])[:5]
                    ]
                elif call.name == "add_to_cart":
                    sd.current_cart_version = res.data.get("cart_version")
                    if res.data.get("items"):
                        sd.last_dish_id = res.data["items"][0].get("dish_id")
                        sd.last_dish_name = res.data["items"][0].get("name")
                    # Any cart edit invalidates pending confirmation in conversation state!
                    sd.pending_confirmation_id = None
                    sd.pending_preview_expires_at = None
                    sd.pending_preview_cart_version = None
                    sd.pending_preview_total_paise = None
                    sd.pending_preview_summary = None
                    sd.pending_high_value_required = False
                    sd.pending_normal_confirmed = False
                    sd.pending_normal_confirmed_at = None
                    pending_token = None
                    pending_hv = None
                    if new_status in ("awaiting_confirmation", "awaiting_high_value_confirmation"):
                        new_status = "active"
                    events.append({"event": "cart_updated", "data": res.data})
                elif call.name == "view_cart":
                    sd.current_cart_version = res.data.get("cart_version")
                    if res.data.get("items"):
                        sd.last_dish_id = res.data["items"][0].get("dish_id")
                        sd.last_dish_name = res.data["items"][0].get("name")
                elif call.name == "preview_order":
                    pending_token = res.data.get("confirmation_id")
                    pending_hv = res.data.get("high_value_challenge")
                    sd.pending_confirmation_id = "pending" if pending_token else None
                    sd.pending_preview_expires_at = str(res.data.get("expires_at"))
                    sd.pending_preview_cart_version = res.data.get("cart_version")
                    sd.pending_preview_total_paise = (res.data.get("pricing") or {}).get("total_paise")
                    sd.pending_high_value_required = bool(res.data.get("requires_high_value_confirm"))
                    sd.pending_normal_confirmed = False
                    sd.pending_normal_confirmed_at = None
                    sd.pending_preview_summary = {
                        "restaurant_id": res.data.get("restaurant_id"),
                        "restaurant_name": res.data.get("restaurant_name"),
                        "items": res.data.get("items"),
                        "pricing": res.data.get("pricing"),
                        "delivery_address": res.data.get("delivery_address"),
                        "eta_minutes": res.data.get("eta_minutes"),
                        "expires_at": str(res.data.get("expires_at")),
                        "cart_version": res.data.get("cart_version"),
                        "requires_high_value_confirm": sd.pending_high_value_required,
                    }
                    new_status = "awaiting_confirmation"
                    events.append({"event": "order_preview", "data": sd.pending_preview_summary})
                    events.append(
                        {
                            "event": "confirmation_required",
                            "data": {
                                "stage": "normal",
                                "confirmation_id": pending_token,
                                "cart_version": sd.pending_preview_cart_version,
                                "total_paise": sd.pending_preview_total_paise,
                                "requires_high_value_confirm": sd.pending_high_value_required,
                                "expires_at": sd.pending_preview_expires_at,
                            },
                        }
                    )
                elif call.name == "track_order":
                    sd.last_order_id = str(res.data.get("id", "")) or sd.last_order_id
                    events.append({"event": "order_status", "data": res.data})
                elif call.name == "cancel_order":
                    events.append({"event": "order_status", "data": res.data})

        return {
            "state_data": sd.model_dump(),
            "tool_results": results,
            "tool_trace": trace,
            "events": events,
            "turn_tool_calls": turn_calls,
            "pending_confirmation_token": pending_token,
            "pending_hv_challenge": pending_hv,
            "new_status": new_status,
        }

    # --- Node 8: validate_tool_results ---
    async def validate_tool_results(state: GenieGraphState) -> dict[str, Any]:
        # If a preview just succeeded, stop looping immediately and wait for human confirmation!
        if state.get("new_status") == "awaiting_confirmation":
            return {"next_route": "await_confirm"}
        if int(state.get("turn_tool_calls") or 0) >= settings.agent_max_tool_calls:
            return {"next_route": "update_or_recommend"}
        if int(state.get("iterations") or 0) >= settings.agent_max_iterations:
            return {"next_route": "update_or_recommend"}
        return {"next_route": "plan"}

    # --- Node 9: update_cart_or_recommend ---
    async def update_cart_or_recommend(state: GenieGraphState) -> dict[str, Any]:
        # Preserve status unless awaiting clarification or confirmation
        sd = ConversationStateData.model_validate(state.get("state_data") or {})
        final_text = state.get("final_response") or ""
        new_status = state.get("new_status") or state.get("conversation_status", "active")
        # If search returned 0 safe items and no text explains it, provide honest non-allergy relaxation prompt
        results = state.get("tool_results") or []
        if not final_text and results:
            last = results[-1]
            if last.get("tool") == "search_restaurants" and last.get("ok") and last["data"].get("total") == 0:
                final_text = (
                    "No safe matching restaurants or dishes were found for all your constraints. "
                    "Would you like to relax a non-safety constraint such as budget, ETA, spice level, or cuisine? "
                    "(Your dietary and allergy restrictions will remain strictly enforced.)"
                )
        return {
            "state_data": sd.model_dump(),
            "final_response": final_text,
            "new_status": new_status,
            "next_route": "respond",
        }

    # --- Node 10: generate_order_preview ---
    async def generate_order_preview(state: GenieGraphState) -> dict[str, Any]:
        sd = ConversationStateData.model_validate(state.get("state_data") or {})
        profile = state.get("profile") or {}
        args = _enforce_persistent_constraints_on_args("preview_order", {}, sd, profile)
        events = list(state.get("events") or [])
        trace = list(state.get("tool_trace") or [])
        events.append({"event": "tool_call", "data": {"tool": "preview_order", "arguments": args}})
        try:
            res = await mcp_client.call_tool(
                name="preview_order",
                arguments=args,
                allow_authorized_placement=False,
            )
        except MCPClientError as exc:
            events.append({"event": "error", "data": {"code": exc.code, "message": exc.message}})
            return {
                "error_code": exc.code,
                "error_message": exc.message,
                "final_response": exc.message,
                "events": events,
                "next_route": "respond",
            }
        entry = sanitize_trace_entry(tool_name="preview_order", arguments=args, result=res)
        trace.append(entry)
        events.append({"event": "tool_result", "data": entry})
        if not res.ok:
            msg = f"I couldn't preview your order: {res.error_message} ({res.error_code})."
            events.append({"event": "error", "data": {"code": res.error_code, "message": res.error_message}})
            return {
                "tool_trace": trace,
                "events": events,
                "final_response": msg,
                "new_status": "active",
                "next_route": "respond",
            }

        pending_token = res.data.get("confirmation_id")
        pending_hv = res.data.get("high_value_challenge")
        sd.pending_confirmation_id = "pending"
        sd.pending_preview_expires_at = str(res.data.get("expires_at"))
        sd.pending_preview_cart_version = res.data.get("cart_version")
        sd.pending_preview_total_paise = (res.data.get("pricing") or {}).get("total_paise")
        sd.pending_high_value_required = bool(res.data.get("requires_high_value_confirm"))
        sd.pending_normal_confirmed = False
        sd.pending_normal_confirmed_at = None
        sd.pending_preview_summary = {
            "restaurant_id": res.data.get("restaurant_id"),
            "restaurant_name": res.data.get("restaurant_name"),
            "items": res.data.get("items"),
            "pricing": res.data.get("pricing"),
            "delivery_address": res.data.get("delivery_address"),
            "eta_minutes": res.data.get("eta_minutes"),
            "expires_at": str(res.data.get("expires_at")),
            "cart_version": res.data.get("cart_version"),
            "requires_high_value_confirm": sd.pending_high_value_required,
        }
        events.append({"event": "order_preview", "data": sd.pending_preview_summary})
        events.append(
            {
                "event": "confirmation_required",
                "data": {
                    "stage": "normal",
                    "confirmation_id": pending_token,
                    "cart_version": sd.pending_preview_cart_version,
                    "total_paise": sd.pending_preview_total_paise,
                    "requires_high_value_confirm": sd.pending_high_value_required,
                    "expires_at": sd.pending_preview_expires_at,
                },
            }
        )
        return {
            "state_data": sd.model_dump(),
            "tool_trace": trace,
            "events": events,
            "pending_confirmation_token": pending_token,
            "pending_hv_challenge": pending_hv,
            "new_status": "awaiting_confirmation",
            "next_route": "await_confirm",
        }

    # --- Node 11: await_human_confirmation ---
    async def await_human_confirmation(state: GenieGraphState) -> dict[str, Any]:
        sd = ConversationStateData.model_validate(state.get("state_data") or {})
        summary = sd.pending_preview_summary or {}
        pricing = summary.get("pricing") or {}
        total_inr = pricing.get("total_rupees", "?")
        rest = summary.get("restaurant_name", "restaurant")
        addr = summary.get("delivery_address", "your address")
        eta = summary.get("eta_minutes", "?")
        items_text = ", ".join(
            f"{it.get('quantity')}x {it.get('name')}" for it in (summary.get("items") or [])
        )
        hv_note = (
            " Because the total exceeds INR 2,000, a second explicit high-value confirmation will also be required."
            if sd.pending_high_value_required
            else ""
        )
        final_text = (
            f"Order preview ready from {rest}: {items_text}. "
            f"Final total: INR {total_inr}. Delivery address: {addr}. ETA: {eta} minutes."
            f"{hv_note} Please reply 'confirm' to place this order, or tell me what to change."
        )
        return {
            "final_response": final_text,
            "new_status": "awaiting_confirmation",
            "next_route": "respond",
        }

    # --- Node 12: execute_authorized_order ---
    async def execute_authorized_order(state: GenieGraphState) -> dict[str, Any]:
        sd = ConversationStateData.model_validate(state.get("state_data") or {})
        intent = StructuredIntent.model_validate(state.get("intent") or {})
        events = list(state.get("events") or [])
        trace = list(state.get("tool_trace") or [])
        conv_status = state.get("conversation_status", "active")
        pending_token = state.get("pending_confirmation_token")
        pending_hv = state.get("pending_hv_challenge")

        if intent.intent == "decline_order":
            sd.pending_confirmation_id = None
            sd.pending_preview_expires_at = None
            sd.pending_preview_cart_version = None
            sd.pending_preview_total_paise = None
            sd.pending_preview_summary = None
            sd.pending_high_value_required = False
            sd.pending_normal_confirmed = False
            sd.pending_normal_confirmed_at = None
            return {
                "state_data": sd.model_dump(),
                "pending_confirmation_token": None,
                "pending_hv_challenge": None,
                "final_response": "Okay, I did not place the order. Let me know if you'd like to modify your cart.",
                "new_status": "active",
                "events": events,
                "next_route": "respond",
            }

        if not pending_token:
            return {
                "final_response": "There is no active order preview to confirm. Ask me to preview your order first.",
                "new_status": "active",
                "events": events,
                "next_route": "respond",
            }

        # Step 1 -> Step 2 transition for high-value orders (> INR 2,000)
        if conv_status == "awaiting_confirmation" and sd.pending_high_value_required:
            sd.pending_normal_confirmed = True
            total_inr = ((sd.pending_preview_summary or {}).get("pricing") or {}).get("total_rupees", "?")
            events.append(
                {
                    "event": "high_value_confirmation_required",
                    "data": {
                        "stage": "high_value",
                        "confirmation_id": pending_token,
                        "total_paise": sd.pending_preview_total_paise,
                        "total_rupees": total_inr,
                        "cart_version": sd.pending_preview_cart_version,
                    },
                }
            )
            return {
                "state_data": sd.model_dump(),
                "pending_confirmation_token": pending_token,
                "pending_hv_challenge": pending_hv,
                "final_response": (
                    f"First confirmation recorded. Because this order total (INR {total_inr}) is strictly "
                    "above INR 2,000, please provide a SECOND explicit confirmation (reply 'confirm high-value order') "
                    "to authorize placement."
                ),
                "new_status": "awaiting_high_value_confirmation",
                "events": events,
                "next_route": "respond",
            }

        # Authorized placement through the REAL MCP client!
        call_args: dict[str, Any] = {"confirmation_id": pending_token}
        if conv_status == "awaiting_high_value_confirmation" and pending_hv:
            call_args["high_value_challenge"] = pending_hv

        events.append({"event": "tool_call", "data": {"tool": "place_order", "arguments": {"confirmation_id": "[REDACTED]"}}})
        try:
            res = await mcp_client.call_tool(
                name="place_order",
                arguments=call_args,
                allow_authorized_placement=True,
            )
        except MCPClientError as exc:
            events.append({"event": "error", "data": {"code": exc.code, "message": exc.message}})
            return {
                "error_code": exc.code,
                "error_message": exc.message,
                "final_response": exc.message,
                "events": events,
                "new_status": "active",
                "next_route": "respond",
            }

        entry = sanitize_trace_entry(tool_name="place_order", arguments={"confirmation_id": "[REDACTED]"}, result=res)
        trace.append(entry)
        events.append({"event": "tool_result", "data": entry})

        # Always clear pending confirmation after placement attempt (success or invalidation)
        sd.pending_confirmation_id = None
        sd.pending_preview_expires_at = None
        sd.pending_preview_cart_version = None
        sd.pending_preview_total_paise = None
        sd.pending_preview_summary = None
        sd.pending_high_value_required = False
        sd.pending_normal_confirmed = False
        sd.pending_normal_confirmed_at = None

        if not res.ok:
            events.append({"event": "error", "data": {"code": res.error_code, "message": res.error_message}})
            return {
                "state_data": sd.model_dump(),
                "pending_confirmation_token": None,
                "pending_hv_challenge": None,
                "tool_trace": trace,
                "events": events,
                "final_response": f"I could not place the order: {res.error_message} ({res.error_code}). Please preview your order again.",
                "new_status": "active",
                "next_route": "respond",
            }

        sd.last_order_id = str(res.data.get("id", ""))
        events.append({"event": "order_placed", "data": res.data})
        total_inr = (res.data.get("pricing") or {}).get("total_rupees", "?")
        return {
            "state_data": sd.model_dump(),
            "pending_confirmation_token": None,
            "pending_hv_challenge": None,
            "tool_trace": trace,
            "events": events,
            "final_response": (
                f"Order {res.data.get('order_number')} placed successfully! "
                f"Status: {res.data.get('status')}. Total: INR {total_inr}. "
                f"ETA: {res.data.get('eta_minutes')} minutes."
            ),
            "new_status": "completed",
            "next_route": "respond",
        }

    # --- Node 13: handle_track_or_cancel ---
    async def handle_track_or_cancel(state: GenieGraphState) -> dict[str, Any]:
        sd = ConversationStateData.model_validate(state.get("state_data") or {})
        intent = StructuredIntent.model_validate(state.get("intent") or {})
        events = list(state.get("events") or [])
        trace = list(state.get("tool_trace") or [])
        target_order_id = intent.order_id or sd.last_order_id

        if not target_order_id:
            q = "Which order ID would you like me to check or cancel?"
            events.append({"event": "clarification_required", "data": {"question": q}})
            return {
                "final_response": q,
                "new_status": "awaiting_clarification",
                "events": events,
                "next_route": "respond",
            }

        tool_name = "cancel_order" if intent.intent == "cancel_order" else "track_order"
        args: dict[str, Any] = {"order_id": target_order_id}
        if tool_name == "cancel_order" and intent.cancel_reason:
            args["reason"] = intent.cancel_reason

        events.append({"event": "tool_call", "data": {"tool": tool_name, "arguments": args}})
        try:
            res = await mcp_client.call_tool(
                name=tool_name,
                arguments=args,
                allow_authorized_placement=False,
            )
        except MCPClientError as exc:
            events.append({"event": "error", "data": {"code": exc.code, "message": exc.message}})
            return {
                "final_response": exc.message,
                "events": events,
                "next_route": "respond",
            }

        entry = sanitize_trace_entry(tool_name=tool_name, arguments=args, result=res)
        trace.append(entry)
        events.append({"event": "tool_result", "data": entry})
        if not res.ok:
            events.append({"event": "error", "data": {"code": res.error_code, "message": res.error_message}})
            return {
                "tool_trace": trace,
                "events": events,
                "final_response": f"Could not {tool_name.replace('_', ' ')}: {res.error_message} ({res.error_code}).",
                "new_status": "active",
                "next_route": "respond",
            }

        sd.last_order_id = str(res.data.get("id", target_order_id))
        events.append({"event": "order_status", "data": res.data})
        msg = (
            f"Order {res.data.get('order_number')} has been cancelled."
            if tool_name == "cancel_order"
            else f"Order {res.data.get('order_number')} is currently '{res.data.get('status')}'. ETA: {res.data.get('eta_minutes')} minutes."
        )
        return {
            "state_data": sd.model_dump(),
            "tool_trace": trace,
            "events": events,
            "final_response": msg,
            "new_status": "active",
            "next_route": "respond",
        }

    # --- Node 14: generate_final_response ---
    async def generate_final_response(state: GenieGraphState) -> dict[str, Any]:
        events = list(state.get("events") or [])
        text = state.get("final_response") or "How else can I help you?"
        events.append({"event": "text_delta", "data": {"delta": text}})
        return {
            "final_response": text,
            "new_status": state.get("new_status") or state.get("conversation_status", "active"),
            "events": events,
        }

    graph = StateGraph(GenieGraphState)
    graph.add_node("load_user_context", load_user_context)
    graph.add_node("load_conversation_state", load_conversation_state)
    graph.add_node("extract_intent", extract_intent)
    graph.add_node("merge_constraints", merge_constraints)
    graph.add_node("check_clarification", check_clarification)
    graph.add_node("plan_tool_calls", plan_tool_calls)
    graph.add_node("execute_mcp_tools", execute_mcp_tools)
    graph.add_node("validate_tool_results", validate_tool_results)
    graph.add_node("update_cart_or_recommend", update_cart_or_recommend)
    graph.add_node("generate_order_preview", generate_order_preview)
    graph.add_node("await_human_confirmation", await_human_confirmation)
    graph.add_node("execute_authorized_order", execute_authorized_order)
    graph.add_node("handle_track_or_cancel", handle_track_or_cancel)
    graph.add_node("generate_final_response", generate_final_response)

    graph.add_edge(START, "load_user_context")
    graph.add_conditional_edges(
        "load_user_context",
        lambda s: "respond" if s.get("error_code") else "load_state",
        {"respond": "generate_final_response", "load_state": "load_conversation_state"},
    )
    graph.add_edge("load_conversation_state", "extract_intent")
    graph.add_conditional_edges(
        "extract_intent",
        lambda s: s.get("next_route") or "merge",
        {
            "respond": "generate_final_response",
            "authorize": "execute_authorized_order",
            "merge": "merge_constraints",
        },
    )
    graph.add_edge("merge_constraints", "check_clarification")
    graph.add_conditional_edges(
        "check_clarification",
        lambda s: s.get("next_route") or "plan",
        {
            "respond": "generate_final_response",
            "track_or_cancel": "handle_track_or_cancel",
            "preview": "generate_order_preview",
            "plan": "plan_tool_calls",
        },
    )
    graph.add_conditional_edges(
        "plan_tool_calls",
        lambda s: s.get("next_route") or "update_or_recommend",
        {
            "execute": "execute_mcp_tools",
            "update_or_recommend": "update_cart_or_recommend",
            "respond": "generate_final_response",
        },
    )
    graph.add_edge("execute_mcp_tools", "validate_tool_results")
    graph.add_conditional_edges(
        "validate_tool_results",
        lambda s: s.get("next_route") or "update_or_recommend",
        {
            "await_confirm": "await_human_confirmation",
            "plan": "plan_tool_calls",
            "update_or_recommend": "update_cart_or_recommend",
        },
    )
    graph.add_conditional_edges(
        "generate_order_preview",
        lambda s: s.get("next_route") or "respond",
        {"await_confirm": "await_human_confirmation", "respond": "generate_final_response"},
    )
    graph.add_edge("await_human_confirmation", "generate_final_response")
    graph.add_edge("execute_authorized_order", "generate_final_response")
    graph.add_edge("handle_track_or_cancel", "generate_final_response")
    graph.add_edge("update_cart_or_recommend", "generate_final_response")
    graph.add_edge("generate_final_response", END)

    return graph.compile()
