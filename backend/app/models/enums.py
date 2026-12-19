from enum import StrEnum

from sqlalchemy import Enum


def enum_col(e: type[StrEnum], name: str) -> Enum:
    """Portable enum: VARCHAR + CHECK constraint (works on PostgreSQL and SQLite)."""
    return Enum(
        e,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda x: [m.value for m in x],
    )


class Platform(StrEnum):
    android = "android"
    windows = "windows"
    web = "web"
    worker = "worker"


class Plan(StrEnum):
    free = "free"
    personal = "personal"
    premium = "premium"
    professional = "professional"
    enterprise = "enterprise"


class SubscriptionStatus(StrEnum):
    active = "active"
    canceled = "canceled"
    expired = "expired"


class ProjectKind(StrEnum):
    android_app = "android_app"
    windows_app = "windows_app"
    web_app = "web_app"
    backend = "backend"
    document = "document"
    image = "image"
    video = "video"
    music = "music"
    engineering = "engineering"
    research = "research"
    generic = "generic"


class MessageRole(StrEnum):
    system = "system"
    user = "user"
    assistant = "assistant"
    tool = "tool"


class TaskStatus(StrEnum):
    queued = "queued"
    running = "running"
    paused = "paused"
    succeeded = "succeeded"
    failed = "failed"
    canceled = "canceled"


class LogLevel(StrEnum):
    debug = "debug"
    info = "info"
    warning = "warning"
    error = "error"


class EnvironmentKind(StrEnum):
    cloud_sandbox = "cloud_sandbox"
    windows_worker = "windows_worker"
    android_local = "android_local"


class EnvironmentStatus(StrEnum):
    online = "online"
    offline = "offline"
    busy = "busy"
    disabled = "disabled"


class Capability(StrEnum):
    text = "text"
    streaming = "streaming"
    vision = "vision"
    documents = "documents"
    code = "code"
    tool_calling = "tool_calling"
    embeddings = "embeddings"
    transcription = "transcription"
    speech = "speech"
    image_generation = "image_generation"
    video_generation = "video_generation"


class SyncDirection(StrEnum):
    push = "push"
    pull = "pull"


class MemoryScope(StrEnum):
    user = "user"
    project = "project"
    agent = "agent"
