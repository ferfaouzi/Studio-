import uuid
from decimal import Decimal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from app.ai_gateway import health
from app.api.deps import CurrentPrincipal, DbSession
from app.models import AIModel, AIProvider

router = APIRouter(prefix="/models", tags=["models"])


class ModelOut(BaseModel):
    id: uuid.UUID
    key: str
    display_name: str
    provider: str
    is_local: bool
    available: bool
    capabilities: list[str]
    context_window: int | None
    input_cost_per_mtok: Decimal | None
    output_cost_per_mtok: Decimal | None


@router.get("", response_model=list[ModelOut])
def list_models(db: DbSession, _: CurrentPrincipal):
    """Only enabled models, and only capabilities the provider actually declared."""
    rows = db.scalars(
        select(AIModel)
        .join(AIProvider)
        .where(AIModel.enabled.is_(True), AIProvider.enabled.is_(True))
        .order_by(AIProvider.priority, AIModel.display_name)
    ).all()
    return [
        ModelOut(
            id=m.id,
            key=m.model_key,
            display_name=m.display_name,
            provider=m.provider.display_name,
            is_local=m.provider.is_local,
            available=not health.circuit_open(m.provider),
            capabilities=sorted(c.capability.value for c in m.capabilities if c.verified),
            context_window=m.context_window,
            input_cost_per_mtok=m.input_cost_per_mtok,
            output_cost_per_mtok=m.output_cost_per_mtok,
        )
        for m in rows
    ]
