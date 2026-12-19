import json
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.api.deps import CurrentPrincipal, DbSession
from app.api.v1.schemas import Page
from app.db.session import get_session_factory
from app.execution.dispatch import get_dispatcher
from app.execution.templates import TEMPLATES
from app.execution.workspace import read_blob
from app.models import BuildArtifact, File, Project, Task, TaskLog
from app.models.enums import TaskStatus
from app.services import audit

router = APIRouter(tags=["execution"])
Dispatcher = Annotated[Callable, Depends(get_dispatcher)]
TERMINAL = {TaskStatus.succeeded, TaskStatus.failed, TaskStatus.canceled}


class FileIn(BaseModel):
    path: str = Field(min_length=1, max_length=400)
    content: str = Field(max_length=2_000_000)


class Source(BaseModel):
    type: Literal["template", "files", "ai"]
    template: str | None = None
    name: str | None = Field(default=None, max_length=100)
    files: list[FileIn] | None = Field(default=None, max_length=500)
    instruction: str | None = Field(default=None, max_length=50_000)
    model_id: uuid.UUID | None = None


class StartIn(BaseModel):
    project_id: uuid.UUID
    source: Source
    label: str | None = Field(default=None, max_length=120)


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    project_id: uuid.UUID | None
    kind: str
    status: TaskStatus
    result: dict | None
    error: str | None
    attempt: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class LogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    seq: int
    level: str
    stream: str
    message: str
    created_at: datetime


class ArtifactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    artifact_type: str
    verified: bool
    file_id: uuid.UUID
    task_id: uuid.UUID | None
    created_at: datetime


def _owned_task(db, user_id, task_id) -> Task:
    t = db.get(Task, task_id)
    if t is None or t.owner_id != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "task not found")
    return t


def _owned_project(db, user_id, project_id) -> Project:
    p = db.get(Project, project_id)
    if p is None or p.owner_id != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
    return p


def _validate(src: Source) -> None:
    if src.type == "template" and src.template not in TEMPLATES:
        raise HTTPException(422, f"unknown template; available: {sorted(TEMPLATES)}")
    if src.type == "files" and not src.files:
        raise HTTPException(422, "files source needs at least one file")
    if src.type == "ai" and not (src.instruction or "").strip():
        raise HTTPException(422, "ai source needs an instruction")


@router.post("/execution/start", response_model=TaskOut, status_code=status.HTTP_202_ACCEPTED)
def start(body: StartIn, db: DbSession, p: CurrentPrincipal, dispatch: Dispatcher):
    _owned_project(db, p.user.id, body.project_id)
    _validate(body.source)
    active = db.scalar(
        select(func.count())
        .select_from(Task)
        .where(
            Task.project_id == body.project_id,
            Task.status.in_([TaskStatus.queued, TaskStatus.running]),
        )
    )
    if active:
        raise HTTPException(status.HTTP_409_CONFLICT, "a task is already running for this project")
    t = Task(
        owner_id=p.user.id,
        project_id=body.project_id,
        kind="pipeline",
        input=body.model_dump(mode="json", exclude={"project_id"}),
    )
    db.add(t)
    db.flush()
    audit.record(
        db,
        "task.start",
        user_id=p.user.id,
        device_id=p.device.id,
        target_type="task",
        target_id=t.id,
    )
    db.commit()
    dispatch(t.id)
    db.refresh(t)
    return t


@router.get("/execution/status", response_model=TaskOut)
def execution_status(task_id: uuid.UUID, db: DbSession, p: CurrentPrincipal):
    return _owned_task(db, p.user.id, task_id)


@router.get("/execution/logs", response_model=list[LogOut])
def execution_logs(
    task_id: uuid.UUID,
    db: DbSession,
    p: CurrentPrincipal,
    after_seq: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=5000),
):
    _owned_task(db, p.user.id, task_id)
    return db.scalars(
        select(TaskLog)
        .where(TaskLog.task_id == task_id, TaskLog.seq > after_seq)
        .order_by(TaskLog.seq)
        .limit(limit)
    ).all()


class StopIn(BaseModel):
    task_id: uuid.UUID


def _cancel(db, p, task_id) -> Task:
    t = _owned_task(db, p.user.id, task_id)
    if t.status in TERMINAL:
        raise HTTPException(status.HTTP_409_CONFLICT, f"task already {t.status.value}")
    t.status = TaskStatus.canceled  # the runner sees it within 0.5 s and kills the sandbox
    audit.record(
        db,
        "task.cancel",
        user_id=p.user.id,
        device_id=p.device.id,
        target_type="task",
        target_id=t.id,
    )
    db.flush()
    return t


@router.post("/execution/stop", response_model=TaskOut)
def stop(body: StopIn, db: DbSession, p: CurrentPrincipal):
    return _cancel(db, p, body.task_id)


@router.get("/tasks", response_model=Page[TaskOut])
def list_tasks(
    db: DbSession,
    p: CurrentPrincipal,
    project_id: uuid.UUID | None = None,
    status_: Annotated[TaskStatus | None, Query(alias="status")] = None,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    q = select(Task).where(Task.owner_id == p.user.id, Task.parent_id.is_(None))
    if project_id:
        q = q.where(Task.project_id == project_id)
    if status_:
        q = q.where(Task.status == status_)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    items = db.scalars(q.order_by(Task.created_at.desc()).limit(limit).offset(offset)).all()
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/tasks/{task_id}", response_model=TaskOut)
def get_task(task_id: uuid.UUID, db: DbSession, p: CurrentPrincipal):
    return _owned_task(db, p.user.id, task_id)


@router.post("/tasks/{task_id}/cancel", response_model=TaskOut)
def cancel_task(task_id: uuid.UUID, db: DbSession, p: CurrentPrincipal):
    return _cancel(db, p, task_id)


@router.post("/tasks/{task_id}/retry", response_model=TaskOut, status_code=status.HTTP_202_ACCEPTED)
def retry_task(task_id: uuid.UUID, db: DbSession, p: CurrentPrincipal, dispatch: Dispatcher):
    old = _owned_task(db, p.user.id, task_id)
    if old.status not in (TaskStatus.failed, TaskStatus.canceled):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "only failed or canceled tasks can be retried"
        )
    t = Task(owner_id=old.owner_id, project_id=old.project_id, kind=old.kind, input=old.input)
    db.add(t)
    db.commit()
    dispatch(t.id)
    db.refresh(t)
    return t


@router.get("/tasks/{task_id}/stream")
def stream_task(
    task_id: uuid.UUID,
    db: DbSession,
    p: CurrentPrincipal,
    factory: Annotated[sessionmaker, Depends(get_session_factory)],
    after_seq: int = Query(0, ge=0),
):
    """SSE: `log` events with real output, `status` when steps change, `end` when finished."""
    _owned_task(db, p.user.id, task_id)

    def events() -> Iterator[str]:
        seq, last_state, deadline = after_seq, None, time.monotonic() + 3600
        while time.monotonic() < deadline:
            with factory() as s:
                for log in s.scalars(
                    select(TaskLog)
                    .where(TaskLog.task_id == task_id, TaskLog.seq > seq)
                    .order_by(TaskLog.seq)
                    .limit(500)
                ):
                    seq = log.seq
                    yield (
                        "event: log\ndata: "
                        + json.dumps(
                            {
                                "seq": log.seq,
                                "stream": log.stream,
                                "level": log.level.value,
                                "message": log.message,
                            },
                            ensure_ascii=False,
                        )
                        + "\n\n"
                    )
                t = s.get(Task, task_id)
                state = (t.status.value, json.dumps(t.result, sort_keys=True, default=str))
                if state != last_state:
                    last_state = state
                    yield (
                        "event: status\ndata: "
                        + json.dumps(
                            {
                                "status": t.status.value,
                                "steps": (t.result or {}).get("steps", []),
                                "error": t.error,
                            },
                            ensure_ascii=False,
                            default=str,
                        )
                        + "\n\n"
                    )
                if t.status in TERMINAL:
                    more = s.scalar(
                        select(func.count())
                        .select_from(TaskLog)
                        .where(TaskLog.task_id == task_id, TaskLog.seq > seq)
                    )
                    if not more:
                        yield f"event: end\ndata: {json.dumps({'status': t.status.value})}\n\n"
                        return
            time.sleep(0.3)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/projects/{project_id}/artifacts", response_model=list[ArtifactOut])
def list_artifacts(project_id: uuid.UUID, db: DbSession, p: CurrentPrincipal):
    _owned_project(db, p.user.id, project_id)
    return db.scalars(
        select(BuildArtifact)
        .where(BuildArtifact.project_id == project_id)
        .order_by(BuildArtifact.created_at.desc())
    ).all()


@router.get("/files/{file_id}")
def download_file(file_id: uuid.UUID, db: DbSession, p: CurrentPrincipal):
    f = db.get(File, file_id)
    if f is None or f.owner_id != p.user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    name = f.path.rsplit("/", 1)[-1].replace('"', "")
    return Response(
        read_blob(f),
        media_type=f.mime_type,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-SHA256": f.sha256,
        },
    )
