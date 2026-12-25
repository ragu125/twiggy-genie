from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

IntentType = Literal[
    "search",
    "recommend",
    "menu",
    "add_to_cart",
    "update_quantity",
    "remove_item",
    "swap_item",
    "view_cart",
    "switch_restaurant",
    "preview_order",
    "confirm_order",
    "decline_order",
    "track_order",
    "cancel_order",
    "change_budget",
    "clarify",
    "unknown",
]


class StructuredIntent(BaseModel):
    """Typed natural-language intent extracted from a user turn."""

    intent: IntentType = "unknown"
    city: str | None = None
    restaurant_name: str | None = None
    restaurant_id: str | None = None
    cuisine: str | None = None
    dish_name: str | None = None
    dish_id: str | None = None
    target_item_index: int | None = None  # e.g., 2 for "remove the second item"
    diet: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None
    allergens_to_add: list[str] = Field(default_factory=list)
    budget_inr: int | None = Field(default=None, gt=0)
    explicit_budget_change: bool = False
    max_eta_minutes: int | None = Field(default=None, ge=1)
    spice_min: int | None = Field(default=None, ge=0, le=5)
    spice_max: int | None = Field(default=None, ge=0, le=5)
    jain_only: bool = False
    quantity: int | None = Field(default=None, ge=0, le=50)
    delivery_address: str | None = None
    order_id: str | None = None
    cancel_reason: str | None = None
    needs_clarification: bool = False
    clarification_question: str | None = None
    relax_constraint: Literal["budget", "eta", "spice", "cuisine", "restaurant"] | None = None


class PlannedToolCall(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class TokenUsage(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost_usd: float | None = None
    model: str | None = None
    provider: str = "gemini"  # "gemini" | "mocked"


class LLMPlanResult(BaseModel):
    tool_calls: list[PlannedToolCall] = Field(default_factory=list)
    final_text: str | None = None
    usage: TokenUsage = Field(default_factory=TokenUsage)


class ConversationStateData(BaseModel):
    """Server-controlled persistent conversation state (never stores bearer tokens)."""

    active_intent: str | None = None
    city: str | None = None
    restaurant_preference: str | None = None
    restaurant_id_preference: str | None = None
    cuisine_preference: str | None = None
    diet: str | None = None
    allergens: list[str] = Field(default_factory=list)
    budget_inr: int | None = None
    max_eta_minutes: int | None = None
    spice_min: int | None = None
    spice_max: int | None = None
    spice_preference: str | None = None
    jain_only: bool = False
    quantity: int | None = None
    delivery_address: str | None = None
    current_cart_version: int | None = None
    pending_confirmation_id: str | None = None
    pending_preview_expires_at: str | None = None
    pending_preview_cart_version: int | None = None
    pending_preview_total_paise: int | None = None
    pending_preview_summary: dict[str, Any] | None = None
    pending_high_value_required: bool = False
    pending_normal_confirmed: bool = False
    pending_normal_confirmed_at: str | None = None
    last_order_id: str | None = None
    last_dish_id: str | None = None
    last_dish_name: str | None = None
    clarification_question: str | None = None
    clarification_context: dict[str, Any] | None = None
    tool_call_count: int = 0
    last_search_results: list[dict[str, Any]] = Field(default_factory=list)


# --- REST & SSE Request/Response Schemas ---


class CreateConversationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=160)


class ChatMessageResponse(BaseModel):
    id: UUID
    role: str
    content: str
    tool_name: str | None = None
    tool_trace: list[dict[str, Any]] | None = None
    correlation_id: str | None = None
    metrics: dict[str, Any] | None = None
    created_at: datetime


class ConversationSummaryResponse(BaseModel):
    id: UUID
    title: str | None
    status: str
    updated_at: datetime
    created_at: datetime


class ConversationDetailResponse(BaseModel):
    id: UUID
    title: str | None
    status: str
    state: dict[str, Any]
    messages: list[ChatMessageResponse]
    created_at: datetime
    updated_at: datetime


class ChatStreamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: UUID
    message: str = Field(min_length=1, max_length=2000)
    idempotency_key: str | None = Field(default=None, max_length=128)
    preferred_language: Literal["auto", "en", "ta", "tanglish", "hi", "hinglish"] = "auto"


class ChatConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: UUID
    confirmation_id: str = Field(min_length=1, max_length=256)
    stage: Literal["normal", "high_value"] = "normal"
    decision: Literal["approve", "decline"] = "approve"
    idempotency_key: str | None = Field(default=None, max_length=128)
