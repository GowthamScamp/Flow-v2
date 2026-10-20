"""A scripted Ollama server for tests, served through ``httpx.MockTransport``.

It keeps the state the runtime cares about -- whether the server answers,
which models are loaded with which context -- and records every request, so
a test can assert what Flow asked Ollama to do and in what order.
"""

from __future__ import annotations

import json
from typing import Any

import httpx


class FakeOllama:
    def __init__(self, *, running: bool = True, models: tuple[str, ...] = ("m",)):
        self.running = running
        self.models = set(models)
        #: model -> num_ctx it was loaded with.
        self.loaded: dict[str, int] = {}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.load_status = 200
        self.load_error = ""

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport())

    def paths(self, method: str | None = None) -> list[str]:
        return [path for verb, path, _ in self.calls if method in {None, verb}]

    def bodies(self, path: str) -> list[dict[str, Any]]:
        return [body for _, called, body in self.calls if called == path]

    async def handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        self.calls.append((request.method, request.url.path, body))
        if not self.running:
            raise httpx.ConnectError("connection refused", request=request)
        path = request.url.path
        if path == "/api/version":
            return httpx.Response(200, json={"version": "0.0.0-test"})
        if path == "/api/ps":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": name,
                            "model": name,
                            "size": 2_000,
                            "size_vram": 0,
                            "context_length": num_ctx,
                            "expires_at": "2318-01-01T00:00:00Z",
                        }
                        for name, num_ctx in self.loaded.items()
                    ]
                },
            )
        if path == "/api/generate":
            model = str(body.get("model"))
            if body.get("keep_alive") == 0:
                self.loaded.pop(model, None)
                return httpx.Response(200, json={"done": True, "done_reason": "unload"})
            if model not in self.models:
                return httpx.Response(404, json={"error": f"model '{model}' not found"})
            if self.load_status >= 400:
                return httpx.Response(self.load_status, json={"error": self.load_error})
            options = body.get("options") or {}
            self.loaded[model] = int(options.get("num_ctx") or 4096)
            return httpx.Response(200, json={"done": True, "done_reason": "load"})
        if path == "/api/chat":
            model = str(body.get("model"))
            options = body.get("options") or {}
            self.loaded[model] = int(options.get("num_ctx") or 4096)
            final = {
                "message": {
                    "role": "assistant",
                    "content": "" if body.get("stream") is False else "ok",
                },
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 42,
                "eval_count": 1,
            }
            if body.get("stream") is False:
                return httpx.Response(200, json=final)
            return httpx.Response(200, content=json.dumps(final) + "\n")
        return httpx.Response(404, json={"error": "unknown path"})
