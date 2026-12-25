from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import pytest

from app.core.security import JWT_ALGORITHM


def _unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid4().hex[:10]}@example.com"


def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"


def test_signup_and_login_flow(client):
    email = _unique_email("alice")
    signup_resp = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword!123",
            "full_name": "Alice Kumar",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": ["Peanut", "dairy", "peanut"],
            "budget": 450,
        },
    )
    assert signup_resp.status_code == 201
    data = signup_resp.json()
    assert data["token_type"] == "bearer"
    assert data["access_token"]
    assert data["refresh_token"]
    assert "password_hash" not in str(data)
    assert data["user"]["role"] == "user"
    assert data["user"]["profile"]["diet"] == "veg"
    assert data["user"]["profile"]["allergens"] == ["peanut", "dairy"]
    assert data["user"]["profile"]["budget_paise"] == 45000
    assert data["user"]["profile"]["budget_rupees"] == 450

    login_resp = client.post(
        "/api/auth/login",
        json={"email": email.upper(), "password": "StrongPassword!123"},
    )
    assert login_resp.status_code == 200
    assert login_resp.json()["user"]["email"] == email

    me_resp = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {login_resp.json()['access_token']}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["id"] == data["user"]["id"]


def test_duplicate_email_rejected(client):
    email = _unique_email("dup")
    payload = {
        "email": email,
        "password": "StrongPassword!123",
        "full_name": "First User",
    }
    first = client.post("/api/auth/signup", json=payload)
    assert first.status_code == 201
    second = client.post("/api/auth/signup", json=payload)
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "EMAIL_ALREADY_EXISTS"


def test_invalid_password_rejected(client):
    email = _unique_email("badpw")
    assert (
        client.post(
            "/api/auth/signup",
            json={"email": email, "password": "CorrectPassword!1", "full_name": "User"},
        ).status_code
        == 201
    )
    bad = client.post(
        "/api/auth/login",
        json={"email": email, "password": "WrongPassword!9"},
    )
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_refresh_token_rotation_and_replay_rejection(client):
    email = _unique_email("refresh")
    signup = client.post(
        "/api/auth/signup",
        json={"email": email, "password": "StrongPassword!123", "full_name": "Rotator"},
    )
    assert signup.status_code == 201
    rt1 = signup.json()["refresh_token"]

    refreshed = client.post("/api/auth/refresh", json={"refresh_token": rt1})
    assert refreshed.status_code == 200
    rt2 = refreshed.json()["refresh_token"]
    assert rt2 != rt1

    # Replaying revoked refresh token must fail
    replay = client.post("/api/auth/refresh", json={"refresh_token": rt1})
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "INVALID_REFRESH_TOKEN"


def test_unauthorized_access_and_invalid_jwts(client, test_settings):
    # Missing token
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/profile").status_code == 401

    # Garbage token
    assert (
        client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-jwt"}).status_code
        == 401
    )

    now = datetime.now(timezone.utc)
    base_claims = {
        "sub": str(uuid4()),
        "iss": test_settings.jwt_issuer,
        "aud": test_settings.jwt_audience,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=10)).timestamp()),
        "jti": uuid4().hex,
        "typ": "access",
        "role": "user",
    }

    # Expired token
    expired = jwt.encode(
        {
            **base_claims,
            "iat": int((now - timedelta(hours=2)).timestamp()),
            "nbf": int((now - timedelta(hours=2)).timestamp()),
            "exp": int((now - timedelta(hours=1)).timestamp()),
        },
        test_settings.jwt_secret,
        algorithm=JWT_ALGORITHM,
    )
    resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "TOKEN_EXPIRED"

    # Wrong signature
    wrong_sig = jwt.encode(base_claims, "completely-different-secret-key-0000000", algorithm=JWT_ALGORITHM)
    assert (
        client.get("/api/auth/me", headers={"Authorization": f"Bearer {wrong_sig}"}).status_code
        == 401
    )

    # Wrong issuer
    wrong_iss = jwt.encode(
        {**base_claims, "iss": "evil-issuer"}, test_settings.jwt_secret, algorithm=JWT_ALGORITHM
    )
    assert (
        client.get("/api/auth/me", headers={"Authorization": f"Bearer {wrong_iss}"}).status_code
        == 401
    )

    # Wrong audience
    wrong_aud = jwt.encode(
        {**base_claims, "aud": "wrong-audience"}, test_settings.jwt_secret, algorithm=JWT_ALGORITHM
    )
    assert (
        client.get("/api/auth/me", headers={"Authorization": f"Bearer {wrong_aud}"}).status_code
        == 401
    )

    # Invalid subject (non-UUID)
    bad_sub = jwt.encode(
        {**base_claims, "sub": "not-a-uuid"}, test_settings.jwt_secret, algorithm=JWT_ALGORITHM
    )
    assert (
        client.get("/api/auth/me", headers={"Authorization": f"Bearer {bad_sub}"}).status_code
        == 401
    )


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_all_four_dietary_profiles_supported(client, diet: str):
    email = _unique_email(diet)
    resp = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword!123",
            "full_name": f"{diet} User",
            "diet": diet,
            "city": "Chennai",
        },
    )
    assert resp.status_code == 201
    token = resp.json()["access_token"]
    prof = client.get("/api/profile", headers={"Authorization": f"Bearer {token}"})
    assert prof.status_code == 200
    assert prof.json()["diet"] == diet


def test_profile_update_and_cross_user_isolation(client):
    u1 = client.post(
        "/api/auth/signup",
        json={
            "email": _unique_email("u1"),
            "password": "StrongPassword!123",
            "full_name": "User One",
            "diet": "veg",
            "allergens": ["peanut"],
            "city": "Bengaluru",
            "budget": 300,
        },
    ).json()
    u2 = client.post(
        "/api/auth/signup",
        json={
            "email": _unique_email("u2"),
            "password": "StrongPassword!123",
            "full_name": "User Two",
            "diet": "nonveg",
            "allergens": [],
            "city": "Delhi",
            "budget": 900,
        },
    ).json()

    # Client-supplied user_id must be rejected by strict schema validation
    tamper = client.patch(
        "/api/profile",
        headers={"Authorization": f"Bearer {u1['access_token']}"},
        json={"user_id": u2["user"]["id"], "diet": "jain"},
    )
    assert tamper.status_code == 422

    # Valid update affects only authenticated user
    upd = client.patch(
        "/api/profile",
        headers={"Authorization": f"Bearer {u1['access_token']}"},
        json={"diet": "jain", "allergens": ["dairy", "gluten"], "budget": 550, "city": "Mumbai"},
    )
    assert upd.status_code == 200
    assert upd.json()["diet"] == "jain"
    assert upd.json()["budget_paise"] == 55000
    assert upd.json()["allergens"] == ["dairy", "gluten"]
    assert upd.json()["city"] == "Mumbai"

    # User 2 profile must remain completely isolated & unchanged
    u2_prof = client.get(
        "/api/profile",
        headers={"Authorization": f"Bearer {u2['access_token']}"},
    ).json()
    assert u2_prof["user_id"] == u2["user"]["id"]
    assert u2_prof["diet"] == "nonveg"
    assert u2_prof["city"] == "Delhi"
    assert u2_prof["budget_paise"] == 90000
