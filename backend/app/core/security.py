from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from app.core.config import Settings
from app.core.errors import UnauthorizedError

_password_hasher = PasswordHash((Argon2Hasher(),))
JWT_ALGORITHM = "HS256"


def hash_password(plain_password: str) -> str:
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(plain_password, password_hash)
    except Exception:
        return False


def generate_opaque_token(prefix: str = "tok_", nbytes: int = 32) -> str:
    return f"{prefix}{secrets.token_urlsafe(nbytes)}"


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def create_access_token(
    *,
    settings: Settings,
    user_id: UUID | str,
    role: str,
    scopes: list[str],
    expires_minutes: int | None = None,
    now: datetime | None = None,
) -> str:
    issued_at = now.astimezone(timezone.utc) if now else datetime.now(timezone.utc)
    ttl_minutes = (
        expires_minutes
        if expires_minutes is not None
        else settings.access_token_expire_minutes
    )
    expires_at = issued_at + timedelta(minutes=ttl_minutes)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(issued_at.timestamp()),
        "nbf": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": secrets.token_hex(16),
        "typ": "access",
        "role": role,
        "scope": " ".join(scopes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def decode_access_token(
    *,
    token: str,
    settings: Settings,
    leeway_seconds: int = 0,
) -> dict[str, Any]:
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[JWT_ALGORITHM],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            leeway=leeway_seconds,
            options={
                "require": ["sub", "iss", "aud", "iat", "exp", "jti", "typ", "role"],
            },
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("TOKEN_EXPIRED", "Access token has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedError("TOKEN_INVALID", "Invalid access token.") from exc

    if claims.get("typ") != "access":
        raise UnauthorizedError("TOKEN_INVALID_TYPE", "Invalid token type.")

    try:
        UUID(str(claims["sub"]))
    except ValueError as exc:
        raise UnauthorizedError("TOKEN_INVALID_SUBJECT", "Invalid token subject.") from exc

    return claims
