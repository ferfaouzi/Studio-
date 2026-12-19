"""Provider health and a simple circuit breaker stored in ai_providers.health."""

from datetime import UTC, datetime, timedelta

from app.models import AIProvider

FAILURE_THRESHOLD = 3
COOLDOWN = timedelta(seconds=60)


def _now() -> datetime:
    return datetime.now(UTC)


def record_success(p: AIProvider, latency_ms: float | None = None) -> None:
    h = dict(p.health or {})
    h.update(status="ok", consecutive_failures=0, last_ok_at=_now().isoformat())
    if latency_ms is not None:
        h["latency_ms"] = round(latency_ms, 1)
    p.health = h  # reassign so SQLAlchemy sees the JSON change


def record_failure(p: AIProvider, error_code: str) -> None:
    h = dict(p.health or {})
    n = int(h.get("consecutive_failures", 0)) + 1
    h.update(
        status="error" if n >= FAILURE_THRESHOLD else "degraded",
        consecutive_failures=n,
        last_error=error_code,
        last_failure_at=_now().isoformat(),
    )
    p.health = h


def circuit_open(p: AIProvider) -> bool:
    h = p.health or {}
    if int(h.get("consecutive_failures", 0)) < FAILURE_THRESHOLD:
        return False
    last = h.get("last_failure_at")
    return bool(last) and _now() - datetime.fromisoformat(last) < COOLDOWN
