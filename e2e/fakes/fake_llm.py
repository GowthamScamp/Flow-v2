"""Scripted Ollama server for end-to-end tests.

It speaks the part of Ollama's HTTP API Flow uses -- /api/version, /api/tags,
/api/show, /api/ps, /api/generate (load and unload) and streaming /api/chat --
and follows a fixed script so every run is deterministic. A model is "loaded"
by its first request and takes LOAD_SECONDS to load, so the app's loading state
is visible; it stays loaded until a keep_alive of 0 unloads it.

Keywords in the latest user message steer it:

  slow   stream a long answer slowly (for Stop and streaming screenshots)
  think  emit thinking before the answer, when the request asks for thinking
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
import time
import uuid
from datetime import UTC, datetime, timedelta

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()
LOG: list[dict[str, object]] = []
#: Every load and unload, in order: what the app asked Ollama to keep in memory.
LOADS: list[dict[str, object]] = []

#: How long a model takes to load into memory on its first request.
LOAD_SECONDS = 1.5
CONTEXT_LENGTH = 32768
#: Two models: a text model, and one that also reads images.
MODELS = {
    "fake-model": ["completion", "tools", "thinking"],
    "fake-vision": ["completion", "tools", "thinking", "vision"],
}

#: model -> {"num_ctx": int, "expires_at": str}
LOADED: dict[str, dict[str, object]] = {}
_LOAD_LOCKS: dict[str, asyncio.Lock] = {}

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


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _expiry(keep_alive: object) -> str:
    """Ollama's expires_at for a keep_alive: far in the future when negative."""

    if isinstance(keep_alive, (int, float)) and keep_alive < 0:
        return "2318-01-01T00:00:00Z"
    seconds = 300.0
    if isinstance(keep_alive, (int, float)):
        seconds = float(keep_alive)
    elif isinstance(keep_alive, str):
        match = re.fullmatch(r"(-?\d+)([smh]?)", keep_alive.strip())
        if match:
            seconds = float(match.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600}[match.group(2)]
            if seconds < 0:
                return "2318-01-01T00:00:00Z"
    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def _unknown(model: str) -> JSONResponse:
    return JSONResponse({"error": f"model '{model}' not found"}, status_code=404)


async def _ensure_loaded(model: str, options: object, keep_alive: object) -> None:
    """Load ``model`` once, as Ollama does; a different num_ctx reloads it."""

    num_ctx = options.get("num_ctx") if isinstance(options, dict) else None
    num_ctx = int(num_ctx) if isinstance(num_ctx, int) else CONTEXT_LENGTH
    lock = _LOAD_LOCKS.setdefault(model, asyncio.Lock())
    async with lock:
        current = LOADED.get(model)
        if current is None or current["num_ctx"] != num_ctx:
            LOADS.append({"event": "load", "model": model, "num_ctx": num_ctx, "at": time.time()})
            await asyncio.sleep(LOAD_SECONDS)
        LOADED[model] = {"num_ctx": num_ctx, "expires_at": _expiry(keep_alive)}


@app.get("/api/version")
async def version() -> dict[str, str]:
    return {"version": "0.0.0-e2e"}


@app.get("/api/tags")
async def tags() -> dict[str, object]:
    return {
        "models": [
            {
                "name": name,
                "model": name,
                "modified_at": "2026-01-01T00:00:00Z",
                "size": 1_000_000,
                "details": {"family": "fake", "parameter_size": "1B", "quantization_level": "Q8_0"},
            }
            for name in MODELS
        ]
    }


@app.post("/api/show")
async def show(request: Request):  # noqa: ANN201 - returns either response type
    model = str((await request.json()).get("model") or "")
    if model not in MODELS:
        return _unknown(model)
    return {
        "capabilities": MODELS[model],
        "model_info": {"general.architecture": "fake", "fake.context_length": CONTEXT_LENGTH},
        "details": {"family": "fake", "parameter_size": "1B", "quantization_level": "Q8_0"},
    }


@app.get("/api/ps")
async def ps() -> dict[str, object]:
    return {
        "models": [
            {
                "name": name,
                "model": name,
                "size": 2_000_000_000,
                "size_vram": 0,
                "expires_at": state["expires_at"],
                "context_length": state["num_ctx"],
                "details": {"family": "fake", "parameter_size": "1B", "quantization_level": "Q8_0"},
            }
            for name, state in LOADED.items()
        ]
    }


@app.post("/api/generate")
async def generate(request: Request):  # noqa: ANN201 - returns either response type
    """Only the two calls Flow makes: load (no prompt) and unload (keep_alive 0)."""

    payload = await request.json()
    model = str(payload.get("model") or "")
    if model not in MODELS:
        return _unknown(model)
    keep_alive = payload.get("keep_alive")
    if keep_alive in (0, "0", "0s", "0m"):
        LOADED.pop(model, None)
        LOADS.append({"event": "unload", "model": model, "at": time.time()})
        return {"model": model, "created_at": _now(), "response": "", "done": True, "done_reason": "unload"}
    await _ensure_loaded(model, payload.get("options"), keep_alive)
    return {"model": model, "created_at": _now(), "response": "", "done": True, "done_reason": "load"}


def _line(message: dict[str, object], *, done: bool = False, **extra: object) -> str:
    body: dict[str, object] = {
        "model": "fake-model",
        "created_at": _now(),
        "message": {"role": "assistant", "content": "", **message},
        "done": done,
        **extra,
    }
    return json.dumps(body) + "\n"


def _done(prompt: int, completion: int) -> str:
    return _line({}, done=True, done_reason="stop", prompt_eval_count=prompt, eval_count=completion)


def _tool_call(name: str, args: dict[str, object]) -> list[str]:
    call = {"id": f"call_{uuid.uuid4().hex[:8]}", "function": {"index": 0, "name": name, "arguments": args}}
    return [_line({"tool_calls": [call]}), _done(10, 10)]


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


@app.post("/api/chat")
async def chat(request: Request):  # noqa: ANN201 - returns either response type
    payload = await request.json()
    model = str(payload.get("model") or "")
    if model not in MODELS:
        return _unknown(model)
    messages = payload.get("messages", [])
    tools = {t["function"]["name"] for t in payload.get("tools", []) or []}
    last_user = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
    text = _text(messages[last_user].get("content")) if last_user >= 0 else ""
    system = _text(messages[0].get("content")) if messages and messages[0].get("role") == "system" else ""
    rounds = sum(1 for m in messages[last_user + 1 :] if m.get("role") == "tool")
    options = payload.get("options") if isinstance(payload.get("options"), dict) else {}
    # repo_map: whether the coding agent was handed the code graph's repository map.
    LOG.append(
        {
            "model": model,
            "tools": sorted(tools),
            "rounds": rounds,
            "text": text[:200],
            "repo_map": "Repository map (from the code graph" in system,
            "think": payload.get("think"),
            "num_ctx": options.get("num_ctx"),
            "keep_alive": payload.get("keep_alive"),
            "images": sum(len(m.get("images") or []) for m in messages),
            "stream": payload.get("stream", True),
        }
    )
    lower = text.lower()
    research = _research_role(system, text, rounds)

    if "fail" in lower and research is None:
        return JSONResponse({"error": "simulated upstream failure"}, status_code=500)

    await _ensure_loaded(model, options, payload.get("keep_alive"))

    if payload.get("stream") is False:
        # Flow's read-ahead of an open conversation: one token, one object.
        prompt_tokens = sum(len(str(m.get("content") or "")) for m in messages) // 4
        return {
            "model": model,
            "created_at": _now(),
            "message": {"role": "assistant", "content": ""},
            "done": True,
            "done_reason": "length",
            "prompt_eval_count": prompt_tokens,
            "eval_count": 1,
        }

    async def gen():  # noqa: ANN202 - async generator of NDJSON lines
        prompt_tokens = sum(len(str(m.get("content") or "")) for m in messages) // 4
        if text == "Reply with OK.":
            # The connection test's inference probe.
            yield _line({"content": "OK"})
            yield _done(prompt_tokens, 1)
            return

        if isinstance(research, tuple):
            for part in _tool_call(*research):
                yield part
            return
        if isinstance(research, str):
            for offset in range(0, len(research), 48):
                yield _line({"content": research[offset : offset + 48]})
                await asyncio.sleep(0.005)
            yield _done(prompt_tokens, len(research) // 4)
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
                return

        if "web_search" in tools and "save_note" in tools:
            # A single agent loop that offers the research tools (not a pipeline role).
            steps = [*WORKER_STEPS, ("synthesize", {})]
            if rounds < len(steps):
                name, args = steps[rounds]
                for part in _tool_call(name, args):
                    yield part
                return
            report = (
                "# What is example.com?\n\n"
                "## Key findings\n\n"
                "- The domain example.com is reserved for illustrative use in documentation [1].\n\n"
                "## Confidence\n\nHigh: the page states it directly [1].\n\n"
                "## Sources\n[1] https://example.com"
            )
            for word in report.split(" "):
                yield _line({"content": word + " "})
                await asyncio.sleep(0.005)
            yield _done(prompt_tokens, len(report) // 4)
            return

        if "search_documents" in tools and "doc" in lower and rounds == 0:
            for part in _tool_call("search_documents", {"query": text[:200]}):
                yield part
            return

        if "think" in lower and payload.get("think"):
            for piece in ["Considering the question. ", "Weighing two options. ", "Settling on an answer."]:
                yield _line({"thinking": piece})
                await asyncio.sleep(0.05)

        body = ANSWER
        delay = 0.01
        if "benchmark20k" in lower:
            # A deterministic 20,000-token fixture, with the count reported by
            # this synthetic provider. Real-provider tokenization is not tested.
            body = "\n\n".join(" ".join(["token"] * 100) for _ in range(200))
            for offset in range(0, len(body), 256):
                yield _line({"content": body[offset : offset + 256]})
                await asyncio.sleep(0.015)
            yield _done(prompt_tokens, 20_000)
            return
        if "slow" in lower:
            body = " ".join(f"word{i}" for i in range(600))
            delay = 0.05
        words = body.split(" ")
        for i, word in enumerate(words):
            yield _line({"content": word if i == len(words) - 1 else word + " "})
            await asyncio.sleep(delay)
        yield _done(prompt_tokens, len(body) // 4)

    return StreamingResponse(gen(), media_type="application/x-ndjson")


@app.get("/log")
async def log() -> list[dict[str, object]]:
    return LOG


@app.get("/loads")
async def loads() -> list[dict[str, object]]:
    return LOADS


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8931, log_level="warning")
