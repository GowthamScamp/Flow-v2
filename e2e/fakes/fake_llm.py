"""Scripted OpenAI-compatible model server for end-to-end tests.

It speaks the streaming chat-completions protocol open Friday's OpenAI-compatible
adapter uses, and follows a fixed script so every run is deterministic.
Keywords in the latest user message steer it:

  slow   stream a long answer slowly (for Stop and streaming screenshots)
  think  emit reasoning before the answer
  edit   in coding mode, finish with an edit_file call on hello.py (needs approval)
  note   in coding mode, finish by writing a new note file (always needs approval)
  doc    in chat mode, call search_documents first
  fail   answer with HTTP 500

Coding and research behaviour is chosen from the tools the request offers.

Usage: python fake_llm.py [port]
"""

from __future__ import annotations

import asyncio
import json
import sys
import uuid

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()
LOG: list[dict[str, object]] = []

ANSWER = """## Summary

Here is a **structured** answer with a few elements to check rendering:

1. First point with `inline code`
2. Second point with a [link](https://example.com)

```python
def greet(name: str) -> str:
    return f"Hello, {name}!"
```

```
a fenced block with no language
second line
```

| Column | Value |
|--------|-------|
| alpha  | 1     |
| beta   | 2     |

> A quoted line for good measure.
"""


@app.get("/v1/models")
async def models() -> dict[str, object]:
    return {"object": "list", "data": [{"id": "fake-model", "object": "model", "context_length": 32768}]}


def _chunk(delta: dict[str, object], finish: str | None = None) -> str:
    body = {
        "id": "chatcmpl-e2e",
        "object": "chat.completion.chunk",
        "model": "fake-model",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(body)}\n\n"


def _usage(prompt: int, completion: int) -> str:
    body = {
        "id": "chatcmpl-e2e",
        "object": "chat.completion.chunk",
        "model": "fake-model",
        "choices": [],
        "usage": {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion},
    }
    return f"data: {json.dumps(body)}\n\n"


def _tool_call(name: str, args: dict[str, object]) -> list[str]:
    call = {
        "index": 0,
        "id": f"call_{uuid.uuid4().hex[:8]}",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }
    return [_chunk({"role": "assistant", "content": None, "tool_calls": [call]}), _chunk({}, "tool_calls")]


@app.post("/v1/chat/completions")
async def completions(request: Request):  # noqa: ANN201 - returns either response type
    payload = await request.json()
    messages = payload.get("messages", [])
    tools = {t["function"]["name"] for t in payload.get("tools", []) or []}
    last_user = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
    text = str(messages[last_user].get("content") or "") if last_user >= 0 else ""
    rounds = sum(1 for m in messages[last_user + 1 :] if m.get("role") == "tool")
    LOG.append({"tools": sorted(tools), "rounds": rounds, "text": text[:200]})
    lower = text.lower()

    if "fail" in lower and "open_friday_health_check" not in tools:
        return JSONResponse({"error": {"message": "simulated upstream failure", "type": "server_error"}}, status_code=500)

    async def gen():  # noqa: ANN202 - async generator of SSE frames
        prompt_tokens = sum(len(str(m.get("content") or "")) for m in messages) // 4
        if "open_friday_health_check" in tools:
            yield _chunk({"role": "assistant", "content": "OK"})
            yield _chunk({}, "stop")
            yield _usage(prompt_tokens, 1)
            yield "data: [DONE]\n\n"
            return

        if "list_dir" in tools:
            script: list[tuple[str, dict[str, object]]] = [
                ("list_dir", {"path": "."}),
                ("read_file", {"file_path": "hello.py"}),
            ]
            if "note" in lower:
                # A new file every time, so the write always needs approval and
                # never fails on content an earlier run already changed.
                script.append(
                    (
                        "write_file",
                        {"file_path": f"note-{uuid.uuid4().hex[:8]}.md", "content": "# Note\n\nWritten by the scripted model.\n"},
                    )
                )
            elif "edit" in lower:
                script.append(
                    ("edit_file", {"file_path": "hello.py", "old_string": 'return "hi"', "new_string": 'return f"hi {name}"'})
                )
            if rounds < len(script):
                name, args = script[rounds]
                for part in _tool_call(name, args):
                    yield part
                yield "data: [DONE]\n\n"
                return

        if "web_search" in tools:
            steps: list[tuple[str, dict[str, object]]] = [
                ("web_search", {"query": "example domain reserved for documentation"}),
                ("fetch_page", {"url": "https://example.com"}),
                (
                    "save_note",
                    {
                        "text": "example.com is reserved for use in documentation examples.",
                        "source": "https://example.com",
                        # Must be verbatim in the text the app extracts from the live page.
                        "excerpt": "This domain is for use in documentation examples",
                    },
                ),
                ("synthesize", {}),
            ]
            if rounds < len(steps):
                name, args = steps[rounds]
                for part in _tool_call(name, args):
                    yield part
                yield "data: [DONE]\n\n"
                return
            report = (
                "# What is example.com?\n\n"
                "## Key findings\n\n"
                "- The domain example.com is reserved for illustrative use in documentation [1].\n\n"
                "## Confidence\n\nHigh: the page states it directly [1].\n\n"
                "## Sources\n[1] https://example.com"
            )
            for word in report.split(" "):
                yield _chunk({"role": "assistant", "content": word + " "})
                await asyncio.sleep(0.005)
            yield _chunk({}, "stop")
            yield _usage(prompt_tokens, len(report) // 4)
            yield "data: [DONE]\n\n"
            return

        if "search_documents" in tools and "doc" in lower and rounds == 0:
            for part in _tool_call("search_documents", {"query": text[:200]}):
                yield part
            yield "data: [DONE]\n\n"
            return

        if "think" in lower:
            for piece in ["Considering the question. ", "Weighing two options. ", "Settling on an answer."]:
                yield _chunk({"role": "assistant", "reasoning_content": piece})
                await asyncio.sleep(0.05)

        body = ANSWER
        delay = 0.01
        if "benchmark20k" in lower:
            # A deterministic 20,000-token fixture, with the count reported by
            # this synthetic provider. Real-provider tokenization is not tested.
            body = "\n\n".join(" ".join(["token"] * 100) for _ in range(200))
            for offset in range(0, len(body), 256):
                yield _chunk({"role": "assistant", "content": body[offset:offset + 256]})
                await asyncio.sleep(0.015)
            yield _chunk({}, "stop")
            yield _usage(prompt_tokens, 20_000)
            yield "data: [DONE]\n\n"
            return
        if "slow" in lower:
            body = " ".join(f"word{i}" for i in range(600))
            delay = 0.05
        words = body.split(" ")
        for i, word in enumerate(words):
            yield _chunk({"role": "assistant", "content": word if i == len(words) - 1 else word + " "})
            await asyncio.sleep(delay)
        yield _chunk({}, "stop")
        yield _usage(prompt_tokens, len(body) // 4)
        yield "data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/log")
async def log() -> list[dict[str, object]]:
    return LOG


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8931, log_level="warning")
