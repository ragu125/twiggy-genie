from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.logging import redact_value
from app.core.rate_limit import rate_limiter


def test_production_requires_postgres_and_open_hours():
    strong_secret = "a" * 40
    with pytest.raises(ValidationError, match="PostgreSQL"):
        Settings(
            _env_file=None,
            environment="production",
            jwt_secret=strong_secret,
            database_url="sqlite:///./local.db",
            enforce_open_hours=True,
        )

    with pytest.raises(ValidationError, match="ENFORCE_OPEN_HOURS"):
        Settings(
            _env_file=None,
            environment="production",
            jwt_secret=strong_secret,
            database_url="postgresql+psycopg://u:p@db.example.com:5432/twiggy",
            enforce_open_hours=False,
        )

    valid = Settings(
        _env_file=None,
        environment="production",
        jwt_secret=strong_secret,
        database_url="postgresql+psycopg://u:p@db.example.com:5432/twiggy",
        enforce_open_hours=True,
    )
    assert valid.environment == "production"


def test_log_redaction_covers_confirmation_and_hv_tokens():
    sample = {
        "confirmation_id": "cfm_secret1234567890",
        "high_value_challenge": "hv_secret1234567890",
        "note": "leaky cfm_abcdefgh123456 and hv_ijklmnop123456 and rt_qrstuvwx123456",
        "auth": "Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig",
    }
    redacted = redact_value(sample)
    assert redacted["confirmation_id"] == "[REDACTED]"
    assert redacted["high_value_challenge"] == "[REDACTED]"
    assert "abcdefgh123456" not in redacted["note"]
    assert "ijklmnop123456" not in redacted["note"]
    assert "qrstuvwx123456" not in redacted["note"]
    assert "eyJhbGciOi" not in redacted["auth"]
    db_err = "ValueError: invalid syntax in 'postgresql+psycopg://owner:supersecret@db.example.com/db?sslmode=verify-full'"
    redacted_db = redact_value(db_err)
    assert "supersecret" not in redacted_db
    assert "owner:" not in redacted_db
    assert "postgresql+psycopg://[REDACTED]@db.example.com/db" in redacted_db


def test_refresh_token_replay_revokes_entire_family_and_logout_works(client):
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": "replay.family@example.com",
            "password": "StrongPassword!123",
            "full_name": "Replay Check",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": [],
        },
    )
    assert signup.status_code == 201
    t1 = signup.json()
    rt1 = t1["refresh_token"]

    # Rotate rt1 -> rt2
    r2 = client.post("/api/auth/refresh", json={"refresh_token": rt1})
    assert r2.status_code == 200
    t2 = r2.json()
    rt2 = t2["refresh_token"]

    # Replay revoked rt1 -> must reject AND revoke rt2!
    replay = client.post("/api/auth/refresh", json={"refresh_token": rt1})
    assert replay.status_code == 401
    after_replay = client.post("/api/auth/refresh", json={"refresh_token": rt2})
    assert after_replay.status_code == 401

    # Fresh login + explicit logout revokes refresh token
    login = client.post(
        "/api/auth/login",
        json={"email": "replay.family@example.com", "password": "StrongPassword!123"},
    )
    assert login.status_code == 200
    t3 = login.json()
    logout = client.post(
        "/api/auth/logout",
        headers={"Authorization": f"Bearer {t3['access_token']}"},
        json={"refresh_token": t3["refresh_token"]},
    )
    assert logout.status_code == 204
    after_logout = client.post("/api/auth/refresh", json={"refresh_token": t3["refresh_token"]})
    assert after_logout.status_code == 401


def test_health_live_ready_and_security_headers(client):
    live = client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"
    assert "default-src 'none'" in live.headers.get("content-security-policy", "")
    assert live.headers.get("x-content-type-options") == "nosniff"
    assert live.headers.get("x-frame-options") == "DENY"

    ready = client.get("/health/ready")
    assert ready.status_code == 200
    data = ready.json()
    assert data["status"] == "ready"
    assert data["restaurants"] == 120
    assert data["dishes"] == 3000


def test_like_wildcard_escaped_in_restaurant_search(client):
    # '%' must NOT match every restaurant literally
    res = client.get("/api/restaurants", params={"name": "%"})
    assert res.status_code == 200
    assert res.json()["total"] == 0


def test_spoofed_x_forwarded_for_ignored_when_untrusted(client):
    rate_limiter.reset()
    from starlette.requests import Request
    from app.api.deps import get_client_ip

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/health/live",
        "headers": [(b"x-forwarded-for", b"203.0.113.99")],
        "client": ("127.0.0.1", 50000),
    }
    req = Request(scope)
    assert get_client_ip(req) == "127.0.0.1"
    resp = client.get("/health/live", headers={"X-Forwarded-For": "203.0.113.99"})
    assert resp.status_code == 200
