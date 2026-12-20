"""Claude models through the official Anthropic Python SDK."""

from collections.abc import Iterator

import anthropic

from app.ai_gateway import errors
from app.ai_gateway.types import (
    ChatMessage,
    ChatRequest,
    ChatResult,
    DocumentPart,
    ImagePart,
    ModelInfo,
    StreamDone,
    StreamEvent,
    TextDelta,
    Usage,
)
from app.models.enums import Capability as C

# Models that accept server-side refusal fallbacks (beta server-side-fallback-2026-07-01).
_FALLBACK_MODELS = {
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


def _content(m: ChatMessage):
    if not m.parts:
        return m.content
    blocks: list[dict] = []
    for p in m.parts:
        if isinstance(p, ImagePart):
            src = {"type": "base64", "media_type": p.media_type, "data": p.data_b64}
            blocks.append({"type": "image", "source": src})
        elif isinstance(p, DocumentPart):
            src = {"type": "base64", "media_type": p.media_type, "data": p.data_b64}
            blocks.append({"type": "document", "source": src, "title": p.title[:200]})
    if m.content:
        blocks.append({"type": "text", "text": m.content})
    return blocks


def _supported(caps, name: str) -> bool:
    item = getattr(caps, name, None) if caps is not None else None
    return bool(item is not None and getattr(item, "supported", False))


class AnthropicAdapter:
    name = "anthropic"

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str | None = None,
        timeout: float = 120.0,
        config: dict | None = None,
        http_client=None,
    ):
        if not api_key:
            raise errors.ProviderAuthError("missing API key", provider=self.name)
        self.config = config or {}
        # max_retries=0: the gateway router owns retries and cross-provider fallback.
        self.client = anthropic.Anthropic(
            api_key=api_key,
            base_url=base_url or None,
            timeout=timeout,
            max_retries=0,
            http_client=http_client,
        )

    def close(self) -> None:
        self.client.close()

    # -- errors -------------------------------------------------------------
    def _map(self, exc: Exception) -> errors.GatewayError:
        p = self.name
        match exc:
            case anthropic.APITimeoutError():
                return errors.ProviderTimeout("request timed out", provider=p)
            case anthropic.APIConnectionError():
                return errors.ProviderUnavailable("connection failed", provider=p)
            case anthropic.AuthenticationError() | anthropic.PermissionDeniedError():
                return errors.ProviderAuthError("invalid or unauthorized API key", provider=p)
            case anthropic.NotFoundError():
                return errors.ProviderNotFound("model not found", provider=p)
            case anthropic.RateLimitError():
                return errors.ProviderRateLimited("rate limited", provider=p)
            case anthropic.BadRequestError():
                return errors.ProviderBadRequest(exc.message, provider=p)
            case anthropic.APIStatusError() if exc.status_code >= 500:
                return errors.ProviderUnavailable(f"server error {exc.status_code}", provider=p)
            case anthropic.APIStatusError():
                return errors.GatewayError(f"API error {exc.status_code}", provider=p)
        return errors.GatewayError(str(exc), provider=p)

    # -- discovery ------------------------------------------------------------
    def list_models(self) -> list[ModelInfo]:
        try:
            out = []
            for m in self.client.models.list():
                caps = {C.text, C.streaming, C.code, C.tool_calling}
                if _supported(m.capabilities, "image_input"):
                    caps.add(C.vision)
                if _supported(m.capabilities, "pdf_input"):
                    caps.add(C.documents)
                out.append(
                    ModelInfo(
                        key=m.id,
                        display_name=m.display_name,
                        capabilities=frozenset(caps),
                        context_window=getattr(m, "max_input_tokens", None),
                        max_output_tokens=getattr(m, "max_tokens", None),
                    )
                )
            return out
        except anthropic.APIError as exc:
            raise self._map(exc) from exc

    # -- generation -----------------------------------------------------------
    def _params(self, req: ChatRequest) -> dict:
        params: dict = {
            "model": req.model,
            "max_tokens": req.max_tokens,
            "messages": [{"role": m.role, "content": _content(m)} for m in req.messages],
        }
        if req.system:
            params["system"] = req.system
        if req.effort:
            params["output_config"] = {"effort": req.effort}
        if req.model in _FALLBACK_MODELS and self.config.get("refusal_fallbacks", True):
            params["betas"] = [_FALLBACK_BETA]
            params["fallbacks"] = "default"
        return params

    def _result(self, msg) -> ChatResult:
        if msg.stop_reason == "refusal":
            raise errors.ProviderRefused("the model declined this request", provider=self.name)
        text = "".join(b.text for b in msg.content if b.type == "text")
        return ChatResult(
            text=text,
            usage=Usage(msg.usage.input_tokens or 0, msg.usage.output_tokens or 0),
            stop_reason=msg.stop_reason,
            model=msg.model,
        )

    def chat(self, req: ChatRequest) -> ChatResult:
        # Streaming under the hood avoids HTTP timeouts on long outputs.
        events = list(self.stream(req))
        return events[-1].result

    def stream(self, req: ChatRequest) -> Iterator[StreamEvent]:
        try:
            with self.client.beta.messages.stream(**self._params(req)) as s:
                for text in s.text_stream:
                    yield TextDelta(text)
                yield StreamDone(self._result(s.get_final_message()))
        except anthropic.APIError as exc:
            raise self._map(exc) from exc
