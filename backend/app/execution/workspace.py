"""Project workspaces on disk, immutable version snapshots and ZIP export."""

import hashlib
import io
import os
import shutil
import zipfile
from pathlib import Path, PurePosixPath

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import File, Project, ProjectVersion

IGNORED_DIRS = {
    ".venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".tmp",
    ".git",
    ".cache",
    ".npm",
}
MAX_FILE_BYTES = 5 * 1024 * 1024


class UnsafePath(ValueError):
    pass


def storage_root() -> Path:
    root = Path(get_settings().storage_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def safe_relpath(rel: str) -> PurePosixPath:
    """Reject absolute paths, '..', drive letters and hidden control characters."""
    p = PurePosixPath(rel.replace("\\", "/"))
    if (
        not rel
        or p.is_absolute()
        or ".." in p.parts
        or any(":" in x for x in p.parts)
        or any(ord(c) < 32 for c in rel)
        or len(rel) > 400
    ):
        raise UnsafePath(f"unsafe path: {rel!r}")
    return p


class Workspace:
    def __init__(self, project_id):
        self.project_id = project_id
        base = storage_root() / "workspaces"
        base.mkdir(parents=True, exist_ok=True)
        # The sandbox user must traverse (not list) the parents to reach its workspace.
        for d in (storage_root(), base):
            d.chmod(d.stat().st_mode | 0o111)
        self.root = base / str(project_id)
        self.root.mkdir(exist_ok=True)

    def path(self, rel: str) -> Path:
        target = (self.root / safe_relpath(rel)).resolve()
        if self.root.resolve() not in target.parents:
            raise UnsafePath(f"escapes workspace: {rel!r}")
        return target

    def write(self, rel: str, content: str | bytes) -> Path:
        data = content.encode() if isinstance(content, str) else content
        if len(data) > MAX_FILE_BYTES:
            raise ValueError(f"file too large: {rel}")
        target = self.path(rel)
        if target.is_symlink():
            raise UnsafePath(f"refusing to write through symlink: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    def read(self, rel: str) -> str:
        return self.path(rel).read_text("utf-8", "replace")

    def files(self) -> list[str]:
        out = []
        for root, dirs, files in os.walk(self.root):
            dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS)
            for f in sorted(files):
                full = Path(root) / f
                if not full.is_symlink():
                    out.append(full.relative_to(self.root).as_posix())
        return out

    def manifest(self) -> dict[str, str]:
        return {
            rel: hashlib.sha256((self.root / rel).read_bytes()).hexdigest() for rel in self.files()
        }

    def zip_bytes(self) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for rel in self.files():
                z.write(self.root / rel, rel)
        return buf.getvalue()

    def reset(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)
        self.root.mkdir(parents=True, exist_ok=True)


def store_blob(db: Session, owner_id, project_id, name: str, data: bytes, mime: str) -> File:
    digest = hashlib.sha256(data).hexdigest()
    key = f"blobs/{digest[:2]}/{digest}"
    dest = storage_root() / key
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        dest.write_bytes(data)
    f = File(
        owner_id=owner_id,
        project_id=project_id,
        path=name,
        mime_type=mime,
        size_bytes=len(data),
        sha256=digest,
        storage_key=key,
        scan_status="not_scanned",
    )
    db.add(f)
    db.flush()
    return f


def read_blob(f: File) -> bytes:
    return (storage_root() / f.storage_key).read_bytes()


def snapshot(
    db: Session, project: Project, ws: Workspace, label: str | None, task_id=None
) -> tuple[ProjectVersion, File]:
    """Freeze the workspace as a numbered version, stored as a ZIP blob."""
    number = (
        db.scalar(
            select(func.max(ProjectVersion.number)).where(ProjectVersion.project_id == project.id)
        )
        or 0
    ) + 1
    blob = store_blob(
        db,
        project.owner_id,
        project.id,
        f"{project.name}-v{number}.zip",
        ws.zip_bytes(),
        "application/zip",
    )
    v = ProjectVersion(
        project_id=project.id,
        number=number,
        label=label,
        manifest={"files": ws.manifest(), "zip_file_id": str(blob.id)},
        created_by_task_id=task_id,
    )
    db.add(v)
    db.flush()
    return v, blob
