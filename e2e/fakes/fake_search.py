"""Stand-in SearXNG and Perplexica endpoints for end-to-end tests.

Usage: python fake_search.py [port]
"""

from __future__ import annotations

import sys

import uvicorn
from fastapi import FastAPI, Request

app = FastAPI()
CALLS: list[dict[str, object]] = []

RESULT = {
    "url": "https://example.com/",
    "title": "Example Domain",
    "content": "This domain is for use in documentation examples.",
}


@app.get("/search")
async def searxng(q: str = "", format: str = "") -> dict[str, object]:  # noqa: A002 - SearXNG's parameter name
    CALLS.append({"engine": "searxng", "q": q, "format": format})
    return {"query": q, "results": [RESULT]}


@app.post("/api/search")
async def perplexica(request: Request) -> dict[str, object]:
    body = await request.json()
    CALLS.append({"engine": "perplexica", **{k: body.get(k) for k in ("query", "sources", "systemInstructions")}})
    return {
        "message": "example.com is reserved for documentation [1].",
        "sources": [{"content": RESULT["content"], "metadata": {"url": RESULT["url"], "title": RESULT["title"]}}],
    }


@app.get("/calls")
async def calls() -> list[dict[str, object]]:
    return CALLS


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8932, log_level="warning")
