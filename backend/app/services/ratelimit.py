"""Fixed-window counters in Redis for per-user rate limits and daily guest quotas."""

from datetime import UTC, datetime
from functools import lru_cache

import redis

from app.core.config import get_settings


@lru_cache
def get_redis() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)


class RateLimiter:
    def __init__(self, r: redis.Redis | None = None):
        self.r = r or get_redis()

    def hit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Count one request. Returns (allowed, retry_after_seconds)."""
        k = f"rl:{key}"
        pipe = self.r.pipeline()
        pipe.incr(k)
        pipe.expire(k, window_seconds, nx=True)
        pipe.ttl(k)
        count, _, ttl = pipe.execute()
        return count <= limit, max(int(ttl), 1)

    @staticmethod
    def _day_key(user_id) -> str:
        return f"quota:cloud:{user_id}:{datetime.now(UTC):%Y%m%d}"

    def cloud_used_today_all(self) -> int:
        return self.cloud_used_today("all")

    def cloud_used_today(self, user_id) -> int:
        return int(self.r.get(self._day_key(user_id)) or 0)

    def add_cloud_use(self, user_id) -> None:
        pipe = self.r.pipeline()
        for k in (self._day_key(user_id), self._day_key("all")):
            pipe.incr(k)
            pipe.expire(k, 2 * 86400, nx=True)
        pipe.execute()
