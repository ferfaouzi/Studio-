import uuid

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, select

from app.api.deps import CurrentPrincipal, DbSession
from app.api.v1.schemas import Page, ProjectIn, ProjectOut, ProjectPatch
from app.models import Project
from app.services import audit

router = APIRouter(prefix="/projects", tags=["projects"])


def _owned(db, p, project_id: uuid.UUID) -> Project:
    project = db.get(Project, project_id)
    # Same 404 for "missing" and "not yours": never leak other users' project ids.
    if project is None or project.owner_id != p.user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
    return project


@router.get("", response_model=Page[ProjectOut])
def list_projects(
    db: DbSession,
    p: CurrentPrincipal,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    include_archived: bool = False,
):
    q = select(Project).where(Project.owner_id == p.user.id)
    if not include_archived:
        q = q.where(Project.is_archived.is_(False))
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    items = db.scalars(q.order_by(Project.updated_at.desc()).limit(limit).offset(offset)).all()
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectIn, db: DbSession, p: CurrentPrincipal) -> Project:
    project = Project(owner_id=p.user.id, **body.model_dump())
    db.add(project)
    db.flush()
    audit.record(
        db,
        "project.create",
        user_id=p.user.id,
        device_id=p.device.id,
        target_type="project",
        target_id=project.id,
    )
    return project


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: uuid.UUID, db: DbSession, p: CurrentPrincipal) -> Project:
    return _owned(db, p, project_id)


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: uuid.UUID, body: ProjectPatch, db: DbSession, p: CurrentPrincipal
) -> Project:
    project = _owned(db, p, project_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(project, k, v)
    db.flush()
    return project


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: uuid.UUID,
    db: DbSession,
    p: CurrentPrincipal,
    confirm: bool = Query(False, description="Must be true: deletion is permanent"),
):
    project = _owned(db, p, project_id)
    if not confirm:
        raise HTTPException(status.HTTP_428_PRECONDITION_REQUIRED, "pass confirm=true to delete")
    db.delete(project)
    audit.record(
        db,
        "project.delete",
        user_id=p.user.id,
        device_id=p.device.id,
        target_type="project",
        target_id=project_id,
    )
