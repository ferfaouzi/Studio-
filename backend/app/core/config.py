"""Application settings, loaded from environment variables (prefix STUDIO_).

Secrets (JWT key, encryption key, provider credentials) live only on the server.
They are never shipped in the Android, Windows or Web clients.
"""

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="STUDIO_", env_file=".env", extra="ignore")

    app_name: str = "ALL-IN-ONE AI STUDIO 2027"
    environment: str = Field(default="development", pattern="^(development|test|production)$")
    api_prefix: str = "/api/v1"

    database_url: str = "postgresql+psycopg://studio:studio@localhost:5432/studio"
    redis_url: str = "redis://localhost:6379/0"

    # Signing key for device/user JWTs. Must be overridden in production.
    jwt_secret: SecretStr = SecretStr("dev-only-change-me-0123456789abcdef0123456789abcdef")
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 60 * 24 * 30

    # Fernet key (urlsafe base64, 32 bytes) for encrypting sensitive columns.
    encryption_key: SecretStr = SecretStr("ZGV2LW9ubHktZW5jcnlwdGlvbi1rZXktMzJieXRlcyE=")

    guest_daily_cloud_requests: int = 50
    rate_limit_per_minute: int = 30

    gateway_max_attempts: int = Field(default=2, ge=1, le=5)
    gateway_backoff_seconds: float = 0.5
    assistant_system_prompt: str = (
        "You are the assistant of ALL-IN-ONE AI STUDIO. Answer in the user's language "
        "(Arabic, Tunisian Arabic, French or English). Be accurate; say when you are unsure."
    )
    assistant_history_messages: int = 40
    # Token budget for the history sent to the model (estimated; oldest turns are dropped).
    assistant_context_tokens: int = Field(default=150_000, ge=2_000)
    max_upload_bytes: int = Field(default=20 * 1024 * 1024, ge=1024)
    max_attachments_per_message: int = Field(default=10, ge=1, le=50)
    max_extracted_chars: int = Field(default=400_000, ge=1_000)

    storage_root: str = "./storage_data"
    sandbox_backend: str = Field(default="auto", pattern="^(auto|local|docker)$")
    execution_inline: bool = False  # run tasks in-process instead of Celery (dev/tests)
    max_repair_attempts: int = Field(default=2, ge=0, le=5)
    cors_origins: list[str] = ["http://localhost:3000"]

    def assert_production_safe(self) -> None:
        if self.environment != "production":
            return
        if self.jwt_secret.get_secret_value().startswith("dev-only"):
            raise RuntimeError("STUDIO_JWT_SECRET must be set in production")
        if self.encryption_key.get_secret_value().startswith("ZGV2LW9ubHkt"):
            raise RuntimeError("STUDIO_ENCRYPTION_KEY must be set in production")


@lru_cache
def get_settings() -> Settings:
    return Settings()
