"""Model discovery: ask the provider which models it serves and what they support."""

import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_gateway import health
from app.ai_gateway.errors import GatewayError
from app.ai_gateway.types import ProviderAdapter
from app.models import AIModel, AIProvider, ProviderCapability


def discover(db: Session, provider: AIProvider, adapter: ProviderAdapter) -> list[AIModel]:
    t = time.perf_counter()
    try:
        infos = adapter.list_models()
    except GatewayError as exc:
        health.record_failure(provider, exc.code)
        raise
    health.record_success(provider, (time.perf_counter() - t) * 1000)

    existing = {
        m.model_key: m
        for m in db.scalars(select(AIModel).where(AIModel.provider_id == provider.id))
    }
    out = []
    for info in infos:
        m = existing.get(info.key)
        if m is None:
            m = AIModel(provider_id=provider.id, model_key=info.key, display_name=info.display_name)
            db.add(m)
        m.display_name = info.display_name
        m.context_window = info.context_window or m.context_window
        m.max_output_tokens = info.max_output_tokens or m.max_output_tokens
        db.flush()
        caps = {c.capability: c for c in m.capabilities}
        for cap in info.capabilities:
            row = caps.pop(cap, None) or ProviderCapability(model_id=m.id, capability=cap)
            row.verified = True  # declared by the provider's own model listing
            if row not in m.capabilities:
                m.capabilities.append(row)
        for stale in caps.values():  # no longer declared: stop advertising it
            stale.verified = False
        out.append(m)
    db.flush()
    return out


def check_health(provider: AIProvider, adapter: ProviderAdapter) -> dict:
    t = time.perf_counter()
    try:
        n = len(adapter.list_models())
    except GatewayError as exc:
        health.record_failure(provider, exc.code)
        return {"status": "error", "error": exc.code, "message": str(exc)}
    ms = (time.perf_counter() - t) * 1000
    health.record_success(provider, ms)
    return {"status": "ok", "latency_ms": round(ms, 1), "models": n}
