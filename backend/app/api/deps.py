from __future__ import annotations

from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.clock import Clock, SystemClock
from app.core.config import Settings, get_settings
from app.core.errors import ForbiddenError, UnauthorizedError
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.user import User
from app.repositories.audit import AuditRepository
from app.repositories.users import UserRepository
from app.services.auth import AuthService
from app.services.cart import CartService
from app.services.catalog import CatalogService
from app.services.confirmation import ConfirmationService
from app.services.orders import OrderService
from app.services.profile import ProfileService

bearer_scheme = HTTPBearer(auto_error=False)


def get_client_ip(request: Request) -> str | None:
    if get_settings().trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def get_clock() -> Clock:
    return SystemClock()


def get_auth_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthService:
    return AuthService(UserRepository(db), AuditRepository(db), settings)


def get_profile_service(
    db: Session = Depends(get_db),
) -> ProfileService:
    return ProfileService(UserRepository(db), AuditRepository(db))


def get_catalog_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    clock: Clock = Depends(get_clock),
) -> CatalogService:
    return CatalogService(
        db=db,
        clock=clock,
        enforce_open_hours=settings.enforce_open_hours,
    )


def get_cart_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    clock: Clock = Depends(get_clock),
) -> CartService:
    return CartService(
        db=db,
        settings=settings,
        clock=clock,
        audit=AuditRepository(db),
    )


def get_confirmation_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    clock: Clock = Depends(get_clock),
) -> ConfirmationService:
    return ConfirmationService(
        db=db,
        settings=settings,
        clock=clock,
        audit=AuditRepository(db),
    )


def get_order_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    clock: Clock = Depends(get_clock),
) -> OrderService:
    return OrderService(
        db=db,
        settings=settings,
        clock=clock,
        audit=AuditRepository(db),
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise UnauthorizedError("MISSING_TOKEN", "Authorization Bearer token required.")

    claims = decode_access_token(token=credentials.credentials, settings=settings)
    user_id = UUID(str(claims["sub"]))
    user = UserRepository(db).get_by_id(user_id)
    if user is None:
        raise UnauthorizedError("USER_NOT_FOUND", "Authenticated user no longer exists.")
    if not user.is_active:
        raise ForbiddenError("USER_INACTIVE", "This account is inactive.")
    return user


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User | None:
    if credentials is None:
        return None
    return get_current_user(credentials=credentials, db=db, settings=settings)
