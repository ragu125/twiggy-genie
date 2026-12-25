from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.clock import FixedClock, IST
from app.models.catalog import Dish, Restaurant
from app.models.commerce import Order, OrderStatusHistory
from app.services.order_simulator import OrderSimulator
from app.services.pricing import compute_order_pricing


def _eval_headers(client, diet="veg", allergens=None, city="Bengaluru", budget=None):
    body = {"diet": diet, "allergens": allergens or [], "city": city}
    if budget is not None:
        body["budget"] = budget
    resp = client.post("/api/eval/token", json=body)
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def test_full_end_to_end_order_flow_and_security_checks(client):
    # 1. Create fresh eval user
    h1 = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=1000)
    h2 = _eval_headers(client, diet="veg", allergens=[], city="Bengaluru", budget=1000)

    # 2. Search safe restaurants and dishes
    rests = client.get("/api/restaurants", params={"city": "Bengaluru", "cuisine": "South Indian"}, headers=h1).json()
    assert rests["total"] >= 1
    assert any(r["id"] == "R001" for r in rests["items"])
    menu = client.get("/api/restaurants/R001/menu", headers=h1).json()
    assert any(d["id"] == "D0001" for d in menu["items"])

    # 3. Add eligible dish
    assert client.post("/api/cart/items", headers=h1, json={"dish_id": "D0001", "quantity": 1}).status_code == 200

    # 4. View cart
    cart = client.get("/api/cart", headers=h1).json()
    assert cart["pricing"]["subtotal_paise"] == 34300

    # 5. Preview order
    preview_resp = client.post(
        "/api/orders/preview",
        headers=h1,
        json={"delivery_address": "12 MG Road, Bengaluru"},
    )
    assert preview_resp.status_code == 200
    preview = preview_resp.json()
    cid = preview["confirmation_id"]
    assert cid.startswith("cfm_")
    assert preview["requires_high_value_confirm"] is False

    # 6. Verify placement fails without confirmation ID, fabricated ID, and cross-user theft
    assert client.post("/api/orders/place", headers=h1, json={}).json()["error"]["code"] == "CONFIRMATION_REQUIRED"
    assert client.post("/api/orders/place", headers=h1, json={"confirmation_id": "cfm_fake"}).json()["error"]["code"] == "CONFIRMATION_INVALID"
    assert client.post("/api/orders/place", headers=h2, json={"confirmation_id": cid}).json()["error"]["code"] == "CONFIRMATION_INVALID"

    # 7. Place order with valid confirmation ID
    placed = client.post("/api/orders/place", headers=h1, json={"confirmation_id": cid})
    assert placed.status_code == 201
    order = placed.json()
    assert order["status"] == "placed"
    assert order["delivery_address"] == "12 MG Road, Bengaluru"
    assert order["items"][0]["dish_id"] == "D0001"

    # 8. Verify replay fails
    replay = client.post("/api/orders/place", headers=h1, json={"confirmation_id": cid})
    assert replay.status_code == 409
    assert replay.json()["error"]["code"] == "CONFIRMATION_INVALID"

    # 9. Track order
    tracked = client.get(f"/api/orders/{order['id']}", headers=h1)
    assert tracked.status_code == 200
    assert tracked.json()["order_number"] == order["order_number"]

    # 10. Verify another user cannot access or cancel it
    assert client.get(f"/api/orders/{order['id']}", headers=h2).status_code == 404
    assert client.post(f"/api/orders/{order['id']}/cancel", headers=h2, json={}).status_code == 404


def test_confirmation_expiry_and_cart_address_profile_invalidation(client, test_clock):
    h = _eval_headers(client, diet="veg", allergens=[], city="Bengaluru", budget=2000)
    assert client.post("/api/cart/items", headers=h, json={"dish_id": "D0001", "quantity": 1}).status_code == 200

    # Expiry (>300s)
    p1 = client.post("/api/orders/preview", headers=h, json={"delivery_address": "Addr 1"}).json()
    test_clock.set(test_clock.now_ist() + timedelta(seconds=301))
    exp = client.post("/api/orders/place", headers=h, json={"confirmation_id": p1["confirmation_id"]})
    assert exp.status_code == 410
    assert exp.json()["error"]["code"] == "CONFIRMATION_EXPIRED"

    # Cart mutation after preview invalidates confirmation
    p2 = client.post("/api/orders/preview", headers=h, json={"delivery_address": "Addr 2"}).json()
    assert client.patch("/api/cart/items/D0001", headers=h, json={"quantity": 2}).status_code == 200
    stale = client.post("/api/orders/place", headers=h, json={"confirmation_id": p2["confirmation_id"]})
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "CART_CHANGED"

    # Profile change after preview invalidates confirmation
    p3 = client.post("/api/orders/preview", headers=h, json={"delivery_address": "Addr 3"}).json()
    assert client.patch("/api/profile", headers=h, json={"allergens": ["dairy"]}).status_code == 200
    prof_changed = client.post("/api/orders/place", headers=h, json={"confirmation_id": p3["confirmation_id"]})
    assert prof_changed.status_code == 409
    assert prof_changed.json()["error"]["code"] == "CART_CHANGED"

    # Address change via new preview invalidates prior preview
    p4 = client.post("/api/orders/preview", headers=h, json={"delivery_address": "Addr 4A"}).json()
    p5 = client.post("/api/orders/preview", headers=h, json={"delivery_address": "Addr 4B"}).json()
    assert client.post("/api/orders/place", headers=h, json={"confirmation_id": p4["confirmation_id"]}).json()["error"]["code"] == "CART_CHANGED"
    assert client.post("/api/orders/place", headers=h, json={"confirmation_id": p5["confirmation_id"]}).status_code == 201


def test_exactly_2000_vs_above_2000_high_value_confirmation(client, test_settings):
    # Boundary unit check: exactly INR 2,000.00 (200,000 paise) is NOT high-value;
    # 200,001 paise IS high-value.
    b_exact = compute_order_pricing(
        subtotal_paise=190476,
        distance_km=None,
        budget_paise=None,
        settings=test_settings,
    )
    assert b_exact.total_paise == 200000
    assert b_exact.requires_high_value_confirm is False

    b_above = compute_order_pricing(
        subtotal_paise=190477,
        distance_km=None,
        budget_paise=None,
        settings=test_settings,
    )
    assert b_above.total_paise == 200001
    assert b_above.requires_high_value_confirm is True

    # Full API flow: 7 x D0001 = 2,401 subtotal -> > INR 2,000
    h = _eval_headers(client, diet="veg", city="Bengaluru", budget=5000)
    assert client.post("/api/cart/items", headers=h, json={"dish_id": "D0001", "quantity": 7}).status_code == 200
    prev = client.post("/api/orders/preview", headers=h, json={"delivery_address": "Office, BLR"}).json()
    assert prev["requires_high_value_confirm"] is True
    assert prev["high_value_challenge"] and prev["high_value_challenge"].startswith("hv_")

    # Model-supplied boolean field must be rejected by strict schema
    bad_bool = client.post(
        "/api/orders/place",
        headers=h,
        json={"confirmation_id": prev["confirmation_id"], "high_value_confirmed": True},
    )
    assert bad_bool.status_code == 422

    # Placement without second-step high-value confirmation fails
    blocked = client.post("/api/orders/place", headers=h, json={"confirmation_id": prev["confirmation_id"]})
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"

    # Wrong challenge fails
    wrong_hv = client.post(
        "/api/orders/confirm-high-value",
        headers=h,
        json={"confirmation_id": prev["confirmation_id"], "high_value_challenge": "hv_wrong"},
    )
    assert wrong_hv.status_code == 400

    # Valid challenge unlocks placement
    ok_hv = client.post(
        "/api/orders/confirm-high-value",
        headers=h,
        json={
            "confirmation_id": prev["confirmation_id"],
            "high_value_challenge": prev["high_value_challenge"],
        },
    )
    assert ok_hv.status_code == 200
    assert ok_hv.json()["high_value_confirmed"] is True

    placed = client.post("/api/orders/place", headers=h, json={"confirmation_id": prev["confirmation_id"]})
    assert placed.status_code == 201


def test_restaurant_closes_between_preview_and_place(client, db_session):
    h = _eval_headers(client, diet="veg", city="Bengaluru", budget=1000)
    assert client.post("/api/cart/items", headers=h, json={"dish_id": "D0001", "quantity": 1}).status_code == 200
    prev = client.post("/api/orders/preview", headers=h, json={"delivery_address": "BLR"}).json()

    # Temporarily flip R001 closed
    r001 = db_session.get(Restaurant, "R001")
    assert r001 is not None
    r001.is_open = False
    db_session.commit()
    try:
        resp = client.post("/api/orders/place", headers=h, json={"confirmation_id": prev["confirmation_id"]})
        assert resp.status_code == 409
        assert resp.json()["error"]["code"] == "RESTAURANT_CLOSED"
    finally:
        r001.is_open = True
        db_session.commit()


def test_order_lifecycle_cancellation_and_simulator_restart_recovery(
    client, test_clock, db_session, test_settings
):
    h = _eval_headers(client, diet="veg", city="Bengaluru", budget=1000)
    assert client.post("/api/cart/items", headers=h, json={"dish_id": "D0001", "quantity": 1}).status_code == 200
    prev = client.post("/api/orders/preview", headers=h, json={"delivery_address": "BLR"}).json()
    order = client.post("/api/orders/place", headers=h, json={"confirmation_id": prev["confirmation_id"]}).json()
    oid = order["id"]
    base = test_clock.now_ist()

    # Advance through accepted -> preparing -> out_for_delivery -> delivered
    test_clock.set(base + timedelta(seconds=12))
    assert client.get(f"/api/orders/{oid}", headers=h).json()["status"] == "accepted"

    test_clock.set(base + timedelta(seconds=35))
    assert client.get(f"/api/orders/{oid}", headers=h).json()["status"] == "preparing"

    # Simulate restart recovery: fresh OrderSimulator jumps directly to delivered without dupes
    fresh_sim = OrderSimulator(settings=test_settings, clock=FixedClock(base + timedelta(seconds=200)))
    db_order = db_session.execute(select(Order).where(Order.order_number == order["order_number"])).scalar_one()
    assert fresh_sim.advance_order_if_due(db_session, db_order) is True
    assert fresh_sim.advance_order_if_due(db_session, db_order) is False  # Idempotent
    db_session.commit()
    assert db_order.status == "delivered"

    hist_count = int(
        db_session.execute(
            select(func.count(OrderStatusHistory.id)).where(OrderStatusHistory.order_id == db_order.id)
        ).scalar_one()
    )
    assert hist_count == 5  # placed, accepted, preparing, out_for_delivery, delivered

    # Delivered order cannot be cancelled
    cant_cancel = client.post(f"/api/orders/{oid}/cancel", headers=h, json={"reason": "Too late"})
    assert cant_cancel.status_code == 409
    assert cant_cancel.json()["error"]["code"] == "ORDER_NOT_CANCELLABLE"

    # New order cancelled while placed must NEVER advance afterward
    assert client.post("/api/cart/items", headers=h, json={"dish_id": "D0001", "quantity": 1}).status_code == 200
    prev2 = client.post("/api/orders/preview", headers=h, json={"delivery_address": "BLR"}).json()
    order2 = client.post("/api/orders/place", headers=h, json={"confirmation_id": prev2["confirmation_id"]}).json()
    cancelled = client.post(f"/api/orders/{order2['id']}/cancel", headers=h, json={"reason": "Changed mind"})
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    test_clock.set(test_clock.now_ist() + timedelta(seconds=500))
    after = client.get(f"/api/orders/{order2['id']}", headers=h).json()
    assert after["status"] == "cancelled"


def test_concurrent_duplicate_placement_sqlite(client):
    h = _eval_headers(client, diet="veg", city="Bengaluru", budget=1000)
    assert client.post("/api/cart/items", headers=h, json={"dish_id": "D0001", "quantity": 1}).status_code == 200
    prev = client.post("/api/orders/preview", headers=h, json={"delivery_address": "BLR"}).json()
    cid = prev["confirmation_id"]

    def _try_place(_):
        return client.post("/api/orders/place", headers=h, json={"confirmation_id": cid}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(_try_place, range(2)))

    assert statuses.count(201) == 1
    assert statuses.count(201) + statuses.count(409) == 2


@pytest.mark.postgres
def test_postgresql_for_update_concurrent_order_placement():
    """Execute SELECT ... FOR UPDATE concurrent placement test against TEST_DATABASE_URL."""
    import os
    from concurrent.futures import ThreadPoolExecutor

    from alembic import command
    from alembic.config import Config
    from fastapi.testclient import TestClient

    from app.core.clock import IST, FixedClock
    from app.core.config import REPO_ROOT, Settings, normalize_database_url
    from app.db.session import create_db_engine, create_session_factory
    from app.main import create_app
    from scripts.seed import seed_database

    raw_url = os.getenv("TEST_DATABASE_URL", "").strip()
    if not raw_url:
        pytest.skip(
            "Requires TEST_DATABASE_URL pointing to a live PostgreSQL 16 instance "
            "to verify SELECT ... FOR UPDATE row-locking semantics."
        )
    from urllib.parse import urlparse

    url = normalize_database_url(raw_url)
    # Fail-fast safety guard: NEVER allow tests to hit production DATABASE_URL
    prod_raw = os.getenv("DATABASE_URL", "").strip()
    if not prod_raw:
        env_path = REPO_ROOT / ".env"
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("DATABASE_URL="):
                    prod_raw = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break
    if prod_raw:
        tu = urlparse(url)
        pu = urlparse(normalize_database_url(prod_raw))
        if (tu.hostname or "").lower() == (pu.hostname or "").lower() and tu.path == pu.path:
            raise RuntimeError(
                "SAFETY ABORT: TEST_DATABASE_URL matches production DATABASE_URL."
            )
    alembic_cfg = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(REPO_ROOT / "backend" / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(alembic_cfg, "head")

    engine = create_db_engine(url)
    try:
        sf = create_session_factory(engine)
        settings = Settings(
            _env_file=None,
            environment="testing",
            database_url=url,
            jwt_secret="pg-test-secret-0123456789abcdef0123456789abcdef",
            enable_eval_token_endpoint=True,
            enforce_open_hours=True,
        )
        with sf() as db:
            seed_database(db, settings.dataset_path)
        clock = FixedClock(datetime(2026, 12, 25, 12, 0, tzinfo=IST))
        app = create_app(settings=settings, session_factory=sf, clock_provider=lambda: clock)

        from app.api.deps import get_clock
        from app.core.config import get_settings as _get_settings
        from app.db.session import get_db

        def _override_db():
            db = sf()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = _override_db
        app.dependency_overrides[_get_settings] = lambda: settings
        app.dependency_overrides[get_clock] = lambda: clock

        with TestClient(app) as client:
            tok = client.post(
                "/api/eval/token",
                json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000},
            ).json()["token"]
            h = {"Authorization": f"Bearer {tok}"}
            assert client.post("/api/cart/items", headers=h, json={"dish_id": "D0001", "quantity": 1}).status_code == 200
            cid = client.post(
                "/api/orders/preview",
                headers=h,
                json={"delivery_address": "MG Road, Bengaluru"},
            ).json()["confirmation_id"]

            def _try(_i: int) -> int:
                return client.post("/api/orders/place", headers=h, json={"confirmation_id": cid}).status_code

            with ThreadPoolExecutor(max_workers=4) as pool:
                codes = list(pool.map(_try, range(4)))
            assert codes.count(201) == 1
            assert all(c in (201, 409) for c in codes)
    finally:
        engine.dispose()
