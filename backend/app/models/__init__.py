"""All ORM entities. Importing this package registers every table on Base.metadata."""

from app.models.ai import AIModel, AIProvider, ProviderCapability
from app.models.audit import AuditLog, UsageLog
from app.models.conversation import Conversation, Memory, Message
from app.models.execution import (
    BuildArtifact,
    ExecutionEnvironment,
    SynchronizationJob,
    Task,
    TaskLog,
)
from app.models.identity import Device, Subscription, User
from app.models.project import Agent, AgentPermission, File, Project, ProjectVersion

__all__ = [
    "AIModel",
    "AIProvider",
    "Agent",
    "AgentPermission",
    "AuditLog",
    "BuildArtifact",
    "Conversation",
    "Device",
    "ExecutionEnvironment",
    "File",
    "Memory",
    "Message",
    "Project",
    "ProjectVersion",
    "ProviderCapability",
    "Subscription",
    "SynchronizationJob",
    "Task",
    "TaskLog",
    "UsageLog",
    "User",
]
