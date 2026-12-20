"""Any server speaking the OpenAI Chat Completions protocol.

Covers OpenAI, and local runtimes: Ollama (http://localhost:11434/v1), LM Studio,
llama.cpp server, vLLM; plus Mistral, Groq, OpenRouter and similar hosted APIs.
"""

import json
from collections.abc import Iterator

import httpx2 as httpx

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


def _content(m: ChatMessage):
    """Images use the image_url data-URL form; PDFs are sent as their extracted text,
    since the Chat Completions protocol has no portable document input."""
    if not m.parts:
        return m.content
    docs = [p for p in m.parts if isinstance(p, DocumentPart)]
    text = "".join(f"[Document: {d.title}]\n{d.text}\n[/Document]\n\n" for d in docs)
    text += m.content
    images = [p for p in m.parts if isinstance(p, ImagePart)]
    if not images:
        return text
    blocks: list[dict] = [
        {"type": "image_url", "image_url": {"url": f"data:{p.media_type};base64,{p.data_b64}"}}
        for p in images
    ]
    if text:
        blocks.append({"type": "text", "text": text})
    return blocks


class OpenAICompatAdapter:
    name = "openai_compat"

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str | None,
        timeout: float = 120.0,
        config: dict | None = None,
        transport=None,
    ):
        if not base_url:
            raise errors.ProviderBadRequest("base_url is required", provider=self.name)
        self.config = config or {}
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.client = httpx.Client(
            base_url=base_url.rstrip("/") + "/",
            headers=headers,
            timeout=httpx.Timeout(timeout, connect=10.0),
            transport=transport,
        )

    def close(self) -> None:
        self.client.close()

    def _raise_for(self, r: httpx.Response) -> None:
        if r.is_success:
            return
        p, s = self.name, r.status_code
        try:
            detail = r.json().get("error", {})
            detail = detail.get("message") if isinstance(detail, dict) else str(detail)
        except Exception:
            detail = None
        msg = detail or f"HTTP {s}"
        if s in (401, 403):
            raise errors.ProviderAuthError(msg, provider=p)
        if s == 404:
            raise errors.ProviderNotFound(msg, provider=p)
        if s == 429:
            raise errors.ProviderRateLimited(msg, provider=p)
        if s >= 500:
            raise errors.ProviderUnavailable(msg, provider=p)
        raise errors.ProviderBadRequest(msg, provider=p)

    def _send(self, method: str, url: str, **kw) -> httpx.Response:
        try:
            r = self.client.request(method, url, **kw)
        except httpx.TimeoutException as exc:
            raise errors.ProviderTimeout("request timed out", provider=self.name) from exc
        except httpx.TransportError as exc:
            raise errors.ProviderUnavailable("connection failed", provider=self.name) from exc
        self._raise_for(r)
        return r

    def list_models(self) -> list[ModelInfo]:
        data = self._send("GET", "models").json().get("data", [])
        extra = {C(c) for c in self.config.get("model_capabilities", []) if c in C.__members__}
        return [
            ModelInfo(
                key=m["id"],
                display_name=m.get("name") or m["id"],
                capabilities=frozenset({C.text, C.streaming, *extra}),
                raw=m,
            )
            for m in data
        ]

    def _body(self, req: ChatRequest, stream: bool) -> dict:
        messages = [{"role": "system", "content": req.system}] if req.system else []
        messages += [{"role": m.role, "content": _content(m)} for m in req.messages]
        body = {
            "model": req.model,
            "messages": messages,
            "max_tokens": req.max_tokens,
            "stream": stream,
        }
        if stream:
            body["stream_options"] = {"include_usage": True}
        return body

    def chat(self, req: ChatRequest) -> ChatResult:
        d = self._send("POST", "chat/completions", json=self._body(req, False)).json()
        choice = d["choices"][0]
        u = d.get("usage") or {}
        return ChatResult(
            text=choice["message"].get("content") or "",
            usage=Usage(u.get("prompt_tokens", 0), u.get("completion_tokens", 0)),
            stop_reason=choice.get("finish_reason"),
            model=d.get("model", req.model),
        )

    def stream(self, req: ChatRequest) -> Iterator[StreamEvent]:
        parts: list[str] = []
        usage, stop, model = Usage(), None, req.model
        try:
            with self.client.stream("POST", "chat/completions", json=self._body(req, True)) as r:
                if not r.is_success:
                    r.read()
                    self._raise_for(r)
                for line in r.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    model = chunk.get("model", model)
                    if chunk.get("usage"):
                        u = chunk["usage"]
                        usage = Usage(u.get("prompt_tokens", 0), u.get("completion_tokens", 0))
                    for ch in chunk.get("choices", []):
                        delta = (ch.get("delta") or {}).get("content")
                        if delta:
                            parts.append(delta)
                            yield TextDelta(delta)
                        stop = ch.get("finish_reason") or stop
        except httpx.TimeoutException as exc:
            raise errors.ProviderTimeout("request timed out", provider=self.name) from exc
        except httpx.TransportError as exc:
            raise errors.ProviderUnavailable("connection failed", provider=self.name) from exc
        yield StreamDone(ChatResult("".join(parts), usage, stop, model))
