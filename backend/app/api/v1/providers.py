"""Administration of AI providers. Credentials are write-only: they are never returned."""

import uuid
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, HttpUrl
from sqlalchemy import select

from app.ai_gateway import discovery
from app.ai_gateway.errors import GatewayError
from app.ai_gateway.factory import build_adapter
from app.api.deps import DbSession, Principal, require_admin
from app.api.v1.gateway_dep import TransportFactory
from app.models import AIModel, AIProvider
from app.services import audit

router = APIRouter(prefix="/providers", tags=["providers"])
Admin = Annotated[Principal, Depends(require_admin)]


class ProviderIn(BaseModel):
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,63}$")
    display_name: str = Field(min_length=1, max_length=120)
    adapter: Literal["anthropic", "openai_compat"]
    base_url: HttpUrl | None = None
    api_key: str | None = Field(default=None, max_length=2000)
    is_local: bool = False
    priority: int = Field(default=100, ge=0, le=10_000)
    config: dict = Field(default_factory=dict)


class ProviderPatch(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    base_url: HttpUrl | None = None
    api_key: str | None = Field(default=None, max_length=2000)
    enabled: bool | None = None
    priority: int | None = Field(default=None, ge=0, le=10_000)
    config: dict | None = None


class ProviderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    slug: str
    display_name: str
    adapter: str
    base_url: str | None
    is_local: bool
    enabled: bool
    priority: int
    config: dict
    health: dict
    has_api_key: bool


class ModelPatch(BaseModel):
    enabled: bool | None = None
    input_cost_per_mtok: Decimal | None = Field(default=None, ge=0)
    output_cost_per_mtok: Decimal | None = Field(default=None, ge=0)
    fallback_model_id: uuid.UUID | None = None


def _out(p: AIProvider) -> ProviderOut:
    return ProviderOut.model_validate(
        {
            **{k: getattr(p, k) for k in ProviderOut.model_fields if k != "has_api_key"},
            "has_api_key": bool(p.api_key),
        }
    )


def _get(db, provider_id) -> AIProvider:
    p = db.get(AIProvider, provider_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "provider not found")
    return p


@router.get("", response_model=list[ProviderOut])
def list_providers(db: DbSession, _: Admin):
    return [_out(p) for p in db.scalars(select(AIProvider).order_by(AIProvider.priority))]


@router.post("", response_model=ProviderOut, status_code=status.HTTP_201_CREATED)
def create_provider(body: ProviderIn, db: DbSession, a: Admin):
    if db.scalar(select(AIProvider).where(AIProvider.slug == body.slug)):
        raise HTTPException(status.HTTP_409_CONFLICT, "slug already exists")
    data = body.model_dump()
    data["base_url"] = str(body.base_url) if body.base_url else None
    p = AIProvider(**data)
    db.add(p)
    db.flush()
    audit.record(
        db,
        "provider.create",
        user_id=a.user.id,
        device_id=a.device.id,
        target_type="provider",
        target_id=p.id,
        adapter=body.adapter,
    )
    return _out(p)


@router.patch("/{provider_id}", response_model=ProviderOut)
def update_provider(provider_id: uuid.UUID, body: ProviderPatch, db: DbSession, a: Admin):
    p = _get(db, provider_id)
    changes = body.model_dump(exclude_unset=True)
    if "base_url" in changes:
        changes["base_url"] = str(body.base_url) if body.base_url else None
    for k, v in changes.items():
        setattr(p, k, v)
    db.flush()
    audit.record(
        db,
        "provider.update",
        user_id=a.user.id,
        device_id=a.device.id,
        target_type="provider",
        target_id=p.id,
        fields=sorted(changes),
    )
    return _out(p)


@router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_provider(provider_id: uuid.UUID, db: DbSession, a: Admin):
    p = _get(db, provider_id)
    db.delete(p)
    audit.record(
        db,
        "provider.delete",
        user_id=a.user.id,
        device_id=a.device.id,
        target_type="provider",
        target_id=provider_id,
    )


@router.post("/{provider_id}/discover")
def discover_models(provider_id: uuid.UUID, db: DbSession, _: Admin, tf: TransportFactory):
    p = _get(db, provider_id)
    try:
        adapter = build_adapter(p, transport=tf(p) if tf else None)
        try:
            models = discovery.discover(db, p, adapter)
        finally:
            adapter.close()
    except GatewayError as exc:
        db.commit()  # keep the recorded health failure
        raise HTTPException(exc.http_status, {"code": exc.code, "message": str(exc)}) from exc
    return {"discovered": len(models), "models": [m.model_key for m in models]}


@router.post("/{provider_id}/health")
def provider_health(provider_id: uuid.UUID, db: DbSession, _: Admin, tf: TransportFactory):
    p = _get(db, provider_id)
    try:
        adapter = build_adapter(p, transport=tf(p) if tf else None)
    except GatewayError as exc:
        return {"status": "error", "error": exc.code, "message": str(exc)}
    try:
        return discovery.check_health(p, adapter)
    finally:
        adapter.close()


@router.patch("/models/{model_id}")
def update_model(model_id: uuid.UUID, body: ModelPatch, db: DbSession, _: Admin):
    m = db.get(AIModel, model_id)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "model not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(m, k, v)
    db.flush()
    return {"id": m.id, "enabled": m.enabled}
