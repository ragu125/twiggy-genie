from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session, sessionmaker
from starlette.responses import Response
from starlette.routing import Route

from app.api.routes import auth, cart, catalog, chat, context, eval as eval_routes, groups, health, orders, profile
from app.core.clock import Clock, SystemClock
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.db.session import get_session_factory
from app.mcp.auth import MCPRateLimitMiddleware, build_transport_security_settings
from app.mcp.server import create_mcp_server

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    session_factory: sessionmaker[Session] | None = None,
    clock_provider: Callable[[], Clock] | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)

    resolved_session_factory = session_factory or get_session_factory(cfg)
    resolved_clock_provider = clock_provider or (lambda: SystemClock())

    mcp_server = create_mcp_server(
        settings=cfg,
        session_factory=resolved_session_factory,
        clock_provider=resolved_clock_provider,
    )
    transport_security = build_transport_security_settings(cfg)
    mcp_starlette_app = mcp_server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        transport_security=transport_security,
    )
    protected_mcp_app = MCPRateLimitMiddleware(mcp_starlette_app, settings=cfg)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        logger.info("Starting %s v%s (%s)", cfg.app_name, cfg.app_version, cfg.environment)
        async with mcp_server.session_manager.run():
            yield
        logger.info("Shutting down %s", cfg.app_name)

    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        lifespan=lifespan,
        docs_url="/docs" if cfg.environment != "production" else None,
        redoc_url="/redoc" if cfg.environment != "production" else None,
    )
    app.state.mcp_server = mcp_server
    app.state.session_factory = resolved_session_factory
    app.state.clock_provider = resolved_clock_provider
    app.state.settings = cfg

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Accept",
            "X-Request-ID",
            "Mcp-Session-Id",
            "MCP-Protocol-Version",
            "Last-Event-ID",
        ],
        expose_headers=["Mcp-Session-Id"],
    )

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Cache-Control"] = "no-store"
        if request.url.path not in ("/docs", "/redoc", "/openapi.json"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
            )
        if cfg.environment == "production":
            response.headers["Strict-Transport-Security"] = (
                "max-age=63072000; includeSubDomains"
            )
        return response

    register_exception_handlers(app)

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(profile.router)
    app.include_router(eval_routes.router)
    app.include_router(catalog.router)
    app.include_router(cart.router)
    app.include_router(orders.router)
    app.include_router(chat.router)
    app.include_router(context.router)
    app.include_router(groups.router)

    # Exact /mcp Streamable HTTP endpoint (no redirect, no /mcp/mcp)
    app.router.routes.append(
        Route("/mcp", endpoint=protected_mcp_app, methods=["GET", "POST", "DELETE"])
    )

    return app


app = create_app()
