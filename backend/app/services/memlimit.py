"""In-process stand-in for the Redis rate limiter, for single-machine deployments
without Redis. Same interface and semantics (fixed windows, daily guest quota)."""

import threading
import time
from datetime import UTC, datetime


class MemoryRateLimiter:
    _lock = threading.Lock()
    _counts: dict[str, tuple[int, float]] = {}  # key -> (count, expires_at)

    def _incr(self, key: str, ttl: int) -> tuple[int, float]:
        now = time.monotonic()
        with self._lock:
            if len(self._counts) > 50_000:  # drop expired keys now and then
                for k in [k for k, (_, e) in self._counts.items() if e <= now]:
                    del self._counts[k]
            count, exp = self._counts.get(key, (0, now + ttl))
            if exp <= now:
                count, exp = 0, now + ttl
            self._counts[key] = (count + 1, exp)
            return count + 1, exp

    def hit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        count, exp = self._incr(f"rl:{key}", window_seconds)
        return count <= limit, max(int(exp - time.monotonic()), 1)

    @staticmethod
    def _day_key(user_id) -> str:
        return f"quota:cloud:{user_id}:{datetime.now(UTC):%Y%m%d}"

    def cloud_used_today_all(self) -> int:
        return self.cloud_used_today("all")

    def cloud_used_today(self, user_id) -> int:
        with self._lock:
            count, exp = self._counts.get(self._day_key(user_id), (0, 0.0))
            return count if exp > time.monotonic() else 0

    def add_cloud_use(self, user_id) -> None:
        self._incr(self._day_key(user_id), 2 * 86400)
        self._incr(self._day_key("all"), 2 * 86400)
