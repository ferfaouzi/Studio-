import uuid

from sqlalchemy import (
    BigInteger,
    Boolean,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONType, Timestamps, UUIDPk
from app.models.enums import ProjectKind, enum_col


class Project(UUIDPk, Timestamps, Base):
    __tablename__ = "projects"
    __table_args__ = (Index("ix_projects_owner_updated", "owner_id", "updated_at"),)

    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[ProjectKind] = mapped_column(
        enum_col(ProjectKind, "project_kind"), default=ProjectKind.generic, nullable=False
    )
    settings: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    versions: Mapped[list["ProjectVersion"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="ProjectVersion.number"
    )


class ProjectVersion(UUIDPk, Timestamps, Base):
    """Immutable snapshot of a project's file tree (manifest of file ids + hashes)."""

    __tablename__ = "project_versions"
    __table_args__ = (UniqueConstraint("project_id", "number"),)

    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str | None] = mapped_column(String(120))
    manifest: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    created_by_task_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="SET NULL"), index=True
    )

    project: Mapped[Project] = relationship(back_populates="versions")


class File(UUIDPk, Timestamps, Base):
    """Metadata for a stored blob. The bytes live in local storage or S3 (storage_key)."""

    __tablename__ = "files"
    __table_args__ = (Index("ix_files_owner_project", "owner_id", "project_id"),)

    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    path: Mapped[str] = mapped_column(String(1024), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(255), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    storage_backend: Mapped[str] = mapped_column(String(16), default="local", nullable=False)
    storage_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    is_original_import: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    scan_status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)


class Agent(UUIDPk, Timestamps, Base):
    __tablename__ = "agents"

    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(64), nullable=False)
    instructions: Mapped[str] = mapped_column(Text, default="", nullable=False)
    tools: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    default_model_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("ai_models.id", ondelete="SET NULL"), index=True
    )
    limits: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)

    permissions: Mapped[list["AgentPermission"]] = relationship(
        back_populates="agent", cascade="all, delete-orphan"
    )


class AgentPermission(UUIDPk, Timestamps, Base):
    """What an agent may do. requires_approval=True forces a human confirmation each time."""

    __tablename__ = "agent_permissions"
    __table_args__ = (UniqueConstraint("agent_id", "permission"),)

    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), index=True, nullable=False
    )
    permission: Mapped[str] = mapped_column(String(64), nullable=False)
    allowed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    agent: Mapped[Agent] = relationship(back_populates="permissions")
