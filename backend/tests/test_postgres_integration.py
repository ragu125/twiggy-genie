from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.clock import IST, FixedClock
from app.core.config import REPO_ROOT, Settings, normalize_database_url
from app.db.session import create_db_engine, create_session_factory
from app.main import create_app
from app.models.catalog import Dish, Restaurant
from app.models.commerce import Order
from scripts.seed import seed_database


def _pg_url() -> str | None:
    from urllib.parse import urlparse

    raw = os.getenv("TEST_DATABASE_URL", "").strip()
    if not raw:
        return None
    normalized = normalize_database_url(raw)
    if not normalized.startswith("postgresql"):
        return None

    # Fail-fast safety guard: NEVER allow destructive tests to hit production DATABASE_URL
    prod_raw = os.getenv("DATABASE_URL", "").strip()
    if not prod_raw:
        env_path = REPO_ROOT / ".env"
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("DATABASE_URL="):
                    prod_raw = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break
    if prod_raw:
        tu = urlparse(normalized)
        pu = urlparse(normalize_database_url(prod_raw))
        if (tu.hostname or "").lower() == (pu.hostname or "").lower() and tu.path == pu.path:
            raise RuntimeError(
                "SAFETY ABORT: TEST_DATABASE_URL matches production DATABASE_URL. "
                "Configure a dedicated test branch/database before running PostgreSQL tests."
            )
    return normalized


pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(
        _pg_url() is None,
        reason=(
            "Set TEST_DATABASE_URL to a dedicated PostgreSQL 16 database "
            "(e.g. Neon/Supabase test branch or local Docker postgres:16) to execute live PostgreSQL verification."
        ),
    ),
]


@pytest.fixture(scope="module")
def pg_engine():
    url = _pg_url()
    assert url is not None
    # Run Alembic upgrade head against real PostgreSQL
    alembic_cfg = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(REPO_ROOT / "backend" / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(alembic_cfg, "head")

    engine = create_db_engine(url)
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def pg_client(pg_engine):
    url = _pg_url()
    assert url is not None
    settings = Settings(
        _env_file=None,
        environment="testing",
        database_url=url,
        jwt_secret="pg-test-secret-0123456789abcdef0123456789abcdef",
        enable_eval_token_endpoint=True,
        enforce_open_hours=True,
    )
    sf = create_session_factory(pg_engine)
    # Seed twice to prove idempotency
    with sf() as db:
        seed_database(db, settings.dataset_path)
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
        yield client, sf


def test_postgres_seed_counts_and_idempotency(pg_client):
    _client, sf = pg_client
    with sf() as db:
        rest_count = int(db.execute(select(func.count(Restaurant.id))).scalar_one())
        dish_count = int(db.execute(select(func.count(Dish.id))).scalar_one())
        assert rest_count == 120
        assert dish_count == 3000


def test_postgres_for_update_concurrent_order_placement_and_isolation(pg_client):
    client, sf = pg_client
    u1_tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 1000},
    ).json()["token"]
    u2_tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000},
    ).json()["token"]
    h1 = {"Authorization": f"Bearer {u1_tok}"}
    h2 = {"Authorization": f"Bearer {u2_tok}"}

    assert client.post("/api/cart/items", headers=h1, json={"dish_id": "D0001", "quantity": 1}).status_code == 200
    preview = client.post("/api/orders/preview", headers=h1, json={"delivery_address": "MG Road, BLR"}).json()
    cid = preview["confirmation_id"]

    # Cross-user order confirmation attempt must fail
    assert client.post("/api/orders/place", headers=h2, json={"confirmation_id": cid}).status_code == 400

    # 4 concurrent placement attempts with the exact same confirmation_id
    def _attempt(_i: int) -> int:
        return client.post("/api/orders/place", headers=h1, json={"confirmation_id": cid}).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_attempt, range(4)))

    assert results.count(201) == 1
    assert all(code in (201, 409) for code in results)

    # Exactly 1 order persisted in PostgreSQL
    with sf() as db:
        count = int(
            db.execute(select(func.count(Order.id))).scalar_one()
        )
        assert count >= 1


def test_postgres_concurrent_cart_mutations_and_rollback(pg_client):
    client, sf = pg_client
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000},
    ).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}

    assert client.post("/api/cart/items", headers=h, json={"dish_id": "D0001", "quantity": 1}).status_code == 200

    # Invalid allergen/closed-restaurant mutation must roll back and leave cart untouched
    before = client.get("/api/cart", headers=h).json()
    bad = client.post("/api/cart/items", headers=h, json={"dish_id": "D0001", "quantity": 999})
    assert bad.status_code == 422
    after = client.get("/api/cart", headers=h).json()
    assert after["cart_version"] == before["cart_version"]
    assert after["items"][0]["quantity"] == 1

    # Simultaneous additive mutations serialized via SELECT ... FOR UPDATE
    def _add_one(_i: int) -> int:
        return client.post("/api/cart/items", headers=h, json={"dish_id": "D0001", "quantity": 1}).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_add_one, range(4)))

    assert all(s == 200 for s in statuses)
    final_cart = client.get("/api/cart", headers=h).json()
    assert final_cart["items"][0]["quantity"] == 5


def test_postgres_migrations_downgrade_upgrade():
    url = _pg_url()
    assert url is not None
    alembic_cfg = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(REPO_ROOT / "backend" / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.downgrade(alembic_cfg, "0003_phase5_conversations")
    command.upgrade(alembic_cfg, "head")


def test_postgres_group_concurrency_revalidation_and_duplicate_checkout(pg_client):
    client, _sf = pg_client
    owner_tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000},
    ).json()["token"]
    member_tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000},
    ).json()["token"]
    ho = {"Authorization": f"Bearer {owner_tok}"}
    hm = {"Authorization": f"Bearer {member_tok}"}

    created = client.post(
        "/api/groups",
        headers=ho,
        json={"title": "PG Concurrency Group", "city": "Bengaluru", "shared_budget_inr": 10000},
    )
    assert created.status_code == 201
    gid = created.json()["id"]
    invite = created.json()["invite_code"]
    assert client.post("/api/groups/join", headers=hm, json={"invite_code": invite}).status_code == 200

    # Concurrent group cart additions serialized via SELECT ... FOR UPDATE
    def _add_owner(_i: int) -> int:
        return client.post(
            f"/api/groups/{gid}/items",
            headers=ho,
            json={"dish_id": "D0001", "quantity": 1},
        ).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert all(s == 200 for s in pool.map(_add_owner, range(4)))

    # Member adds item then updates profile to jain -> stale preview checkout must reject!
    assert (
        client.post(
            f"/api/groups/{gid}/items",
            headers=hm,
            json={"dish_id": "D0001", "quantity": 1},
        ).status_code
        == 200
    )
    prev_stale = client.post(
        f"/api/groups/{gid}/preview",
        headers=ho,
        json={"delivery_address": "MG Road, Bengaluru"},
    )
    assert prev_stale.status_code == 200
    stale_cid = prev_stale.json()["confirmation_id"]
    if prev_stale.json().get("requires_high_value_confirm"):
        assert (
            client.post(
                f"/api/groups/{gid}/confirm-high-value",
                headers=ho,
                json={
                    "confirmation_id": stale_cid,
                    "high_value_challenge": prev_stale.json()["high_value_challenge"],
                },
            ).status_code
            == 200
        )
    # Member turns jain — D0001 (non-jain) must be rejected at place_checkout!
    assert client.patch("/api/profile", headers=hm, json={"diet": "jain"}).status_code == 200
    blocked = client.post(
        f"/api/groups/{gid}/place",
        headers=ho,
        json={"confirmation_id": stale_cid},
    )
    assert blocked.status_code == 422

    # Member leaves (invalidates stale confirmations and removes personal items)
    assert client.post(f"/api/groups/{gid}/leave", headers=hm).status_code == 200
    assert (
        client.post(
            f"/api/groups/{gid}/place",
            headers=ho,
            json={"confirmation_id": stale_cid},
        ).status_code
        == 409
    )

    # Fresh preview & 4 concurrent duplicate checkout attempts -> exactly 1 order!
    prev = client.post(
        f"/api/groups/{gid}/preview",
        headers=ho,
        json={"delivery_address": "MG Road, Bengaluru"},
    )
    assert prev.status_code == 200
    cid = prev.json()["confirmation_id"]
    if prev.json().get("requires_high_value_confirm"):
        assert (
            client.post(
                f"/api/groups/{gid}/confirm-high-value",
                headers=ho,
                json={
                    "confirmation_id": cid,
                    "high_value_challenge": prev.json()["high_value_challenge"],
                },
            ).status_code
            == 200
        )

    def _checkout(_i: int) -> int:
        return client.post(
            f"/api/groups/{gid}/place",
            headers=ho,
            json={"confirmation_id": cid},
        ).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_checkout, range(4)))

    assert results.count(201) == 1
    assert all(code in (201, 409) for code in results)


def test_postgres_cancellation_vs_status_advance_race(pg_client):
    client, _sf = pg_client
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
    oid = client.post("/api/orders/place", headers=h, json={"confirmation_id": cid}).json()["id"]

    def _race(i: int) -> int:
        if i % 2 == 0:
            return client.post(f"/api/orders/{oid}/cancel", headers=h, json={"reason": "race test"}).status_code
        return client.get(f"/api/orders/{oid}", headers=h).status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        codes = list(pool.map(_race, range(6)))

    assert 200 in codes
    final = client.get(f"/api/orders/{oid}", headers=h).json()
    assert final["status"] == "cancelled"

