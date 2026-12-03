"""Small in-process sliding-window rate limiter.

Good enough for v1 on a single machine (fly.toml runs one). With several app
instances each keeps its own counts, so the effective limit multiplies; move this
to Redis or Postgres before scaling out.
"""

import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

from app import restaurant


class SlidingWindowLimiter:
    def __init__(
        self, limit: int, window_seconds: float, clock: Callable[[], float] = time.monotonic
    ):
        self.limit = limit
        self.window = window_seconds
        self.clock = clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _count(self, key: str, now: float) -> int:
        hits = self._hits.get(key)
        if not hits:
            return 0
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        if not hits:
            del self._hits[key]  # don't keep idle keys around forever
            return 0
        return len(hits)

    def would_allow(self, key: str) -> bool:
        with self._lock:
            return self._count(key, self.clock()) < self.limit

    def record(self, key: str) -> None:
        with self._lock:
            now = self.clock()
            self._count(key, now)
            self._hits[key].append(now)


@dataclass
class ReservationLimiters:
    per_phone: SlidingWindowLimiter = field(
        default_factory=lambda: SlidingWindowLimiter(*restaurant.RATE_LIMIT_PER_PHONE)
    )
    per_ip: SlidingWindowLimiter = field(
        default_factory=lambda: SlidingWindowLimiter(*restaurant.RATE_LIMIT_PER_IP)
    )

    def allow(self, phone: str, ip: str) -> bool:
        """Count one booking attempt against both keys, only if both have room."""
        if not (self.per_phone.would_allow(phone) and self.per_ip.would_allow(ip)):
            return False
        self.per_phone.record(phone)
        self.per_ip.record(ip)
        return True


@lru_cache
def get_reservation_limiters() -> ReservationLimiters:
    return ReservationLimiters()
