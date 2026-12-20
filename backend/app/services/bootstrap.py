"""Startup configuration for cloud deployments, driven only by server-side secrets.

With STUDIO_BOOTSTRAP_ANTHROPIC_API_KEY set, an "anthropic" provider is created (or its key
updated), its models are discovered with a real API call, and only the allowed models are
enabled. Without the variable nothing happens. Failures are logged, never fatal: the API
must still start so the app can report "no model available" honestly.
"""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_gateway import discovery
from app.ai_gateway.errors import GatewayError
from app.ai_gateway.factory import build_adapter
from app.core.config import get_settings
from app.models import AIModel, AIProvider
from app.services import audit

log = logging.getLogger("studio.bootstrap")
SLUG = "anthropic"


def bootstrap_providers(db: Session, transport=None) -> dict:
    s = get_settings()
    if s.bootstrap_anthropic_api_key is None:
        return {"status": "skipped"}
    key = s.bootstrap_anthropic_api_key.get_secret_value().strip()
    if not key:
        return {"status": "skipped"}
    p = db.scalar(select(AIProvider).where(AIProvider.slug == SLUG))
    if p is None:
        p = AIProvider(
            slug=SLUG,
            display_name="Anthropic (Claude)",
            adapter="anthropic",
            is_local=False,
            priority=10,
        )
        db.add(p)
        action = "provider.bootstrap_create"
    else:
        action = "provider.bootstrap_update"
    p.api_key = key
    p.enabled = True
    db.flush()
    audit.record(db, action, target_type="provider", target_id=p.id)
    try:
        adapter = build_adapter(p, transport=transport)
        try:
            models = discovery.discover(db, p, adapter)
        finally:
            adapter.close()
    except GatewayError as exc:
        db.commit()  # keep the provider and its recorded health failure
        log.error("model discovery failed: %s (%s)", exc, exc.code)
        return {"status": "error", "error": exc.code}
    allowed = set(s.bootstrap_models)
    by_key = {m.model_key: m for m in models}
    for m in models:
        m.enabled = m.model_key in allowed
    chain = [k for k in s.bootstrap_models if k in by_key]
    for a, b in zip(chain, chain[1:], strict=False):  # fallback: next allowed model
        by_key[a].fallback_model_id = by_key[b].id
    db.commit()
    enabled = sorted(k for k, m in by_key.items() if m.enabled)
    log.info("bootstrap: %d models discovered, enabled: %s", len(models), enabled)
    return {"status": "ok", "discovered": len(models), "enabled": enabled}


def run_at_startup() -> None:
    from app.db.session import get_sessionmaker

    with get_sessionmaker()() as db:
        try:
            bootstrap_providers(db)
        except Exception:  # never prevent the API from starting
            log.exception("bootstrap failed")
            db.rollback()


__all__ = ["bootstrap_providers", "run_at_startup", "AIModel"]
