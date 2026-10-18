"""Scripted OpenAI-compatible model server for end-to-end tests.

It speaks the streaming chat-completions protocol Flow's OpenAI-compatible
adapter uses, and follows a fixed script so every run is deterministic.
Keywords in the latest user message steer it:

  slow   stream a long answer slowly (for Stop and streaming screenshots)
  think  emit reasoning before the answer
  edit   in coding mode, finish with an edit_file call on hello.py (needs approval)
  note   in coding mode, finish by writing a new note file (always needs approval)
  doc    in chat mode, call search_documents first
  fail   answer with HTTP 500

Coding behaviour is chosen from the tools the request offers. The research
pipeline calls the model in several roles (router, planner, workers, reflector,
writer, judge), some concurrently, so those are answered by the role named in
the system prompt rather than by a fixed sequence of turns.

Usage: python fake_llm.py [port]
"""

from __future__ import annotations

import asyncio
import json
import re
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


def _text(content: object) -> str:
    """A message's text, whether sent as a string or as content parts."""

    if isinstance(content, list):
        return "".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    return str(content or "")


# Must be verbatim in the text the app extracts from the live page.
EXAMPLE_EXCERPT = "This domain is for use in documentation examples"

WORKER_STEPS: list[tuple[str, dict[str, object]]] = [
    ("web_search", {"query": "example domain reserved for documentation"}),
    ("fetch_page", {"url": "https://example.com"}),
    (
        "save_note",
        {
            "text": "example.com is reserved for use in documentation examples.",
            "source": "https://example.com",
            "excerpt": EXAMPLE_EXCERPT,
        },
    ),
]


# A research question with a file attached: the file holds this sentence.
FILE_EXCERPT = "The pilot cut ticket volume by 18 percent"


def _file_steps(reference: str) -> list[tuple[str, dict[str, object]]]:
    """A worker that answers from the user's attached file, as the prompt names it."""

    return [
        ("read_source", {"source": reference, "find": "ticket volume"}),
        (
            "save_note",
            {"text": "The pilot reduced ticket volume by 18%.", "source": reference, "excerpt": FILE_EXCERPT},
        ),
    ]


def _research_role(system: str, user: str, rounds: int) -> tuple[str, dict[str, object]] | str | None:
    """The scripted reply for a research pipeline role: a tool call, text, or None."""

    if "decide how a research assistant" in system:
        return json.dumps({"mode": "research", "questions": [], "reason": "needs sources"})
    if "plan a research investigation" in system:
        return json.dumps(
            {
                "brief": "Find what the example.com domain is for, from the page itself.",
                "sub_questions": ["What is the example.com domain used for?"],
            }
        )
    if "You are a research worker" in system:
        attached = re.search(r'source "(attachment:[0-9a-f]+)"', user)
        steps = _file_steps(attached.group(1)) if attached else WORKER_STEPS
        if rounds < len(steps):
            return steps[rounds]
        return "example.com is reserved for documentation examples; nothing is missing."
    if "review evidence" in system:
        return json.dumps({"saturated": True, "gaps": [], "contradictions": [], "weak": []})
    if "write a research report" in system:
        cited = re.search(r"^\[(\d+)\]", user, re.MULTILINE)
        n = cited.group(1) if cited else "1"
        if "(your file)" in user:
            return (
                "## Question\n\nWhat did the pilot change?\n\n"
                f"## Key findings\n\n- {FILE_EXCERPT} [{n}].\n\n"
                f"## Limitations and confidence\n\nMedium: one internal document [{n}].\n\n"
                "## Gaps and next steps\n\n- Which teams saw the largest drop in ticket volume?\n"
            )
        return (
            "## Question\n\nWhat is example.com used for?\n\n"
            "## Key findings\n\n"
            f"- The domain example.com is for use in documentation examples [{n}].\n\n"
            "## Evidence\n\n"
            "| Claim | Source | What the source says |\n"
            "|---|---|---|\n"
            f"| Reserved for documentation | [{n}] | {EXAMPLE_EXCERPT} |\n\n"
            "## Limitations and confidence\n\n"
            f"High: the page states that it is for use in documentation examples [{n}].\n\n"
            "## Gaps and next steps\n\nNone for this question."
        )
    if "check whether quoted evidence supports" in system:
        ids = [int(match) for match in re.findall(r"^Item (\d+)", user, re.MULTILINE)]
        return json.dumps({"verdicts": [{"id": item, "verdict": "supported"} for item in ids]})
    return None


@app.post("/v1/chat/completions")
async def completions(request: Request):  # noqa: ANN201 - returns either response type
    payload = await request.json()
    messages = payload.get("messages", [])
    tools = {t["function"]["name"] for t in payload.get("tools", []) or []}
    last_user = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
    text = _text(messages[last_user].get("content")) if last_user >= 0 else ""
    system = _text(messages[0].get("content")) if messages and messages[0].get("role") == "system" else ""
    rounds = sum(1 for m in messages[last_user + 1 :] if m.get("role") == "tool")
    # repo_map: whether the coding agent was handed the code graph's repository map.
    LOG.append(
        {
            "tools": sorted(tools),
            "rounds": rounds,
            "text": text[:200],
            "repo_map": "Repository map (from the code graph" in system,
        }
    )
    lower = text.lower()
    research = _research_role(system, text, rounds)

    if "fail" in lower and research is None and "flow_health_check" not in tools:
        return JSONResponse({"error": {"message": "simulated upstream failure", "type": "server_error"}}, status_code=500)

    async def gen():  # noqa: ANN202 - async generator of SSE frames
        prompt_tokens = sum(len(str(m.get("content") or "")) for m in messages) // 4
        if "flow_health_check" in tools:
            yield _chunk({"role": "assistant", "content": "OK"})
            yield _chunk({}, "stop")
            yield _usage(prompt_tokens, 1)
            yield "data: [DONE]\n\n"
            return

        if isinstance(research, tuple):
            for part in _tool_call(*research):
                yield part
            yield "data: [DONE]\n\n"
            return
        if isinstance(research, str):
            for offset in range(0, len(research), 48):
                yield _chunk({"role": "assistant", "content": research[offset : offset + 48]})
                await asyncio.sleep(0.005)
            yield _chunk({}, "stop")
            yield _usage(prompt_tokens, len(research) // 4)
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

        if "web_search" in tools and "save_note" in tools:
            # A single agent loop that offers the research tools (not a pipeline role).
            steps = [*WORKER_STEPS, ("synthesize", {})]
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
