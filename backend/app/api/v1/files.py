import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict

from app.api.deps import CurrentPrincipal, DbSession
from app.core.config import get_settings
from app.execution.workspace import store_blob
from app.models import AuditLog, File, Project
from app.services import files as filesvc

router = APIRouter(prefix="/files", tags=["files"])


class FileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    path: str
    mime_type: str
    size_bytes: int
    sha256: str
    project_id: uuid.UUID | None
    scan_status: str
    created_at: datetime


@router.post("/upload", response_model=FileOut, status_code=status.HTTP_201_CREATED)
async def upload(
    file: UploadFile,
    db: DbSession,
    p: CurrentPrincipal,
    project_id: Annotated[uuid.UUID | None, Form()] = None,
):
    """Images (PNG/JPEG/GIF/WebP), PDF and UTF-8 text. The type comes from the bytes."""
    limit = get_settings().max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"file larger than {limit} bytes")
    if project_id:
        pr = db.get(Project, project_id)
        if pr is None or pr.owner_id != p.user.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
    name = (file.filename or "upload").replace("\\", "/").rsplit("/", 1)[-1][:200] or "upload"
    try:
        kind = filesvc.sniff(name, data)
        if kind.kind == "pdf":
            filesvc.check_pdf(data)
    except filesvc.UploadRejected as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc
    f = store_blob(db, p.user.id, project_id, f"uploads/{name}", data, kind.mime)
    db.add(
        AuditLog(
            actor_user_id=p.user.id,
            actor_device_id=p.device.id,
            action="file.upload",
            target_type="file",
            target_id=str(f.id),
            details={"mime": kind.mime, "size": len(data)},
        )
    )
    return f


@router.get("/{file_id}/meta", response_model=FileOut)
def file_meta(file_id: uuid.UUID, db: DbSession, p: CurrentPrincipal):
    f = db.get(File, file_id)
    if f is None or f.owner_id != p.user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    return f
