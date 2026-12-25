from __future__ import annotations

import re
from datetime import datetime, time, timezone
from typing import Protocol
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
_HOURS_PATTERN = re.compile(r"^(\d{2}):(\d{2})-(\d{2}):(\d{2})$")


class Clock(Protocol):
    def now_utc(self) -> datetime: ...

    def now_ist(self) -> datetime: ...


class SystemClock:
    def now_utc(self) -> datetime:
        return datetime.now(timezone.utc)

    def now_ist(self) -> datetime:
        return datetime.now(IST)


class FixedClock:
    """Deterministic clock for automated tests (accepts aware datetime or naive IST)."""

    def __init__(self, instant: datetime) -> None:
        if instant.tzinfo is None:
            self._instant = instant.replace(tzinfo=IST)
        else:
            self._instant = instant

    def now_utc(self) -> datetime:
        return self._instant.astimezone(timezone.utc)

    def now_ist(self) -> datetime:
        return self._instant.astimezone(IST)


def parse_open_hours(open_hours: str) -> tuple[time, time]:
    match = _HOURS_PATTERN.match(open_hours.strip())
    if not match:
        raise ValueError(f"Invalid open_hours format: {open_hours!r}")
    sh, sm, eh, em = (int(group) for group in match.groups())
    return time(hour=sh, minute=sm), time(hour=eh, minute=em)


def is_within_open_hours(open_hours: str, now_dt: datetime) -> bool:
    """Evaluate HH:MM-HH:MM in Asia/Kolkata, supporting overnight windows like 18:00-02:00."""
    start_t, end_t = parse_open_hours(open_hours)
    if now_dt.tzinfo is None:
        ist_now = now_dt.replace(tzinfo=IST)
    else:
        ist_now = now_dt.astimezone(IST)
    current_t = ist_now.timetz().replace(tzinfo=None)

    if start_t == end_t:
        return True  # 24-hour window
    if start_t < end_t:
        return start_t <= current_t < end_t
    # Overnight window (e.g., 18:00-02:00)
    return current_t >= start_t or current_t < end_t


def is_restaurant_orderable(
    *,
    is_open: bool,
    open_hours: str,
    clock: Clock,
    enforce_open_hours: bool = True,
) -> tuple[bool, str | None]:
    """Always reject is_open=False regardless of enforce_open_hours."""
    if not is_open:
        return False, "RESTAURANT_CLOSED"
    if enforce_open_hours and not is_within_open_hours(open_hours, clock.now_ist()):
        return False, "OUTSIDE_OPEN_HOURS"
    return True, None
