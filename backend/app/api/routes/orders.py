from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import (
    get_client_ip,
    get_clock,
    get_confirmation_service,
    get_current_user,
    get_order_service,
)
from app.core.clock import Clock, SystemClock
from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limiter
from app.db.session import get_db, get_session_factory
from app.models.user import User
from app.schemas.orders import (
    CancelOrderRequest,
    ConfirmHighValueRequest,
    ConfirmHighValueResponse,
    OrderDetailResponse,
    OrderListResponse,
    PlaceOrderRequest,
    PreviewOrderRequest,
    PreviewOrderResponse,
)
from app.services.confirmation import ConfirmationService
from app.services.order_events import (
    stream_order_events,
    verify_order_ownership_and_snapshot,
)
from app.services.orders import OrderService

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("/preview", response_model=PreviewOrderResponse)
def preview_order(
    payload: PreviewOrderRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    confirmation_service: ConfirmationService = Depends(get_confirmation_service),
) -> PreviewOrderResponse:
    return confirmation_service.preview_order(
        user=current_user,
        delivery_address=payload.delivery_address,
        delivery_lat=payload.delivery_lat,
        delivery_lng=payload.delivery_lng,
        max_budget_inr=payload.max_budget,
        ip_address=get_client_ip(request),
    )


@router.post("/confirm-high-value", response_model=ConfirmHighValueResponse)
def confirm_high_value(
    payload: ConfirmHighValueRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    confirmation_service: ConfirmationService = Depends(get_confirmation_service),
) -> ConfirmHighValueResponse:
    return confirmation_service.confirm_high_value(
        user=current_user,
        confirmation_id=payload.confirmation_id,
        high_value_challenge=payload.high_value_challenge,
        ip_address=get_client_ip(request),
    )


@router.post("/place", response_model=OrderDetailResponse, status_code=status.HTTP_201_CREATED)
def place_order(
    payload: PlaceOrderRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    order_service: OrderService = Depends(get_order_service),
) -> OrderDetailResponse:
    return order_service.place_order(
        user=current_user,
        confirmation_id=payload.confirmation_id,
        ip_address=get_client_ip(request),
    )


@router.get("", response_model=OrderListResponse)
def list_orders(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    order_service: OrderService = Depends(get_order_service),
) -> OrderListResponse:
    return order_service.list_orders(
        user=current_user,
        limit=limit,
        offset=offset,
    )


@router.get("/{order_id}", response_model=OrderDetailResponse)
def get_order(
    order_id: UUID,
    current_user: User = Depends(get_current_user),
    order_service: OrderService = Depends(get_order_service),
) -> OrderDetailResponse:
    return order_service.get_order(user=current_user, order_id=order_id)


@router.get("/{order_id}/events")
async def order_events_stream(
    order_id: UUID,
    request: Request,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    clock: Clock = Depends(get_clock),
) -> StreamingResponse:
    ip = get_client_ip(request)
    rate_limiter.check(
        bucket="order_events",
        key=f"{current_user.id}:{ip or 'unknown'}",
        max_requests=settings.sse_rate_limit_per_minute,
        window_seconds=60,
    )
    # Fail fast with 404 before opening the SSE stream if missing or owned by another user
    verify_order_ownership_and_snapshot(
        db=db,
        order_id=order_id,
        user=current_user,
        settings=settings,
        clock=clock,
    )
    # Resolve runtime session factory / clock provider from app.state for test isolation
    sf = getattr(request.app.state, "session_factory", None) or get_session_factory(settings)
    clk_provider = getattr(request.app.state, "clock_provider", None) or (lambda: SystemClock())
    cfg = getattr(request.app.state, "settings", None) or settings

    generator = stream_order_events(
        request=request,
        order_id=order_id,
        user_id=current_user.id,
        last_event_id=last_event_id,
        session_factory=sf,
        settings=cfg,
        clock_provider=clk_provider,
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


@router.post("/{order_id}/cancel", response_model=OrderDetailResponse)
def cancel_order(
    order_id: UUID,
    payload: CancelOrderRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    order_service: OrderService = Depends(get_order_service),
) -> OrderDetailResponse:
    return order_service.cancel_order(
        user=current_user,
        order_id=order_id,
        reason=payload.reason,
        ip_address=get_client_ip(request),
    )
