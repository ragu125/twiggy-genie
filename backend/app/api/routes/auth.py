from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status

from app.api.deps import get_auth_service, get_client_ip, get_current_user
from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limiter
from app.models.user import User
from app.schemas.auth import (
    LoginRequest,
    RefreshRequest,
    SignupRequest,
    TokenResponse,
    UserResponse,
)
from app.services.auth import AuthService, user_to_response

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/signup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def signup(
    payload: SignupRequest,
    request: Request,
    auth_service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    ip = get_client_ip(request)
    rate_limiter.check(
        bucket="auth_signup",
        key=ip or "unknown",
        max_requests=settings.auth_rate_limit_per_minute,
        window_seconds=60,
    )
    return auth_service.signup(payload=payload, ip_address=ip)


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    auth_service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    ip = get_client_ip(request)
    rate_limiter.check(
        bucket="auth_login",
        key=ip or "unknown",
        max_requests=settings.auth_rate_limit_per_minute,
        window_seconds=60,
    )
    return auth_service.login(payload=payload, ip_address=ip)


@router.post("/refresh", response_model=TokenResponse)
def refresh_token(
    payload: RefreshRequest,
    request: Request,
    auth_service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    ip = get_client_ip(request)
    rate_limiter.check(
        bucket="auth_refresh",
        key=ip or "unknown",
        max_requests=settings.auth_rate_limit_per_minute,
        window_seconds=60,
    )
    return auth_service.refresh(payload=payload, ip_address=ip)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    payload: RefreshRequest | None = None,
    current_user: User = Depends(get_current_user),
    auth_service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
) -> None:
    ip = get_client_ip(request)
    rate_limiter.check(
        bucket="auth_logout",
        key=f"{current_user.id}:{ip or 'unknown'}",
        max_requests=settings.auth_rate_limit_per_minute,
        window_seconds=60,
    )
    auth_service.logout(
        user=current_user,
        refresh_token=payload.refresh_token if payload else None,
        ip_address=ip,
    )


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return user_to_response(current_user)
