from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.agent.llm import GenieLLMClient
from app.agent.schemas import (
    ChatConfirmRequest,
    ChatStreamRequest,
    ConversationDetailResponse,
    ConversationSummaryResponse,
    CreateConversationRequest,
)
from app.agent.service import ChatService
from app.api.deps import bearer_scheme, get_client_ip, get_current_user
from app.core.config import Settings, get_settings
from app.core.errors import UnauthorizedError
from app.core.rate_limit import rate_limiter
from app.db.session import get_db
from app.models.user import User
from app.repositories.audit import AuditRepository

router = APIRouter(prefix="/api/chat", tags=["chat"])


def get_llm_client_override() -> GenieLLMClient | None:
    return None


def get_chat_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    llm_override: GenieLLMClient | None = Depends(get_llm_client_override),
) -> ChatService:
    return ChatService(
        db=db,
        settings=settings,
        audit=AuditRepository(db),
        llm_client=llm_override,
    )


def _extract_bearer(credentials: HTTPAuthorizationCredentials | None) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise UnauthorizedError("MISSING_TOKEN", "Authorization Bearer token required.")
    return credentials.credentials


@router.post(
    "/conversations",
    response_model=ConversationDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    payload: CreateConversationRequest,
    current_user: User = Depends(get_current_user),
    chat_service: ChatService = Depends(get_chat_service),
) -> ConversationDetailResponse:
    return chat_service.create_conversation(user=current_user, title=payload.title)


@router.get("/conversations", response_model=list[ConversationSummaryResponse])
def list_conversations(
    current_user: User = Depends(get_current_user),
    chat_service: ChatService = Depends(get_chat_service),
) -> list[ConversationSummaryResponse]:
    return chat_service.list_conversations(user=current_user)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation(
    conversation_id: UUID,
    current_user: User = Depends(get_current_user),
    chat_service: ChatService = Depends(get_chat_service),
) -> ConversationDetailResponse:
    return chat_service.get_conversation(user=current_user, conversation_id=conversation_id)


@router.delete(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def delete_conversation(
    conversation_id: UUID,
    current_user: User = Depends(get_current_user),
    chat_service: ChatService = Depends(get_chat_service),
) -> Response:
    chat_service.delete_conversation(user=current_user, conversation_id=conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/stream")
async def stream_chat(
    payload: ChatStreamRequest,
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    chat_service: ChatService = Depends(get_chat_service),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    ip = get_client_ip(request)
    rate_limiter.check(
        bucket="chat_stream",
        key=f"{current_user.id}:{ip or 'unknown'}",
        max_requests=settings.chat_rate_limit_per_minute,
        window_seconds=60,
    )
    bearer_token = _extract_bearer(credentials)
    generator = chat_service.stream_turn(
        user=current_user,
        bearer_token=bearer_token,
        conversation_id=payload.conversation_id,
        message=payload.message,
        idempotency_key=payload.idempotency_key,
        preferred_language=payload.preferred_language,
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/confirm")
async def confirm_chat_order(
    payload: ChatConfirmRequest,
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    chat_service: ChatService = Depends(get_chat_service),
    settings: Settings = Depends(get_settings),
) -> dict:
    ip = get_client_ip(request)
    rate_limiter.check(
        bucket="chat_confirm",
        key=f"{current_user.id}:{ip or 'unknown'}",
        max_requests=settings.chat_rate_limit_per_minute,
        window_seconds=60,
    )
    bearer_token = _extract_bearer(credentials)
    return await chat_service.confirm_pending_order(
        user=current_user,
        bearer_token=bearer_token,
        conversation_id=payload.conversation_id,
        confirmation_id=payload.confirmation_id,
        stage=payload.stage,
        decision=payload.decision,
        idempotency_key=payload.idempotency_key,
    )
