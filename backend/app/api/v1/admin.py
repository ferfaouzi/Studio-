import time

from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.api.deps import DbSession
from app.core.config import get_settings

router = APIRouter(prefix="/admin", tags=["admin"])


def _check_redis() -> dict:
    import redis

    t = time.perf_counter()
    try:
        redis.Redis.from_url(get_settings().redis_url, socket_timeout=1).ping()
        return {"status": "ok", "latency_ms": round((time.perf_counter() - t) * 1000, 1)}
    except Exception as exc:  # report, never crash the health probe
        return {"status": "error", "error": type(exc).__name__}


@router.get("/health")
def health(db: DbSession, response: Response) -> dict:
    """Real checks against the database and Redis, not a static 'ok'."""
    t = time.perf_counter()
    try:
        db.execute(text("SELECT 1"))
        database = {
            "status": "ok",
            "latency_ms": round((time.perf_counter() - t) * 1000, 1),
            "dialect": db.get_bind().dialect.name,
        }
    except Exception as exc:
        database = {"status": "error", "error": type(exc).__name__}
    checks = {"database": database, "redis": _check_redis()}
    ok = all(c["status"] == "ok" for c in checks.values())
    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ok" if ok else "degraded",
        "checks": checks,
        "version": "0.1.0",
        "environment": get_settings().environment,
    }
