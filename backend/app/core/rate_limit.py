from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from app.core.errors import RateLimitError


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window limiter for abuse protection."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def check(
        self,
        *,
        bucket: str,
        key: str,
        max_requests: int,
        window_seconds: int = 60,
    ) -> None:
        if max_requests <= 0:
            return
        now = time.monotonic()
        cutoff = now - window_seconds
        compound = (bucket, key)
        with self._lock:
            dq = self._buckets[compound]
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= max_requests:
                raise RateLimitError()
            dq.append(now)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


rate_limiter = SlidingWindowRateLimiter()
