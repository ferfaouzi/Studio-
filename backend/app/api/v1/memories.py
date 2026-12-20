"""User-controlled memory: every remembered fact is visible, editable and deletable."""

import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app.api.deps import CurrentPrincipal, DbSession
from app.models import Memory, Message, Project
from app.models.enums import MemoryScope

router = APIRouter(prefix="/memories", tags=["memories"])

MAX_MEMORIES = 200


class MemoryIn(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    scope: MemoryScope = MemoryScope.user
    project_id: uuid.UUID | None = None
    source_message_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _scope(self):
        if self.scope == MemoryScope.agent:
            raise ValueError("agent memories are managed by the Agent Studio")
        if (self.scope == MemoryScope.project) != (self.project_id is not None):
            raise ValueError("project_id is required for, and only for, project scope")
        return self


class MemoryPatch(BaseModel):
    content: str | None = Field(default=None, min_length=1, max_length=2000)
    enabled: bool | None = None


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    content: str
    scope: MemoryScope
    project_id: uuid.UUID | None
    source_message_id: uuid.UUID | None
    enabled: bool
    created_at: datetime
    updated_at: datetime


def _owned(db, user_id, memory_id) -> Memory:
    m = db.get(Memory, memory_id)
    if m is None or m.owner_id != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "memory not found")
    return m


@router.get("", response_model=list[MemoryOut])
def list_memories(db: DbSession, p: CurrentPrincipal, project_id: uuid.UUID | None = None):
    stmt = select(Memory).where(Memory.owner_id == p.user.id, Memory.scope != MemoryScope.agent)
    if project_id:
        stmt = stmt.where(Memory.project_id == project_id)
    return db.scalars(stmt.order_by(Memory.created_at)).all()


@router.post("", response_model=MemoryOut, status_code=status.HTTP_201_CREATED)
def create_memory(body: MemoryIn, db: DbSession, p: CurrentPrincipal):
    if body.project_id:
        pr = db.get(Project, body.project_id)
        if pr is None or pr.owner_id != p.user.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
    if body.source_message_id:
        msg = db.get(Message, body.source_message_id)
        if msg is None or msg.conversation.owner_id != p.user.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "message not found")
    count = len(db.scalars(select(Memory.id).where(Memory.owner_id == p.user.id)).all())
    if count >= MAX_MEMORIES:
        raise HTTPException(409, f"memory is full ({MAX_MEMORIES} items); delete some first")
    m = Memory(owner_id=p.user.id, **body.model_dump())
    db.add(m)
    db.flush()
    return m


@router.patch("/{memory_id}", response_model=MemoryOut)
def update_memory(memory_id: uuid.UUID, body: MemoryPatch, db: DbSession, p: CurrentPrincipal):
    m = _owned(db, p.user.id, memory_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(m, k, v)
    db.flush()
    return m


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_memory(memory_id: uuid.UUID, db: DbSession, p: CurrentPrincipal):
    db.delete(_owned(db, p.user.id, memory_id))
