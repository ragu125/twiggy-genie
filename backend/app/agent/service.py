from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.graph import build_genie_graph
from app.agent.llm import GeminiLLMClient, GenieLLMClient, LLMError
from app.agent.mcp_client import GenieMCPClient, MCPClientError, sanitize_trace_entry
from app.agent.schemas import (
    ChatMessageResponse,
    ConversationDetailResponse,
    ConversationStateData,
    ConversationSummaryResponse,
)
from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError
from app.core.logging import redact_value
from app.models.conversation import Conversation, ConversationMessage
from app.models.user import User
from app.repositories.audit import AuditRepository
from app.services.multilingual import extract_multilingual_hints, localized_language_instruction
from app.services.profile import profile_to_response


def format_sse(event: str, data: dict) -> str:
    # Preserve the ephemeral confirmation_id ONLY on explicit confirmation prompt events
    # so the authenticated frontend/UI can send it back to POST /api/chat/confirm.
    # All other events, traces, logs, and errors are strictly redacted.
    if event in ("confirmation_required", "high_value_confirmation_required"):
        safe_data = dict(data)
    else:
        safe_data = redact_value(data)
    return f"event: {event}\ndata: {json.dumps(safe_data, default=str)}\n\n"


def _scrub_state_for_client(state: dict) -> dict:
    clean = dict(state or {})
    clean.pop("pending_hv_challenge", None)
    clean.pop("pending_confirmation_token", None)
    return redact_value(clean)


class ChatService:
    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        audit: AuditRepository,
        llm_client: GenieLLMClient | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.audit = audit
        self._llm_client_override = llm_client

    def _resolve_llm(self) -> GenieLLMClient:
        if self._llm_client_override is not None:
            return self._llm_client_override
        return GeminiLLMClient(self.settings)

    def create_conversation(self, *, user: User, title: str | None = None) -> ConversationDetailResponse:
        profile = user.profile
        initial_state = ConversationStateData(
            city=profile.city if profile else None,
            diet=profile.diet if profile else None,
            allergens=list(profile.allergens or []) if profile else [],
            budget_inr=(profile.budget_paise // 100) if (profile and profile.budget_paise) else None,
            jain_only=(profile.diet == "jain") if profile else False,
        )
        conv = Conversation(
            user_id=user.id,
            title=title.strip() if title else "New Genie Chat",
            status="active",
            state=initial_state.model_dump(),
        )
        self.db.add(conv)
        self.audit.record(
            source="agent",
            event_type="chat.conversation_created",
            outcome="allowed",
            user_id=user.id,
            resource_type="conversation",
            resource_id=str(conv.id),
        )
        self.db.commit()
        self.db.refresh(conv)
        return self._to_detail(conv)

    def list_conversations(self, *, user: User) -> list[ConversationSummaryResponse]:
        rows = (
            self.db.execute(
                select(Conversation)
                .where(Conversation.user_id == user.id)
                .order_by(Conversation.updated_at.desc())
            )
            .scalars()
            .all()
        )
        return [
            ConversationSummaryResponse(
                id=c.id,
                title=c.title,
                status=c.status,
                created_at=c.created_at,
                updated_at=c.updated_at,
            )
            for c in rows
        ]

    def _get_owned_conversation(self, *, user: User, conversation_id: UUID) -> Conversation:
        conv = self.db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user.id,
            )
        ).scalar_one_or_none()
        if conv is None:
            raise NotFoundError("CONVERSATION_NOT_FOUND", "Conversation not found.")
        return conv

    def get_conversation(self, *, user: User, conversation_id: UUID) -> ConversationDetailResponse:
        conv = self._get_owned_conversation(user=user, conversation_id=conversation_id)
        return self._to_detail(conv)

    def delete_conversation(self, *, user: User, conversation_id: UUID) -> None:
        conv = self._get_owned_conversation(user=user, conversation_id=conversation_id)
        self.db.delete(conv)
        self.audit.record(
            source="agent",
            event_type="chat.conversation_deleted",
            outcome="allowed",
            user_id=user.id,
            resource_type="conversation",
            resource_id=str(conversation_id),
        )
        self.db.commit()

    def _to_detail(self, conv: Conversation) -> ConversationDetailResponse:
        messages = (
            self.db.execute(
                select(ConversationMessage)
                .where(ConversationMessage.conversation_id == conv.id)
                .order_by(ConversationMessage.created_at.asc())
            )
            .scalars()
            .all()
        )
        return ConversationDetailResponse(
            id=conv.id,
            title=conv.title,
            status=conv.status,
            state=_scrub_state_for_client(conv.state),
            messages=[
                ChatMessageResponse(
                    id=m.id,
                    role=m.role,
                    content=m.content,
                    tool_name=m.tool_name,
                    tool_trace=m.tool_trace,
                    correlation_id=m.correlation_id,
                    metrics=m.metrics,
                    created_at=m.created_at,
                )
                for m in messages
            ],
            created_at=conv.created_at,
            updated_at=conv.updated_at,
        )

    async def stream_turn(
        self,
        *,
        user: User,
        bearer_token: str,
        conversation_id: UUID,
        message: str,
        idempotency_key: str | None = None,
        preferred_language: str = "auto",
    ) -> AsyncIterator[str]:
        correlation_id = f"req_{uuid4().hex[:12]}"
        start_time = time.monotonic()

        conv = self._get_owned_conversation(user=user, conversation_id=conversation_id)
        hints = extract_multilingual_hints(message, preferred_language)
        yield format_sse(
            "message_start",
            {
                "conversation_id": str(conv.id),
                "correlation_id": correlation_id,
                "status": conv.status,
                "language": hints.detected_language,
            },
        )

        # Prevent duplicate execution on retried streaming submissions
        if idempotency_key:
            existing = self.db.execute(
                select(ConversationMessage).where(
                    ConversationMessage.conversation_id == conv.id,
                    ConversationMessage.idempotency_key == idempotency_key,
                )
            ).scalar_one_or_none()
            if existing is not None:
                yield format_sse(
                    "text_delta",
                    {"delta": "Duplicate request detected; original turn already processed."},
                )
                yield format_sse(
                    "done",
                    {
                        "conversation_id": str(conv.id),
                        "correlation_id": correlation_id,
                        "status": conv.status,
                        "duplicate": True,
                    },
                )
                return

        try:
            llm_client = self._resolve_llm()
        except LLMError as exc:
            yield format_sse("error", {"code": exc.code, "message": exc.message})
            yield format_sse(
                "done",
                {"conversation_id": str(conv.id), "correlation_id": correlation_id, "status": conv.status},
            )
            return

        # Persist sanitized user message (never store raw bearer tokens)
        clean_user_msg = str(redact_value(message))
        self.db.add(
            ConversationMessage(
                conversation_id=conv.id,
                role="user",
                content=clean_user_msg,
                idempotency_key=idempotency_key,
                correlation_id=correlation_id,
            )
        )
        self.db.commit()

        history_rows = (
            self.db.execute(
                select(ConversationMessage)
                .where(ConversationMessage.conversation_id == conv.id)
                .order_by(ConversationMessage.created_at.desc())
                .limit(self.settings.agent_max_conversation_history)
            )
            .scalars()
            .all()
        )
        history = [
            {"role": m.role, "content": m.content}
            for m in reversed(history_rows)
        ]
        # Exclude the just-added message from history passed alongside current user_message
        if history and history[-1]["role"] == "user" and history[-1]["content"] == clean_user_msg:
            history = history[:-1]

        profile_dict = (
            profile_to_response(user.profile).model_dump(mode="json")
            if user.profile is not None
            else {}
        )

        mcp_client = GenieMCPClient(
            mcp_url=self.settings.mcp_server_url,
            bearer_token=bearer_token,
            timeout_seconds=self.settings.agent_request_timeout,
        )
        compiled_graph = build_genie_graph(
            settings=self.settings,
            llm_client=llm_client,
            mcp_client=mcp_client,
        )

        merged_state = dict(conv.state or {})
        # Deterministically apply non-weakening multilingual safety hints
        if hints.allergens:
            existing_alg = {str(a).lower() for a in (merged_state.get("allergens") or [])}
            merged_state["allergens"] = sorted(existing_alg | set(hints.allergens))
        if hints.budget_inr is not None:
            cur_b = merged_state.get("budget_inr")
            merged_state["budget_inr"] = min(int(cur_b), hints.budget_inr) if cur_b else hints.budget_inr
        if hints.jain_only:
            merged_state["jain_only"] = True
            merged_state["diet"] = "jain"
        elif hints.diet == "veg" and merged_state.get("diet") not in ("jain",):
            merged_state["diet"] = "veg"
        if hints.spice_min is not None:
            merged_state["spice_min"] = hints.spice_min
        merged_state["preferred_language"] = preferred_language
        merged_state["detected_language"] = hints.detected_language
        if preferred_language != "auto" or hints.detected_language != "en":
            merged_state["language_instruction"] = localized_language_instruction(
                preferred_language, hints.detected_language
            )

        result_state = await compiled_graph.ainvoke(
            {
                "user_id": str(user.id),
                "profile": profile_dict,
                "conversation_id": str(conv.id),
                "conversation_status": conv.status,
                "user_message": clean_user_msg,
                "history": history,
                "state_data": merged_state,
                "pending_confirmation_token": conv.pending_confirmation_token,
                "pending_hv_challenge": conv.pending_hv_challenge,
                "events": [],
                "tool_trace": [],
            },
            config={"recursion_limit": max(40, self.settings.agent_max_iterations * 6 + 15)},
        )

        # Persist updated state & ephemeral tokens (cleared when consumed/invalidated)
        conv.status = result_state.get("new_status") or conv.status
        conv.state = _scrub_state_for_client(result_state.get("state_data") or conv.state)
        conv.pending_confirmation_token = result_state.get("pending_confirmation_token")
        conv.pending_hv_challenge = result_state.get("pending_hv_challenge")
        conv.updated_at = datetime.now(timezone.utc)

        latency_ms = round((time.monotonic() - start_time) * 1000, 2)
        metrics = {
            "latency_ms": latency_ms,
            "provider": result_state.get("usage_provider", llm_client.provider_name),
            "model": result_state.get("usage_model", llm_client.model_name),
            "input_tokens": result_state.get("usage_input_tokens"),
            "output_tokens": result_state.get("usage_output_tokens"),
            "total_tokens": result_state.get("usage_total_tokens"),
            "estimated_cost_usd": result_state.get("usage_cost_usd"),
            "tool_calls": result_state.get("turn_tool_calls", 0),
        }

        final_text = str(redact_value(result_state.get("final_response") or ""))
        tool_trace = redact_value(result_state.get("tool_trace") or [])
        self.db.add(
            ConversationMessage(
                conversation_id=conv.id,
                role="assistant",
                content=final_text,
                tool_trace=tool_trace,
                correlation_id=correlation_id,
                metrics=metrics,
            )
        )
        self.db.commit()

        for ev in result_state.get("events") or []:
            yield format_sse(ev["event"], ev["data"])

        yield format_sse(
            "done",
            {
                "conversation_id": str(conv.id),
                "correlation_id": correlation_id,
                "status": conv.status,
                "metrics": metrics,
            },
        )

    async def confirm_pending_order(
        self,
        *,
        user: User,
        bearer_token: str,
        conversation_id: UUID,
        confirmation_id: str,
        stage: str,
        decision: str,
        idempotency_key: str | None = None,
    ) -> dict:
        """Dedicated authenticated UI endpoint for explicit human confirmation."""
        conv = self._get_owned_conversation(user=user, conversation_id=conversation_id)
        sd = ConversationStateData.model_validate(conv.state or {})

        if decision == "decline":
            conv.pending_confirmation_token = None
            conv.pending_hv_challenge = None
            conv.status = "active"
            sd.pending_confirmation_id = None
            sd.pending_preview_expires_at = None
            sd.pending_preview_cart_version = None
            sd.pending_preview_total_paise = None
            sd.pending_preview_summary = None
            sd.pending_high_value_required = False
            sd.pending_normal_confirmed = False
            sd.pending_normal_confirmed_at = None
            conv.state = sd.model_dump()
            self.db.commit()
            return {"status": "declined", "conversation_status": conv.status}

        if not conv.pending_confirmation_token or conv.pending_confirmation_token != confirmation_id:
            raise ConflictError(
                "CONFIRMATION_INVALID",
                "Confirmation ID does not match this conversation's active preview.",
            )

        # Duplicate confirmation request protection
        if idempotency_key:
            existing = self.db.execute(
                select(ConversationMessage).where(
                    ConversationMessage.conversation_id == conv.id,
                    ConversationMessage.idempotency_key == idempotency_key,
                )
            ).scalar_one_or_none()
            if existing is not None:
                return {"status": "duplicate", "conversation_status": conv.status}

        if stage == "normal" and sd.pending_high_value_required:
            if conv.status != "awaiting_confirmation":
                raise ConflictError(
                    "INVALID_CONFIRMATION_STAGE",
                    "Conversation is not awaiting initial confirmation.",
                )
            sd.pending_normal_confirmed = True
            sd.pending_normal_confirmed_at = datetime.now(timezone.utc).isoformat()
            conv.state = sd.model_dump()
            conv.status = "awaiting_high_value_confirmation"
            self.db.add(
                ConversationMessage(
                    conversation_id=conv.id,
                    role="assistant",
                    content="Initial confirmation received. High-value order (> INR 2,000) requires a second explicit approval.",
                    idempotency_key=idempotency_key,
                )
            )
            self.db.commit()
            return {
                "status": "high_value_confirmation_required",
                "conversation_status": conv.status,
                "total_paise": sd.pending_preview_total_paise,
            }

        if stage == "high_value" and conv.status != "awaiting_high_value_confirmation":
            raise ConflictError(
                "HIGH_VALUE_CONFIRMATION_REQUIRED",
                "Complete initial order confirmation before approving the high-value step.",
            )
        if stage == "normal" and conv.status != "awaiting_confirmation":
            raise ConflictError(
                "INVALID_CONFIRMATION_STAGE",
                "Conversation is not awaiting normal confirmation.",
            )

        mcp_client = GenieMCPClient(
            mcp_url=self.settings.mcp_server_url,
            bearer_token=bearer_token,
            timeout_seconds=self.settings.agent_request_timeout,
        )
        call_args: dict = {"confirmation_id": conv.pending_confirmation_token}
        if stage == "high_value" and conv.pending_hv_challenge:
            call_args["high_value_challenge"] = conv.pending_hv_challenge

        try:
            res = await mcp_client.call_tool(
                name="place_order",
                arguments=call_args,
                allow_authorized_placement=True,
            )
        except MCPClientError as exc:
            raise ConflictError(exc.code, exc.message) from exc

        trace = sanitize_trace_entry(
            tool_name="place_order", arguments={"confirmation_id": "[REDACTED]"}, result=res
        )

        # Clear pending state regardless of outcome
        conv.pending_confirmation_token = None
        conv.pending_hv_challenge = None
        sd.pending_confirmation_id = None
        sd.pending_preview_expires_at = None
        sd.pending_preview_cart_version = None
        sd.pending_preview_total_paise = None
        sd.pending_preview_summary = None
        sd.pending_high_value_required = False
        sd.pending_normal_confirmed = False
        sd.pending_normal_confirmed_at = None

        if not res.ok:
            conv.status = "active"
            conv.state = sd.model_dump()
            self.db.commit()
            raise ConflictError(res.error_code or "ORDER_FAILED", res.error_message or "Order failed.")

        sd.last_order_id = str(res.data.get("id", ""))
        conv.status = "completed"
        conv.state = sd.model_dump()
        self.db.add(
            ConversationMessage(
                conversation_id=conv.id,
                role="assistant",
                content=f"Order {res.data.get('order_number')} placed successfully.",
                tool_trace=[trace],
                idempotency_key=idempotency_key,
            )
        )
        self.db.commit()
        return {
            "status": "placed",
            "conversation_status": conv.status,
            "order": res.data,
        }
