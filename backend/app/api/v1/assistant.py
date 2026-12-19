import json
import uuid
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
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
from app.models import Conversation, Message, Project
from app.models.enums import MessageRole
from app.services import assistant as svc
from app.services.ratelimit import RateLimiter

router = APIRouter(prefix="/assistant", tags=["assistant"])


def get_limiter() -> RateLimiter:
    return RateLimiter()


def get_gateway_factory(tf: TransportFactory) -> Callable[[Session], Gateway]:
    return lambda db: Gateway(db, transport_factory=tf)


Limiter = Annotated[RateLimiter, Depends(get_limiter)]
GatewayFactory = Annotated[Callable[[Session], Gateway], Depends(get_gateway_factory)]


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=200_000)
    conversation_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    model_id: uuid.UUID | None = None
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    seq: int
    role: MessageRole
    content: str
    model_id: uuid.UUID | None
    input_tokens: int | None
    output_tokens: int | None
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
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class ConversationIn(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    project_id: uuid.UUID | None = None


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
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    stmt = select(Conversation).where(
        Conversation.owner_id == p.user.id, Conversation.is_archived.is_(False)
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
def get_conversation(conversation_id: uuid.UUID, db: DbSession, p: CurrentPrincipal):
    return svc.owned_conversation(db, p.user.id, conversation_id)


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: uuid.UUID, db: DbSession, p: CurrentPrincipal):
    db.delete(svc.owned_conversation(db, p.user.id, conversation_id))


# -- chat -------------------------------------------------------------------------
@router.post("/chat", response_model=ChatOut)
def chat(
    body: ChatIn,
    db: DbSession,
    p: CurrentPrincipal,
    limiter: Limiter,
    gateway: GatewayFactory,
):
    local_only = svc.enforce_limits(p.user, limiter)
    _check_project(db, p.user.id, body.project_id)
    conv = svc.get_or_create(db, p.user, body.conversation_id, body.project_id, body.message)
    user_msg = svc.add_message(db, conv, MessageRole.user, body.message)
    db.commit()  # the user's input survives a provider failure
    try:
        served = gateway(db).chat(
            svc.history(db, conv),
            user_id=p.user.id,
            device_id=p.device.id,
            model_id=body.model_id,
            system=get_settings().assistant_system_prompt,
            effort=body.effort,
            local_only=local_only,
        )
    except GatewayError as exc:
        db.commit()  # keep provider health updates
        raise _gateway_http_error(exc) from exc
    reply = svc.save_reply(db, conv, served, user_msg)
    if not served.provider.is_local:
        limiter.add_cloud_use(p.user.id)
    return ChatOut(conversation_id=conv.id, user_message=user_msg, reply=reply)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


@router.post("/stream")
def stream(
    body: ChatIn,
    db: DbSession,
    p: CurrentPrincipal,
    limiter: Limiter,
    gateway: GatewayFactory,
    factory: Annotated[sessionmaker, Depends(get_session_factory)],
):
    """Server-Sent Events: meta, delta*, then done or error."""
    local_only = svc.enforce_limits(p.user, limiter)
    _check_project(db, p.user.id, body.project_id)
    conv = svc.get_or_create(db, p.user, body.conversation_id, body.project_id, body.message)
    user_msg = svc.add_message(db, conv, MessageRole.user, body.message)
    db.commit()
    conv_id, user_msg_id = conv.id, user_msg.id
    user_id, device_id = p.user.id, p.device.id

    def events() -> Iterator[str]:
        s = factory()  # the request session is closed once streaming starts
        parts: list[str] = []
        served: Served | None = None
        finished = False
        try:
            c = s.get(Conversation, conv_id)
            parent = s.get(Message, user_msg_id)
            yield _sse("meta", {"conversation_id": conv_id, "user_message_id": user_msg_id})
            for ev in gateway(s).stream(
                svc.history(s, c),
                user_id=user_id,
                device_id=device_id,
                model_id=body.model_id,
                system=get_settings().assistant_system_prompt,
                effort=body.effort,
                local_only=local_only,
            ):
                if isinstance(ev, TextDelta):
                    parts.append(ev.text)
                    yield _sse("delta", {"text": ev.text})
                else:
                    served = ev
            reply = svc.save_reply(s, c, served, parent)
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
