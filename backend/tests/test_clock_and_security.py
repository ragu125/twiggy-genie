from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.core.clock import FixedClock, IST, is_restaurant_orderable, is_within_open_hours
from app.core.config import DEFAULT_DEV_JWT_SECRET, Settings, normalize_database_url
from app.core.logging import REDACTED, redact_value


def test_normalize_database_url_for_neon_and_supabase():
    assert normalize_database_url("postgres://u:p@host/db?sslmode=require") == (
        "postgresql+psycopg://u:p@host/db?sslmode=require"
    )
    assert normalize_database_url("postgresql://u:p@host/db") == (
        "postgresql+psycopg://u:p@host/db"
    )
    assert normalize_database_url("sqlite:///tmp/test.db") == "sqlite:///tmp/test.db"


def test_production_rejects_default_jwt_secret():
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(
            _env_file=None,
            environment="production",
            jwt_secret=DEFAULT_DEV_JWT_SECRET,
            database_url="postgresql+psycopg://u:p@db.example.com:5432/twiggy",
            enforce_open_hours=True,
        )
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(
            _env_file=None,
            environment="production",
            jwt_secret="too-short",
            database_url="postgresql+psycopg://u:p@db.example.com:5432/twiggy",
            enforce_open_hours=True,
        )


def test_standard_and_overnight_open_hours_ist():
    # Standard 10:00-23:00
    assert is_within_open_hours("10:00-23:00", datetime(2026, 12, 24, 10, 0, tzinfo=IST)) is True
    assert is_within_open_hours("10:00-23:00", datetime(2026, 12, 24, 22, 59, tzinfo=IST)) is True
    assert is_within_open_hours("10:00-23:00", datetime(2026, 12, 24, 23, 0, tzinfo=IST)) is False
    assert is_within_open_hours("10:00-23:00", datetime(2026, 12, 24, 9, 59, tzinfo=IST)) is False

    # Overnight 18:00-02:00
    assert is_within_open_hours("18:00-02:00", datetime(2026, 12, 24, 17, 59, tzinfo=IST)) is False
    assert is_within_open_hours("18:00-02:00", datetime(2026, 12, 24, 18, 0, tzinfo=IST)) is True
    assert is_within_open_hours("18:00-02:00", datetime(2026, 12, 24, 23, 59, tzinfo=IST)) is True
    assert is_within_open_hours("18:00-02:00", datetime(2026, 12, 25, 0, 30, tzinfo=IST)) is True
    assert is_within_open_hours("18:00-02:00", datetime(2026, 12, 25, 1, 59, tzinfo=IST)) is True
    assert is_within_open_hours("18:00-02:00", datetime(2026, 12, 25, 2, 0, tzinfo=IST)) is False

    # UTC datetime properly converted to IST (+05:30): 12:30 UTC == 18:00 IST
    assert (
        is_within_open_hours("18:00-02:00", datetime(2026, 12, 24, 12, 30, tzinfo=timezone.utc))
        is True
    )


def test_is_open_false_always_rejected_even_without_hour_enforcement():
    midday = FixedClock(datetime(2026, 12, 24, 13, 0, tzinfo=IST))
    ok, reason = is_restaurant_orderable(
        is_open=False,
        open_hours="10:00-23:00",
        clock=midday,
        enforce_open_hours=False,
    )
    assert ok is False
    assert reason == "RESTAURANT_CLOSED"

    ok_open, reason_open = is_restaurant_orderable(
        is_open=True,
        open_hours="10:00-23:00",
        clock=FixedClock(datetime(2026, 12, 24, 3, 0, tzinfo=IST)),
        enforce_open_hours=True,
    )
    assert ok_open is False
    assert reason_open == "OUTSIDE_OPEN_HOURS"


def test_log_redaction_scrubs_secrets():
    sample = {
        "user": "alice@example.com",
        "password": "my-secret-password",
        "Authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.abc.def",
        "note": "Authorization header Bearer abc.def.ghi",
    }
    cleaned = redact_value(sample)
    assert cleaned["user"] == "alice@example.com"
    assert cleaned["password"] == REDACTED
    assert cleaned["Authorization"] == REDACTED
    assert "abc.def.ghi" not in cleaned["note"]
