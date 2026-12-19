import uuid
from datetime import datetime
from typing import TypeVar

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import Platform, ProjectKind

T = TypeVar("T")


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class DeviceRegisterIn(BaseModel):
    installation_id: str = Field(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    platform: Platform
    name: str | None = Field(default=None, max_length=120)
    app_version: str | None = Field(default=None, max_length=32)
    locale: str = Field(default="fr", pattern=r"^(fr|en|ar|ar-TN)$")


class DeviceRegisterOut(BaseModel):
    user_id: uuid.UUID
    device_id: uuid.UUID
    device_secret: str = Field(description="Shown once. Store it in the platform keystore.")
    access_token: str
    token_type: str = "bearer"
    guest: bool
    notice: str


class DeviceTokenIn(BaseModel):
    device_id: uuid.UUID
    device_secret: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class MeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    is_guest: bool
    locale: str
    display_name: str | None


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10_000)
    kind: ProjectKind = ProjectKind.generic


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10_000)
    is_archived: bool | None = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    description: str | None
    kind: ProjectKind
    is_archived: bool
    created_at: datetime
    updated_at: datetime
