from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.deps import get_auth_service, get_client_ip
from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limiter
from app.schemas.eval import EvalTokenRequest, EvalTokenResponse
from app.services.auth import AuthService

router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.post("/token", response_model=EvalTokenResponse)
def create_eval_token(
    payload: EvalTokenRequest,
    request: Request,
    auth_service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
) -> EvalTokenResponse:
    ip = get_client_ip(request)
    rate_limiter.check(
        bucket="eval_token",
        key=ip or "unknown",
        max_requests=settings.eval_rate_limit_per_minute,
        window_seconds=60,
    )
    return auth_service.issue_eval_token(payload=payload, ip_address=ip)
