import time
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import func, select, text

from app.api.deps import DbSession, require_admin
from app.core.config import get_settings
from app.models import AIModel, AIProvider, Conversation, Device, Message, Project, UsageLog, User
from app.version import __version__

router = APIRouter(prefix="/admin", tags=["admin"])


def _check_redis() -> dict:
    import redis

    if not get_settings().redis_url:
        return {"status": "ok", "mode": "disabled (in-process limits)"}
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
    # Not part of "ok": the server works without a model, but the app should say so.
    models = db.scalar(
        select(func.count(AIModel.id))
        .join(AIProvider)
        .where(AIModel.enabled.is_(True), AIProvider.enabled.is_(True))
    )
    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ok" if ok else "degraded",
        "checks": checks,
        "ai": {"models_available": models or 0},
        "version": __version__,
        "environment": get_settings().environment,
    }


@router.get("/metrics", dependencies=[Depends(require_admin)])
def metrics(db: DbSession) -> dict:
    """Counts and last-24h AI usage, read from the database."""
    since = datetime.now(UTC) - timedelta(hours=24)
    usage = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(UsageLog.input_tokens), 0),
            func.coalesce(func.sum(UsageLog.output_tokens), 0),
            func.coalesce(func.sum(UsageLog.cost_usd), 0),
        ).where(UsageLog.created_at >= since)
    ).one()
    count = lambda m: db.scalar(select(func.count()).select_from(m))  # noqa: E731
    return {
        "users": count(User),
        "guest_users": db.scalar(
            select(func.count()).select_from(User).where(User.is_guest.is_(True))
        ),
        "devices": count(Device),
        "projects": count(Project),
        "conversations": count(Conversation),
        "messages": count(Message),
        "providers": [
            {"slug": p.slug, "enabled": p.enabled, "health": p.health}
            for p in db.scalars(select(AIProvider))
        ],
        "ai_last_24h": {
            "requests": usage[0],
            "input_tokens": usage[1],
            "output_tokens": usage[2],
            "cost_usd": str(usage[3]),
        },
    }
