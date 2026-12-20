import json
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.ai_gateway.errors import GatewayError
from app.ai_gateway.router import Gateway, Served
from app.ai_gateway.types import TextDelta
from app.api.deps import CurrentPrincipal, DbSession
from app.api.v1.gateway_dep import TransportFactory
from app.api.v1.schemas import Page
from app.core.config import get_settings
from app.db.session import get_session_factory
from app.models import Conversation, Message, Project, User
from app.models.enums import MessageRole
from app.services import assistant as svc
from app.services.memlimit import MemoryRateLimiter
from app.services.ratelimit import RateLimiter

router = APIRouter(prefix="/assistant", tags=["assistant"])


def get_limiter() -> RateLimiter:
    if not get_settings().redis_url:
        return MemoryRateLimiter()  # type: ignore[return-value]  # same interface
    return RateLimiter()


def get_gateway_factory(tf: TransportFactory) -> Callable[[Session], Gateway]:
    return lambda db: Gateway(db, transport_factory=tf)


Limiter = Annotated[RateLimiter, Depends(get_limiter)]
GatewayFactory = Annotated[Callable[[Session], Gateway], Depends(get_gateway_factory)]


class GenOptions(BaseModel):
    model_id: uuid.UUID | None = None
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None


class ChatIn(GenOptions):
    message: str = Field(default="", max_length=200_000)
    conversation_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    attachments: list[uuid.UUID] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _not_empty(self):
        if not self.message.strip() and not self.attachments:
            raise ValueError("message or attachments required")
        return self


class EditIn(GenOptions):
    message: str = Field(min_length=1, max_length=200_000)


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    seq: int
    role: MessageRole
    content: str
    model_id: uuid.UUID | None
    input_tokens: int | None
    output_tokens: int | None
    attachments: list
    parent_id: uuid.UUID | None
    is_active: bool
    meta: dict
    created_at: datetime


class ChatOut(BaseModel):
    conversation_id: uuid.UUID
    user_message: MessageOut
    reply: MessageOut


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    title: str
    project_id: uuid.UUID | None
    language: str | None
    is_archived: bool
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class ConversationIn(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    project_id: uuid.UUID | None = None


class ConversationPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    is_archived: bool | None = None
    project_id: uuid.UUID | None = None


class SearchHit(BaseModel):
    conversation_id: uuid.UUID
    conversation_title: str
    message_id: uuid.UUID
    role: MessageRole
    snippet: str
    created_at: datetime


def _check_project(db, user_id, project_id):
    if project_id is None:
        return
    p = db.get(Project, project_id)
    if p is None or p.owner_id != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")


def _gateway_http_error(exc: GatewayError) -> HTTPException:
    return HTTPException(exc.http_status, {"code": exc.code, "message": str(exc)})


# -- conversations ----------------------------------------------------------------
@router.get("/conversations", response_model=Page[ConversationOut])
def list_conversations(
    db: DbSession,
    p: CurrentPrincipal,
    q: str | None = Query(None, max_length=200),
    project_id: uuid.UUID | None = None,
    archived: bool = False,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    stmt = select(Conversation).where(
        Conversation.owner_id == p.user.id, Conversation.is_archived.is_(archived)
    )
    if project_id:
        stmt = stmt.where(Conversation.project_id == project_id)
    if q:  # search titles and message contents
        like = f"%{q}%"
        hit = select(Message.conversation_id).where(Message.content.ilike(like))
        stmt = stmt.where(or_(Conversation.title.ilike(like), Conversation.id.in_(hit)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(
        stmt.order_by(Conversation.updated_at.desc()).limit(limit).offset(offset)
    ).all()
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.post("/conversations", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
def create_conversation(body: ConversationIn, db: DbSession, p: CurrentPrincipal):
    _check_project(db, p.user.id, body.project_id)
    c = Conversation(
        owner_id=p.user.id, project_id=body.project_id, title=body.title or "Nouvelle conversation"
    )
    db.add(c)
    db.flush()
    return c


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: uuid.UUID, db: DbSession, p: CurrentPrincipal, include_inactive: bool = False
):
    c = svc.owned_conversation(db, p.user.id, conversation_id)
    msgs = c.messages if include_inactive else svc.active_messages(db, c)
    base = ConversationOut.model_validate(c).model_dump()
    return ConversationDetail(**base, messages=[MessageOut.model_validate(m) for m in msgs])


@router.patch("/conversations/{conversation_id}", response_model=ConversationOut)
def update_conversation(
    conversation_id: uuid.UUID, body: ConversationPatch, db: DbSession, p: CurrentPrincipal
):
    c = svc.owned_conversation(db, p.user.id, conversation_id)
    data = body.model_dump(exclude_unset=True)
    if "project_id" in data:
        _check_project(db, p.user.id, data["project_id"])
    for k, v in data.items():
        setattr(c, k, v)
    db.flush()
    return c


@router.get("/conversations/{conversation_id}/export")
def export_conversation(
    conversation_id: uuid.UUID,
    db: DbSession,
    p: CurrentPrincipal,
    format: Literal["md", "json"] = "md",
):
    c = svc.owned_conversation(db, p.user.id, conversation_id)
    msgs = svc.active_messages(db, c)
    safe = "".join(ch if ch.isalnum() else "_" for ch in c.title)[:50] or "conversation"
    if format == "json":
        body = json.dumps(
            {
                "id": str(c.id),
                "title": c.title,
                "exported_at": datetime.now(UTC).isoformat(),
                "messages": [
                    {
                        "role": m.role.value,
                        "content": m.content,
                        "attachments": m.attachments,
                        "created_at": m.created_at.isoformat(),
                    }
                    for m in msgs
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
        media, ext = "application/json", "json"
    else:
        label = {MessageRole.user: "Vous", MessageRole.assistant: "Assistant"}
        out = [f"# {c.title}", ""]
        for m in msgs:
            if m.role not in label:
                continue
            out.append(f"## {label[m.role]} · {m.created_at:%Y-%m-%d %H:%M}")
            out += [f"- pièce jointe : {a['name']}" for a in m.attachments]
            out += [m.content, ""]
        body, media, ext = "\n".join(out), "text/markdown; charset=utf-8", "md"
    return Response(
        body.encode(),
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{safe}.{ext}"'},
    )


@router.get("/search", response_model=Page[SearchHit])
def search_messages(
    db: DbSession,
    p: CurrentPrincipal,
    q: str = Query(min_length=2, max_length=200),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    """Full-text search across the caller's own messages (case-insensitive)."""
    esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    stmt = (
        select(Message, Conversation.title)
        .join(Conversation)
        .where(
            Conversation.owner_id == p.user.id,
            Message.is_active.is_(True),
            Message.content.ilike(f"%{esc}%", escape="\\"),
        )
    )
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.execute(stmt.order_by(Message.created_at.desc()).limit(limit).offset(offset)).all()
    items = []
    for m, title in rows:
        i = m.content.lower().find(q.lower())
        a = max(0, i - 60)
        snip = (
            ("…" if a else "")
            + m.content[a : i + len(q) + 60]
            + "…" * (i + len(q) + 60 < len(m.content))
        )
        items.append(
            SearchHit(
                conversation_id=m.conversation_id,
                conversation_title=title,
                message_id=m.id,
                role=m.role,
                snippet=snip,
                created_at=m.created_at,
            )
        )
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: uuid.UUID, db: DbSession, p: CurrentPrincipal):
    db.delete(svc.owned_conversation(db, p.user.id, conversation_id))


# -- chat -------------------------------------------------------------------------
def _start_turn(db, p, body: ChatIn):
    _check_project(db, p.user.id, body.project_id)
    files = svc.attachment_files(db, p.user.id, body.attachments)
    first = body.message or (files[0].path.rsplit("/", 1)[-1] if files else "")
    conv = svc.get_or_create(db, p.user, body.conversation_id, body.project_id, first)
    user_msg = svc.add_message(
        db, conv, MessageRole.user, body.message, attachments=svc.attachment_meta(files)
    )
    db.commit()  # the user's input survives a provider failure
    return conv, user_msg


@router.post("/chat", response_model=ChatOut)
def chat(
    body: ChatIn,
    db: DbSession,
    p: CurrentPrincipal,
    limiter: Limiter,
    gateway: GatewayFactory,
):
    local_only = svc.enforce_limits(p.user, limiter)
    conv, user_msg = _start_turn(db, p, body)
    msgs, dropped = svc.history(db, conv)
    try:
        served = gateway(db).chat(
            msgs,
            user_id=p.user.id,
            device_id=p.device.id,
            model_id=body.model_id,
            system=svc.system_prompt(db, p.user, conv, user_msg.content),
            effort=body.effort,
            local_only=local_only,
            requires=svc.required_capabilities(msgs),
        )
    except GatewayError as exc:
        db.commit()  # keep provider health updates
        raise _gateway_http_error(exc) from exc
    reply = svc.save_reply(db, conv, served, user_msg, context_dropped=dropped)
    if not served.provider.is_local:
        limiter.add_cloud_use(p.user.id)
    return ChatOut(conversation_id=conv.id, user_message=user_msg, reply=reply)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def _stream_reply(
    *,
    factory: sessionmaker,
    gateway: Callable[[Session], Gateway],
    limiter: RateLimiter,
    user_id,
    device_id,
    conv_id,
    user_msg_id,
    opts: GenOptions,
    local_only: bool,
) -> StreamingResponse:
    """Server-Sent Events: meta, delta*, then done or error."""

    def events() -> Iterator[str]:
        s = factory()  # the request session is closed once streaming starts
        parts: list[str] = []
        served: Served | None = None
        finished = False
        try:
            c = s.get(Conversation, conv_id)
            parent = s.get(Message, user_msg_id)
            user = s.get(User, user_id)
            msgs, dropped = svc.history(s, c)
            system = svc.system_prompt(s, user, c, parent.content)
            s.commit()
            yield _sse(
                "meta",
                {
                    "conversation_id": conv_id,
                    "user_message_id": user_msg_id,
                    "language": c.language,
                    "context_dropped": dropped,
                },
            )
            for ev in gateway(s).stream(
                msgs,
                user_id=user_id,
                device_id=device_id,
                model_id=opts.model_id,
                system=system,
                effort=opts.effort,
                local_only=local_only,
                requires=svc.required_capabilities(msgs),
            ):
                if isinstance(ev, TextDelta):
                    parts.append(ev.text)
                    yield _sse("delta", {"text": ev.text})
                else:
                    served = ev
            reply = svc.save_reply(s, c, served, parent, context_dropped=dropped)
            if not served.provider.is_local:
                limiter.add_cloud_use(user_id)
            s.commit()
            finished = True
            u = served.result.usage
            yield _sse(
                "done",
                {
                    "message_id": reply.id,
                    "model": served.result.model,
                    "provider": served.provider.slug,
                    "stop_reason": served.result.stop_reason,
                    "input_tokens": u.input_tokens,
                    "output_tokens": u.output_tokens,
                },
            )
        except GatewayError as exc:
            yield _sse("error", {"code": exc.code, "message": str(exc), "partial": bool(parts)})
        finally:
            if not finished:
                # Stream failed or the client disconnected: keep what was produced, flagged.
                if parts:
                    c = s.get(Conversation, conv_id)
                    svc.save_reply(
                        s,
                        c,
                        served,
                        s.get(Message, user_msg_id),
                        text="".join(parts),
                        interrupted=True,
                    )
                s.commit()
            s.close()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


Factory = Annotated[sessionmaker, Depends(get_session_factory)]


@router.post("/stream")
def stream(
    body: ChatIn,
    db: DbSession,
    p: CurrentPrincipal,
    limiter: Limiter,
    gateway: GatewayFactory,
    factory: Factory,
):
    local_only = svc.enforce_limits(p.user, limiter)
    conv, user_msg = _start_turn(db, p, body)
    return _stream_reply(
        factory=factory,
        gateway=gateway,
        limiter=limiter,
        user_id=p.user.id,
        device_id=p.device.id,
        conv_id=conv.id,
        user_msg_id=user_msg.id,
        opts=body,
        local_only=local_only,
    )


@router.post("/conversations/{conversation_id}/regenerate")
def regenerate(
    conversation_id: uuid.UUID,
    body: GenOptions,
    db: DbSession,
    p: CurrentPrincipal,
    limiter: Limiter,
    gateway: GatewayFactory,
    factory: Factory,
):
    """Replace the latest answer. The previous answer is kept (is_active=false)."""
    local_only = svc.enforce_limits(p.user, limiter)
    conv = svc.owned_conversation(db, p.user.id, conversation_id)
    users = [m for m in svc.active_messages(db, conv) if m.role == MessageRole.user]
    if not users:
        raise HTTPException(409, "nothing to regenerate")
    last = users[-1]
    svc.deactivate_after(db, conv, last.seq, inclusive=False)
    db.commit()
    return _stream_reply(
        factory=factory,
        gateway=gateway,
        limiter=limiter,
        user_id=p.user.id,
        device_id=p.device.id,
        conv_id=conv.id,
        user_msg_id=last.id,
        opts=body,
        local_only=local_only,
    )


@router.post("/messages/{message_id}/edit")
def edit_message(
    message_id: uuid.UUID,
    body: EditIn,
    db: DbSession,
    p: CurrentPrincipal,
    limiter: Limiter,
    gateway: GatewayFactory,
    factory: Factory,
):
    """Edit one of your messages: it and every later turn are kept but deactivated, the
    edited text becomes a new turn (parent_id = original) and a new answer is streamed."""
    local_only = svc.enforce_limits(p.user, limiter)
    old = db.get(Message, message_id)
    if old is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "message not found")
    conv = svc.owned_conversation(db, p.user.id, old.conversation_id)
    if old.role != MessageRole.user or not old.is_active:
        raise HTTPException(409, "only an active message of yours can be edited")
    svc.deactivate_after(db, conv, old.seq, inclusive=True)
    new = svc.add_message(
        db, conv, MessageRole.user, body.message, parent_id=old.id, attachments=old.attachments
    )
    db.commit()
    return _stream_reply(
        factory=factory,
        gateway=gateway,
        limiter=limiter,
        user_id=p.user.id,
        device_id=p.device.id,
        conv_id=conv.id,
        user_msg_id=new.id,
        opts=body,
        local_only=local_only,
    )
