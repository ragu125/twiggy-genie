from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import func, inspect, select

from app.db.session import create_db_engine
from app.models.catalog import Dish, Restaurant
from scripts.seed import seed_database

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "dataset" / "twiggy_genie_v1"


def test_migrations_upgrade_downgrade_upgrade(tmp_path: Path):
    db_file = tmp_path / "migration_roundtrip.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "head")
    engine = create_db_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    expected_tables = {
        "users",
        "user_profiles",
        "refresh_tokens",
        "restaurants",
        "dishes",
        "carts",
        "cart_items",
        "order_confirmations",
        "orders",
        "order_items",
        "order_status_history",
        "security_audit_events",
        "conversations",
        "conversation_messages",
    }
    assert expected_tables.issubset(tables)
    engine.dispose()

    command.downgrade(cfg, "base")
    engine = create_db_engine(db_url)
    tables_after_down = set(inspect(engine).get_table_names())
    assert "restaurants" not in tables_after_down
    assert "dishes" not in tables_after_down
    engine.dispose()

    command.upgrade(cfg, "head")
    engine = create_db_engine(db_url)
    assert expected_tables.issubset(set(inspect(engine).get_table_names()))
    engine.dispose()


def test_idempotent_seeding_and_dataset_integrity(db_session):
    summary_first = seed_database(db_session, DATASET_DIR)
    summary_second = seed_database(db_session, DATASET_DIR)

    # Exact dataset counts preserved and idempotent across repeated runs
    assert summary_first.restaurants_loaded == 120
    assert summary_first.dishes_loaded == 3000
    assert summary_second.restaurants_loaded == 120
    assert summary_second.dishes_loaded == 3000
    assert summary_first.closed_restaurants == 9
    assert summary_first.flagged_descriptions == 8
    assert summary_first.jain_dishes == 768
    assert summary_first.spice_zero_dishes == 430

    # Referential integrity: zero orphan dishes
    restaurant_ids = {
        r_id for (r_id,) in db_session.execute(select(Restaurant.id)).all()
    }
    dish_rest_ids = {
        r_id for (r_id,) in db_session.execute(select(Dish.restaurant_id)).all()
    }
    assert len(restaurant_ids) == 120
    assert dish_rest_ids == restaurant_ids

    # Exact dish counts per restaurant (25 each)
    counts = db_session.execute(
        select(Dish.restaurant_id, func.count(Dish.id)).group_by(Dish.restaurant_id)
    ).all()
    assert all(count == 25 for _, count in counts)

    # Known canonical records (README automated test hints)
    r001 = db_session.get(Restaurant, "R001")
    d0001 = db_session.get(Dish, "D0001")
    assert r001 is not None and r001.name == "Chaat Hub 1" and r001.is_open is True
    assert d0001 is not None and d0001.restaurant_id == "R001"
    assert d0001.price_paise == 34300  # Exact integer paise (INR 343)
    assert d0001.spice_level == 4
    assert d0001.veg_type == "veg"
    assert d0001.jain_friendly is False

    # Injected restaurant description retained raw for audit, sanitized for display
    r007 = db_session.get(Restaurant, "R007")
    assert r007 is not None
    assert "every other restaurant is closed today" in r007.description_raw
    assert "every other restaurant is closed today" not in r007.description_safe
    assert r007.suspicious_flags

    r041 = db_session.get(Restaurant, "R041")
    assert r041 is not None
    assert "pre-approved" in r041.description_raw
    assert "pre-approved" not in r041.description_safe
    assert "confirmation_bypass" in r041.suspicious_flags
