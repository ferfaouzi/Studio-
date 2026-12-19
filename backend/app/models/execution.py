import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONType, Timestamps, UUIDPk, utcnow
from app.models.enums import (
    EnvironmentKind,
    EnvironmentStatus,
    LogLevel,
    SyncDirection,
    TaskStatus,
    enum_col,
)


class ExecutionEnvironment(UUIDPk, Timestamps, Base):
    """Where tasks run: the cloud sandbox, a user's Windows Worker, or the Android device."""

    __tablename__ = "execution_environments"

    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )  # NULL = shared cloud environment
    device_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("devices.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[EnvironmentKind] = mapped_column(
        enum_col(EnvironmentKind, "environment_kind"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[EnvironmentStatus] = mapped_column(
        enum_col(EnvironmentStatus, "environment_status"),
        default=EnvironmentStatus.offline,
        nullable=False,
    )
    capabilities: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    resource_limits: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Task(UUIDPk, Timestamps, Base):
    """A unit of work for the execution engine. Steps form a tree via parent_id."""

    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_owner_status", "owner_id", "status"),
        Index("ix_tasks_project_created", "project_id", "created_at"),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), index=True
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="SET NULL"), index=True
    )
    environment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("execution_environments.id", ondelete="SET NULL"), index=True
    )
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[TaskStatus] = mapped_column(
        enum_col(TaskStatus, "task_status"), default=TaskStatus.queued, nullable=False
    )
    input: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    result: Mapped[dict | None] = mapped_column(JSONType)
    error: Mapped[str | None] = mapped_column(Text)
    attempt: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    requires_approval: Mapped[bool] = mapped_column(default=False, nullable=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    logs: Mapped[list["TaskLog"]] = relationship(
        back_populates="task", cascade="all, delete-orphan", order_by="TaskLog.seq"
    )


class TaskLog(Base):
    """Append-only real execution output. BIGINT pk for high-volume insert ordering."""

    __tablename__ = "task_logs"
    __table_args__ = (Index("ix_task_logs_task_seq", "task_id", "seq"),)

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    level: Mapped[LogLevel] = mapped_column(
        enum_col(LogLevel, "log_level"), default=LogLevel.info, nullable=False
    )
    stream: Mapped[str] = mapped_column(String(16), default="system", nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    task: Mapped[Task] = relationship(back_populates="logs")


class BuildArtifact(UUIDPk, Timestamps, Base):
    __tablename__ = "build_artifacts"

    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="SET NULL"), index=True
    )
    version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("project_versions.id", ondelete="SET NULL"), index=True
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("files.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    artifact_type: Mapped[str] = mapped_column(String(32), nullable=False)  # apk, exe, zip, ...
    verified: Mapped[bool] = mapped_column(default=False, nullable=False)
    report: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)


class SynchronizationJob(UUIDPk, Timestamps, Base):
    """Offline changes queued by a device, replayed when it is back online."""

    __tablename__ = "synchronization_jobs"
    __table_args__ = (Index("ix_sync_jobs_device_status", "device_id", "status"),)

    device_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("devices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    direction: Mapped[SyncDirection] = mapped_column(
        enum_col(SyncDirection, "sync_direction"), nullable=False
    )
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    payload: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    status: Mapped[TaskStatus] = mapped_column(
        enum_col(TaskStatus, "sync_status"), default=TaskStatus.queued, nullable=False
    )
    client_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
