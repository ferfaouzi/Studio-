from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Literal, Protocol

from app.models.enums import Capability

Role = Literal["user", "assistant"]


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str


@dataclass(frozen=True)
class ChatRequest:
    model: str  # provider-side model key
    messages: list[ChatMessage]
    system: str | None = None
    max_tokens: int = 16000
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True)
class ChatResult:
    text: str
    usage: Usage
    stop_reason: str | None
    model: str  # model that actually served the request (may differ after a fallback)


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class StreamDone:
    result: ChatResult


StreamEvent = TextDelta | StreamDone


@dataclass(frozen=True)
class ModelInfo:
    key: str
    display_name: str
    capabilities: frozenset[Capability]
    context_window: int | None = None
    max_output_tokens: int | None = None
    raw: dict = field(default_factory=dict)


class ProviderAdapter(Protocol):
    """Every provider implements this. Adapters never retry: the router owns retries/fallback."""

    def list_models(self) -> list[ModelInfo]: ...

    def chat(self, req: ChatRequest) -> ChatResult: ...

    def stream(self, req: ChatRequest) -> Iterator[StreamEvent]: ...

    def close(self) -> None: ...
