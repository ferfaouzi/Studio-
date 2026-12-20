"""Intelligent routing with retries, fallback models, circuit breaking and usage accounting."""

import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.ai_gateway import errors, health
from app.ai_gateway.cost import estimate_cost
from app.ai_gateway.factory import build_adapter
from app.ai_gateway.types import (
    ChatMessage,
    ChatRequest,
    ChatResult,
    ProviderAdapter,
    StreamDone,
    StreamEvent,
    TextDelta,
)
from app.core.config import get_settings
from app.models import AIModel, AIProvider, ProviderCapability, UsageLog
from app.models.enums import Capability

# Errors after which another model may succeed. Bad requests and refusals are not retried
# elsewhere: the same input would fail the same way, and refusals are handled server-side.
_FALLBACK_ON = (errors.ProviderAuthError, errors.ProviderNotFound)


@dataclass(frozen=True)
class Served:
    model: AIModel
    provider: AIProvider
    result: ChatResult
    attempts: int
    latency_ms: int


class Gateway:
    def __init__(
        self,
        db: Session,
        *,
        transport_factory: Callable | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.db = db
        self.transport_factory = transport_factory
        self.sleep = sleep
        s = get_settings()
        self.max_attempts = s.gateway_max_attempts
        self.backoff = s.gateway_backoff_seconds

    # -- model selection -------------------------------------------------------
    def candidates(
        self,
        model_id: uuid.UUID | None,
        capability: Capability = Capability.text,
        local_only: bool = False,
        extra: frozenset[Capability] = frozenset(),
    ) -> list[AIModel]:
        usable = (
            select(AIModel)
            .join(AIProvider)
            .join(ProviderCapability)
            .where(
                AIModel.enabled.is_(True),
                AIProvider.enabled.is_(True),
                ProviderCapability.capability == capability,
                ProviderCapability.verified.is_(True),
            )
        )
        for cap in sorted(extra - {capability}):  # every extra capability must be verified too
            pc = aliased(ProviderCapability)
            usable = usable.where(
                select(pc.id)
                .where(pc.model_id == AIModel.id, pc.capability == cap, pc.verified.is_(True))
                .correlate(AIModel)
                .exists()
            )
        ordered: list[AIModel] = []
        if model_id is not None:
            m = self.db.scalar(usable.where(AIModel.id == model_id))
            if m is None:
                raise errors.NoModelAvailable("requested model is not available")
            seen = set()
            while m is not None and m.id not in seen and len(ordered) < 4:
                ordered.append(m)
                seen.add(m.id)
                m = (
                    self.db.scalar(usable.where(AIModel.id == m.fallback_model_id))
                    if m.fallback_model_id
                    else None
                )
        else:
            ordered = list(
                self.db.scalars(usable.order_by(AIProvider.priority, AIModel.display_name)).unique()
            )
            default = get_settings().default_model
            if default:  # the configured default first, the rest keep their order
                ordered.sort(key=lambda m: m.model_key != default)
        if local_only:
            ordered = [m for m in ordered if m.provider.is_local]
        live = [m for m in ordered if not health.circuit_open(m.provider)]
        if not live:
            if extra and not ordered:
                need = ", ".join(sorted(c.value for c in extra))
                raise errors.NoModelAvailable(f"no available model supports: {need}")
            raise errors.NoModelAvailable(
                "no AI model is configured or reachable"
                if not ordered
                else "all candidate providers are temporarily failing"
            )
        return live

    def _adapter(self, provider: AIProvider) -> ProviderAdapter:
        t = self.transport_factory(provider) if self.transport_factory else None
        return build_adapter(provider, transport=t)

    def _request(self, model: AIModel, messages, system, max_tokens, effort) -> ChatRequest:
        mt = min(max_tokens, model.max_output_tokens) if model.max_output_tokens else max_tokens
        return ChatRequest(
            model=model.model_key, messages=messages, system=system, max_tokens=mt, effort=effort
        )

    def _log_usage(self, served: Served, user_id, device_id, operation: str) -> None:
        u = served.result.usage
        self.db.add(
            UsageLog(
                user_id=user_id,
                device_id=device_id,
                model_id=served.model.id,
                operation=operation,
                input_tokens=u.input_tokens,
                output_tokens=u.output_tokens,
                cost_usd=estimate_cost(served.model, u),
                latency_ms=served.latency_ms,
            )
        )

    # -- non-streaming ------------------------------------------------------------
    def chat(
        self,
        messages: list[ChatMessage],
        *,
        user_id,
        device_id=None,
        model_id: uuid.UUID | None = None,
        system: str | None = None,
        max_tokens: int = 16000,
        effort=None,
        local_only: bool = False,
        requires: frozenset[Capability] = frozenset(),
    ) -> Served:
        last: errors.GatewayError | None = None
        attempts = 0
        for model in self.candidates(model_id, local_only=local_only, extra=requires):
            provider = model.provider
            for n in range(self.max_attempts):
                attempts += 1
                t = time.perf_counter()
                adapter = None
                try:
                    adapter = self._adapter(provider)
                    result = adapter.chat(
                        self._request(model, messages, system, max_tokens, effort)
                    )
                except errors.GatewayError as exc:
                    last = exc
                    health.record_failure(provider, exc.code)
                    if exc.retryable and n + 1 < self.max_attempts:
                        self.sleep(self.backoff * 2**n)
                        continue
                    if exc.retryable or isinstance(exc, _FALLBACK_ON):
                        break  # next candidate model
                    raise
                finally:
                    if adapter is not None:
                        adapter.close()
                ms = int((time.perf_counter() - t) * 1000)
                health.record_success(provider, ms)
                served = Served(model, provider, result, attempts, ms)
                self._log_usage(served, user_id, device_id, "chat")
                return served
        raise last or errors.NoModelAvailable("no model could serve the request")

    # -- streaming ---------------------------------------------------------------
    def stream(
        self,
        messages: list[ChatMessage],
        *,
        user_id,
        device_id=None,
        model_id: uuid.UUID | None = None,
        system: str | None = None,
        max_tokens: int = 64000,
        effort=None,
        local_only: bool = False,
        requires: frozenset[Capability] = frozenset(),
    ) -> Iterator[StreamEvent | Served]:
        """Yields TextDelta events, then a final Served.

        Retries and fallback happen only before the first token: once text has reached the
        user, switching models silently would splice two different answers together.
        """
        last: errors.GatewayError | None = None
        attempts = 0
        for model in self.candidates(model_id, local_only=local_only, extra=requires):
            provider = model.provider
            for n in range(self.max_attempts):
                attempts += 1
                t = time.perf_counter()
                emitted = False
                adapter = None
                try:
                    adapter = self._adapter(provider)
                    req = self._request(model, messages, system, max_tokens, effort)
                    for ev in adapter.stream(req):
                        if isinstance(ev, TextDelta):
                            emitted = True
                            yield ev
                        elif isinstance(ev, StreamDone):
                            ms = int((time.perf_counter() - t) * 1000)
                            health.record_success(provider, ms)
                            served = Served(model, provider, ev.result, attempts, ms)
                            self._log_usage(served, user_id, device_id, "stream")
                            yield served
                            return
                except errors.GatewayError as exc:
                    last = exc
                    health.record_failure(provider, exc.code)
                    if emitted:
                        raise
                    if exc.retryable and n + 1 < self.max_attempts:
                        self.sleep(self.backoff * 2**n)
                        continue
                    if exc.retryable or isinstance(exc, _FALLBACK_ON):
                        break
                    raise
                finally:
                    if adapter is not None:
                        adapter.close()
        raise last or errors.NoModelAvailable("no model could serve the request")
