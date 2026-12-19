"""Conversation persistence around the gateway. User input is saved before any AI call."""

import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai_gateway.router import Served
from app.ai_gateway.types import ChatMessage
from app.core.config import get_settings
from app.models import Conversation, Message, User
from app.models.enums import MessageRole
from app.services.ratelimit import RateLimiter


def owned_conversation(db: Session, user_id, conversation_id: uuid.UUID) -> Conversation:
    c = db.get(Conversation, conversation_id)
    if c is None or c.owner_id != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "conversation not found")
    return c


def get_or_create(db: Session, user: User, conversation_id, project_id, first_text: str):
    if conversation_id:
        return owned_conversation(db, user.id, conversation_id)
    title = " ".join(first_text.split())[:60] or "Nouvelle conversation"
    c = Conversation(owner_id=user.id, project_id=project_id, title=title)
    db.add(c)
    db.flush()
    return c


def _next_seq(db: Session, conversation_id) -> int:
    return (
        db.scalar(select(func.max(Message.seq)).where(Message.conversation_id == conversation_id))
        or 0
    ) + 1


def add_message(db: Session, conv: Conversation, role: MessageRole, content: str, **kw) -> Message:
    m = Message(
        conversation_id=conv.id, seq=_next_seq(db, conv.id), role=role, content=content, **kw
    )
    db.add(m)
    db.flush()
    conv.updated_at = m.created_at
    return m


def history(db: Session, conv: Conversation) -> list[ChatMessage]:
    n = get_settings().assistant_history_messages
    rows = db.scalars(
        select(Message)
        .where(
            Message.conversation_id == conv.id,
            Message.role.in_([MessageRole.user, MessageRole.assistant]),
        )
        .order_by(Message.seq.desc())
        .limit(n)
    ).all()
    msgs = [ChatMessage(role=m.role.value, content=m.content) for m in reversed(rows) if m.content]
    while msgs and msgs[0].role != "user":  # providers require a user turn first
        msgs.pop(0)
    return msgs


def enforce_limits(user: User, limiter: RateLimiter) -> bool:
    """Apply the per-minute rate limit. Returns local_only=True when the guest's daily cloud
    quota is spent, so the request can still be served by a local model."""
    s = get_settings()
    ok, retry = limiter.hit(f"assistant:{user.id}", s.rate_limit_per_minute, 60)
    if not ok:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "rate limit exceeded",
            headers={"Retry-After": str(retry)},
        )
    return user.is_guest and limiter.cloud_used_today(user.id) >= s.guest_daily_cloud_requests


def save_reply(
    db: Session,
    conv: Conversation,
    served: Served,
    parent: Message,
    *,
    text: str | None = None,
    interrupted: bool = False,
) -> Message:
    r = served.result if served else None
    meta = {"interrupted": interrupted}
    if served:
        meta |= {
            "provider": served.provider.slug,
            "served_model": r.model,
            "attempts": served.attempts,
            "latency_ms": served.latency_ms,
            "stop_reason": r.stop_reason,
        }
    return add_message(
        db,
        conv,
        MessageRole.assistant,
        text if text is not None else r.text,
        parent_id=parent.id,
        model_id=served.model.id if served else None,
        input_tokens=r.usage.input_tokens if r else None,
        output_tokens=r.usage.output_tokens if r else None,
        meta=meta,
    )
