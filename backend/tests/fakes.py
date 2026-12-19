"""Wire-level fakes of provider APIs (Anthropic Messages, OpenAI Chat Completions).

They exercise the real adapters, the real SDK and real HTTP parsing; only the network hop
is replaced. No test claims that a real provider answered.
"""

import json

import httpx2 as httpx


def _sse(events: list[tuple[str | None, dict | str]]) -> bytes:
    out = []
    for name, data in events:
        payload = data if isinstance(data, str) else json.dumps(data)
        out.append((f"event: {name}\n" if name else "") + f"data: {payload}\n\n")
    return "".join(out).encode()


class FakeAnthropic:
    def __init__(
        self,
        reply="Bonjour ! Je suis Claude.",
        model="claude-opus-5-5",
        fail_with: int | None = None,
        refuse=False,
    ):
        self.reply, self.model, self.fail_with, self.refuse = reply, model, fail_with, refuse
        self.requests: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if self.fail_with:
            return httpx.Response(
                self.fail_with,
                json={"type": "error", "error": {"type": "api_error", "message": "boom"}},
            )
        if path.endswith("/v1/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "type": "model",
                            "id": self.model,
                            "display_name": "Claude Opus 5.5",
                            "created_at": "2026-10-01T00:00:00Z",
                            "max_input_tokens": 1_000_000,
                            "max_tokens": 128_000,
                            "capabilities": {
                                "image_input": {"supported": True},
                                "pdf_input": {"supported": True},
                            },
                        }
                    ],
                    "has_more": False,
                    "first_id": self.model,
                    "last_id": self.model,
                },
            )
        if path.endswith("/v1/messages"):
            body = json.loads(request.content)
            self.requests.append({"body": body, "headers": dict(request.headers)})
            words = self.reply.split(" ")
            chunks = [w + (" " if i < len(words) - 1 else "") for i, w in enumerate(words)]
            stop = "refusal" if self.refuse else "end_turn"
            ev = [
                (
                    "message_start",
                    {
                        "type": "message_start",
                        "message": {
                            "id": "msg_1",
                            "type": "message",
                            "role": "assistant",
                            "model": self.model,
                            "content": [],
                            "stop_reason": None,
                            "stop_sequence": None,
                            "usage": {"input_tokens": 12, "output_tokens": 1},
                        },
                    },
                ),
                (
                    "content_block_start",
                    {
                        "type": "content_block_start",
                        "index": 0,
                        "content_block": {"type": "text", "text": ""},
                    },
                ),
            ]
            ev += [
                (
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": 0,
                        "delta": {"type": "text_delta", "text": c},
                    },
                )
                for c in chunks
            ]
            ev += [
                ("content_block_stop", {"type": "content_block_stop", "index": 0}),
                (
                    "message_delta",
                    {
                        "type": "message_delta",
                        "delta": {"stop_reason": stop, "stop_sequence": None},
                        "usage": {"output_tokens": len(chunks)},
                    },
                ),
                ("message_stop", {"type": "message_stop"}),
            ]
            return httpx.Response(
                200, content=_sse(ev), headers={"content-type": "text/event-stream"}
            )
        return httpx.Response(404, json={"error": {"message": "not found"}})

    @property
    def transport(self):
        return httpx.MockTransport(self.handler)


class FakeOpenAI:
    def __init__(
        self,
        reply="Salut, modèle local ici.",
        model="qwen3:4b",
        fail_with: int | None = None,
        timeout=False,
        fail_times: int = 0,
    ):
        self.reply, self.model = reply, model
        self.fail_with, self.timeout, self.fail_times = fail_with, timeout, fail_times
        self.calls = 0
        self.requests: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.timeout:
            raise httpx.ReadTimeout("timed out", request=request)
        if self.fail_with and (self.fail_times == 0 or self.calls <= self.fail_times):
            return httpx.Response(self.fail_with, json={"error": {"message": "upstream error"}})
        path = request.url.path
        if path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [{"id": self.model, "object": "model", "owned_by": "library"}],
                },
            )
        if path.endswith("/chat/completions"):
            body = json.loads(request.content)
            self.requests.append(body)
            if not body.get("stream"):
                return httpx.Response(
                    200,
                    json={
                        "id": "c1",
                        "model": self.model,
                        "choices": [
                            {
                                "index": 0,
                                "finish_reason": "stop",
                                "message": {"role": "assistant", "content": self.reply},
                            }
                        ],
                        "usage": {"prompt_tokens": 9, "completion_tokens": 5},
                    },
                )
            words = self.reply.split(" ")
            ev = [
                (
                    None,
                    {
                        "id": "c1",
                        "model": self.model,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {"content": w + (" " if i < len(words) - 1 else "")},
                                "finish_reason": None,
                            }
                        ],
                    },
                )
                for i, w in enumerate(words)
            ]
            ev.append(
                (
                    None,
                    {
                        "id": "c1",
                        "model": self.model,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    },
                )
            )
            ev.append(
                (
                    None,
                    {
                        "id": "c1",
                        "model": self.model,
                        "choices": [],
                        "usage": {"prompt_tokens": 9, "completion_tokens": len(words)},
                    },
                )
            )
            ev.append((None, "[DONE]"))
            return httpx.Response(
                200, content=_sse(ev), headers={"content-type": "text/event-stream"}
            )
        return httpx.Response(404, json={"error": {"message": "not found"}})

    @property
    def transport(self):
        return httpx.MockTransport(self.handler)
