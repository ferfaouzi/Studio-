import uuid
from decimal import Decimal

from sqlalchemy import Boolean, ForeignKey, Integer, Numeric, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, EncryptedString, JSONType, Timestamps, UUIDPk
from app.models.enums import Capability, enum_col


class AIProvider(UUIDPk, Timestamps, Base):
    """A configured AI backend (cloud API or local runtime). Credentials are encrypted at rest."""

    __tablename__ = "ai_providers"

    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    adapter: Mapped[str] = mapped_column(String(64), nullable=False)
    base_url: Mapped[str | None] = mapped_column(String(512))
    api_key: Mapped[str | None] = mapped_column(EncryptedString(2048))
    is_local: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    config: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    health: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)

    models: Mapped[list["AIModel"]] = relationship(
        back_populates="provider", cascade="all, delete-orphan"
    )


class AIModel(UUIDPk, Timestamps, Base):
    __tablename__ = "ai_models"
    __table_args__ = (UniqueConstraint("provider_id", "model_key"),)

    provider_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("ai_providers.id", ondelete="CASCADE"), index=True, nullable=False
    )
    model_key: Mapped[str] = mapped_column(String(128), nullable=False)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    context_window: Mapped[int | None] = mapped_column(Integer)
    max_output_tokens: Mapped[int | None] = mapped_column(Integer)
    input_cost_per_mtok: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    output_cost_per_mtok: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    fallback_model_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("ai_models.id", ondelete="SET NULL"), index=True
    )

    provider: Mapped[AIProvider] = relationship(back_populates="models")
    capabilities: Mapped[list["ProviderCapability"]] = relationship(
        back_populates="model", cascade="all, delete-orphan"
    )


class ProviderCapability(UUIDPk, Timestamps, Base):
    """A capability actually verified for a model. The UI only advertises rows marked verified."""

    __tablename__ = "provider_capabilities"
    __table_args__ = (UniqueConstraint("model_id", "capability"),)

    model_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("ai_models.id", ondelete="CASCADE"), index=True, nullable=False
    )
    capability: Mapped[Capability] = mapped_column(
        enum_col(Capability, "capability"), nullable=False
    )
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    details: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)

    model: Mapped[AIModel] = relationship(back_populates="capabilities")
