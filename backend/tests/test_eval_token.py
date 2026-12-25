from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.rate_limit import rate_limiter
from app.db.session import get_db
from app.main import create_app


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_eval_token_contract_and_all_diets(client, diet: str):
    resp = client.post(
        "/api/eval/token",
        json={
            "diet": diet,
            "allergens": ["peanut"],
            "city": "Chennai",
            "budget": 500,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    # Exact evaluator contract: only {"token": "..."}
    assert set(body.keys()) == {"token"}
    token = body["token"]
    assert isinstance(token, str) and len(token) > 20

    # Token must work with authenticated endpoints and reflect exact profile
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    user = me.json()
    assert user["role"] == "eval"  # Never grants admin privileges
    assert user["profile"]["diet"] == diet
    assert user["profile"]["allergens"] == ["peanut"]
    assert user["profile"]["city"] == "Chennai"
    assert user["profile"]["budget_paise"] == 50000


def test_eval_token_creates_fresh_isolated_user_each_call(client):
    payload = {
        "diet": "veg",
        "allergens": ["dairy"],
        "city": "Mumbai",
        "budget": 350,
    }
    r1 = client.post("/api/eval/token", json=payload)
    r2 = client.post("/api/eval/token", json=payload)
    assert r1.status_code == 200
    assert r2.status_code == 200

    t1, t2 = r1.json()["token"], r2.json()["token"]
    assert t1 != t2

    u1 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {t1}"}).json()
    u2 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {t2}"}).json()
    assert u1["id"] != u2["id"]
    assert u1["email"] != u2["email"]

    # Mutating eval user 1 must not leak into eval user 2
    assert (
        client.patch(
            "/api/profile",
            headers={"Authorization": f"Bearer {t1}"},
            json={"diet": "jain", "city": "Delhi"},
        ).status_code
        == 200
    )
    u2_after = client.get("/api/profile", headers={"Authorization": f"Bearer {t2}"}).json()
    assert u2_after["diet"] == "veg"
    assert u2_after["city"] == "Mumbai"


def test_eval_token_disabled_when_flag_false(test_settings, migrated_engine):
    disabled_settings = test_settings.model_copy(
        update={"enable_eval_token_endpoint": False}
    )
    from sqlalchemy.orm import Session, sessionmaker

    session_local = sessionmaker(bind=migrated_engine, class_=Session)

    def _override_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app = create_app(disabled_settings)
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: disabled_settings

    with TestClient(app) as tc:
        resp = tc.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Pune", "budget": 400},
        )
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "EVAL_ENDPOINT_DISABLED"


def test_eval_token_rate_limit(test_settings, migrated_engine):
    rate_limiter.reset()
    limited_settings = test_settings.model_copy(update={"eval_rate_limit_per_minute": 3})
    from sqlalchemy.orm import Session, sessionmaker

    session_local = sessionmaker(bind=migrated_engine, class_=Session)

    def _override_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app = create_app(limited_settings)
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: limited_settings

    with TestClient(app) as tc:
        payload = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 300}
        assert tc.post("/api/eval/token", json=payload).status_code == 200
        assert tc.post("/api/eval/token", json=payload).status_code == 200
        assert tc.post("/api/eval/token", json=payload).status_code == 200
        blocked = tc.post("/api/eval/token", json=payload)
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "RATE_LIMITED"
    rate_limiter.reset()
