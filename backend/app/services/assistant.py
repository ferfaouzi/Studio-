"""Conversation persistence around the gateway. User input is saved before any AI call."""

import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai_gateway.router import Served
from app.ai_gateway.types import ChatMessage, ImagePart
from app.core.config import get_settings
from app.models import Conversation, File, Memory, Message, User
from app.models.enums import Capability, MemoryScope, MessageRole
from app.services import files as filesvc
from app.services import language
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


def attachment_files(db: Session, user_id, file_ids: list[uuid.UUID]) -> list[File]:
    if len(file_ids) > get_settings().max_attachments_per_message:
        raise HTTPException(422, "too many attachments")
    out = []
    for fid in dict.fromkeys(file_ids):
        f = db.get(File, fid)
        if f is None or f.owner_id != user_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"file {fid} not found")
        if f.mime_type not in filesvc.IMAGE_TYPES | {filesvc.PDF} | filesvc.TEXT_TYPES:
            raise HTTPException(422, f"file {fid} cannot be attached")
        out.append(f)
    return out


def attachment_meta(files: list[File]) -> list[dict]:
    return [
        {
            "file_id": str(f.id),
            "name": f.path.rsplit("/", 1)[-1],
            "mime": f.mime_type,
            "size": f.size_bytes,
        }
        for f in files
    ]


def active_messages(db: Session, conv: Conversation) -> list[Message]:
    return list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conv.id, Message.is_active.is_(True))
            .order_by(Message.seq)
        )
    )


def _to_chat(db: Session, m: Message) -> ChatMessage:
    if m.role != MessageRole.user or not m.attachments:
        return ChatMessage(role=m.role.value, content=m.content)
    files = [f for a in m.attachments if (f := db.get(File, uuid.UUID(a["file_id"])))]
    parts, inline = filesvc.to_parts(files)
    text = f"{inline}\n\n{m.content}" if inline else m.content
    return ChatMessage(role="user", content=text, parts=parts)


def history(db: Session, conv: Conversation) -> tuple[list[ChatMessage], int]:
    """Active turns, newest first until the token budget or message cap is reached.
    Returns (messages, number of older turns left out)."""
    s = get_settings()
    rows = [
        m
        for m in active_messages(db, conv)
        if m.role in (MessageRole.user, MessageRole.assistant) and (m.content or m.attachments)
    ]
    budget = s.assistant_context_tokens
    picked: list[ChatMessage] = []
    for m in reversed(rows):
        if len(picked) >= s.assistant_history_messages:
            break
        cm = _to_chat(db, m)
        cost = filesvc.estimate_tokens(cm.content, cm.parts)
        if picked and cost > budget:
            break
        budget -= cost
        picked.append(cm)
    msgs = list(reversed(picked))
    while msgs and msgs[0].role != "user":  # providers require a user turn first
        msgs.pop(0)
    while msgs and msgs[-1].role != "user":  # a regenerate ends on the user's turn
        msgs.pop()
    return msgs, len(rows) - len(picked)


def required_capabilities(msgs: list[ChatMessage]) -> frozenset[Capability]:
    if any(isinstance(p, ImagePart) for m in msgs for p in m.parts):
        return frozenset({Capability.vision})
    return frozenset()


def memories_for(db: Session, user: User, conv: Conversation) -> list[Memory]:
    cond = Memory.scope == MemoryScope.user
    if conv.project_id:
        cond = cond | (
            (Memory.scope == MemoryScope.project) & (Memory.project_id == conv.project_id)
        )
    return list(
        db.scalars(
            select(Memory)
            .where(Memory.owner_id == user.id, Memory.enabled.is_(True), cond)
            .order_by(Memory.created_at)
            .limit(100)
        )
    )


def system_prompt(db: Session, user: User, conv: Conversation, latest_text: str) -> str:
    lang = language.detect(latest_text) or conv.language
    if lang:
        conv.language = lang
    out = [get_settings().assistant_system_prompt]
    if lang:
        out.append(f"The user's latest message is in {language.NAMES[lang]}; reply in it.")
    mems = memories_for(db, user, conv)
    if mems:
        lines = "\n".join(f"- {m.content}" for m in mems)
        out.append(
            "Facts the user asked you to remember (the user can view and delete them):\n" + lines
        )
    return "\n\n".join(out)


def deactivate_after(db: Session, conv: Conversation, seq: int, *, inclusive: bool) -> int:
    n = 0
    for m in active_messages(db, conv):
        if m.seq > seq or (inclusive and m.seq == seq):
            m.is_active = False
            n += 1
    return n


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
    if s.global_daily_cloud_requests and (
        limiter.cloud_used_today_all() >= s.global_daily_cloud_requests
    ):
        return True  # server-wide budget spent: local models only
    return user.is_guest and limiter.cloud_used_today(user.id) >= s.guest_daily_cloud_requests


def save_reply(
    db: Session,
    conv: Conversation,
    served: Served,
    parent: Message,
    *,
    text: str | None = None,
    interrupted: bool = False,
    context_dropped: int = 0,
) -> Message:
    r = served.result if served else None
    meta = {"interrupted": interrupted, "context_dropped": context_dropped}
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
