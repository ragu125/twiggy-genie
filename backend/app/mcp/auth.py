from __future__ import annotations

import logging
from contextvars import ContextVar
from urllib.parse import urlparse
from uuid import UUID

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy.orm import Session, sessionmaker
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import Settings
from app.core.errors import RateLimitError, UnauthorizedError
from app.core.rate_limit import rate_limiter
from app.core.security import decode_access_token
from app.repositories.users import UserRepository

logger = logging.getLogger(__name__)

# Optional explicit ContextVar override (useful for strict per-request isolation tracing)
_request_ip_var: ContextVar[str | None] = ContextVar("mcp_request_ip", default=None)


def get_current_mcp_ip() -> str | None:
    return _request_ip_var.get()


def get_authenticated_user_id() -> UUID:
    """Resolve authenticated user UUID strictly from the verified MCP AccessToken."""
    access_token = get_access_token()
    if access_token is None or not access_token.subject:
        raise UnauthorizedError("MISSING_TOKEN", "Authenticated MCP context required.")
    try:
        return UUID(str(access_token.subject))
    except ValueError as exc:
        raise UnauthorizedError("TOKEN_INVALID_SUBJECT", "Invalid token subject.") from exc


class TwiggyJwtTokenVerifier(TokenVerifier):
    """Official MCP SDK TokenVerifier reusing Twiggy's JWT validation & DB active-user check."""

    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            claims = decode_access_token(token=token, settings=self.settings)
        except UnauthorizedError:
            logger.info("Rejected invalid or expired MCP bearer token.")
            return None

        try:
            user_id = UUID(str(claims["sub"]))
        except ValueError:
            return None

        with self.session_factory() as db:
            user = UserRepository(db).get_by_id(user_id)
            if user is None or not user.is_active:
                logger.info("Rejected MCP bearer token for missing or inactive user.")
                return None

        scope_raw = str(claims.get("scope", "")).strip()
        scopes = [s for s in scope_raw.split() if s] if scope_raw else []
        exp_val = claims.get("exp")
        expires_at = int(exp_val) if isinstance(exp_val, (int, float)) else None

        # Never log or expose the raw bearer token in downstream tool responses.
        return AccessToken(
            token="[REDACTED]",
            client_id=str(user_id),
            scopes=scopes,
            expires_at=expires_at,
            resource=str(claims.get("aud", "")),
            subject=str(user_id),
            claims={
                "sub": str(user_id),
                "role": str(claims.get("role", "user")),
                "jti": str(claims.get("jti", "")),
            },
        )


def build_transport_security_settings(settings: Settings) -> TransportSecuritySettings:
    """Configure Host and Origin validation for Streamable HTTP /mcp."""
    allowed_origins: list[str] = list(settings.cors_origins)
    allowed_hosts: list[str] = [
        "127.0.0.1:*",
        "localhost:*",
        "[::1]:*",
        "127.0.0.1",
        "localhost",
    ]
    if settings.environment in ("development", "testing"):
        allowed_hosts.append("testserver")
        allowed_origins.extend(
            [
                "http://127.0.0.1:*",
                "http://localhost:*",
                "http://[::1]:*",
            ]
        )

    for origin in settings.cors_origins:
        parsed = urlparse(origin)
        if parsed.netloc and parsed.netloc not in allowed_hosts:
            allowed_hosts.append(parsed.netloc)

    if settings.mcp_allowed_hosts.strip():
        for host in settings.mcp_allowed_hosts.split(","):
            h = host.strip()
            if h and h not in allowed_hosts:
                allowed_hosts.append(h)

    # Deduplicate while preserving order
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=list(dict.fromkeys(allowed_hosts)),
        allowed_origins=list(dict.fromkeys(allowed_origins)),
    )


class MCPRateLimitMiddleware:
    """ASGI middleware enforcing per-IP sliding-window rate limits and binding client IP."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        client = scope.get("client")
        if self.settings.trust_proxy_headers and headers.get("x-forwarded-for"):
            ip = headers["x-forwarded-for"].split(",")[0].strip()
        else:
            ip = client[0] if client else "unknown"

        try:
            rate_limiter.check(
                bucket="mcp",
                key=ip,
                max_requests=self.settings.mcp_rate_limit_per_minute,
                window_seconds=60,
            )
        except RateLimitError as exc:
            resp = JSONResponse(
                status_code=429,
                content={
                    "error": {
                        "code": exc.code,
                        "message": exc.message,
                        "details": {},
                    }
                },
            )
            await resp(scope, receive, send)
            return

        token = _request_ip_var.set(ip)
        try:
            await self.app(scope, receive, send)
        finally:
            _request_ip_var.reset(token)
