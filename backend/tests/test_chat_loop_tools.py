"""Chat mode registers retrieval tools only when there is something to retrieve.

A tool the model can see but that can never succeed is worse than no tool: it
spends a turn calling it and gets an error back. So the library and memory tools
appear only when semantic memory is actually available.
"""

from __future__ import annotations

import pytest

from app.agent.factory import build_general_loop
from app.prompts.sections import GENERAL_ASSISTANCE


class _StubLibrary:
    async def search(self, query, *, limit=5):
        return []


class _StubMemory:
    async def recall(self, query, limit=3, *, session_id=None, source_type=None):
        return []


def _names(loop) -> list[str]:
    return [schema["name"] for schema in loop._tools.schemas()]


@pytest.mark.usefixtures("scripted_headless")
def test_chat_has_no_tools_when_memory_is_off():
    # The original behaviour, preserved: with nothing indexed and no memory,
    # the model should answer from what it knows rather than fish.
    assert _names(build_general_loop()) == []


@pytest.mark.usefixtures("scripted_headless")
def test_chat_gains_retrieval_when_a_library_is_available():
    loop = build_general_loop(
        library=_StubLibrary(), memory=_StubMemory(), session_id="s1"
    )

    assert _names(loop) == ["search_documents", "recall_memory"]


@pytest.mark.usefixtures("scripted_headless")
def test_only_the_tool_that_has_a_backing_store_is_registered():
    documents_only = build_general_loop(library=_StubLibrary())
    memory_only = build_general_loop(memory=_StubMemory(), session_id="s1")

    assert _names(documents_only) == ["search_documents"]
    assert _names(memory_only) == ["recall_memory"]


@pytest.mark.usefixtures("scripted_headless")
def test_the_session_reaches_the_tools_that_need_it():
    # recall_memory scopes to the current conversation by default; without the
    # id it would silently search every conversation instead.
    loop = build_general_loop(memory=_StubMemory(), session_id="s1")

    assert loop._tools._ctx.session_id == "s1"


def _prompt(loop) -> str:
    return loop._history[0].content or ""


@pytest.mark.usefixtures("scripted_headless")
def test_the_prompt_tells_the_model_the_library_exists():
    without = _prompt(build_general_loop())
    with_library = _prompt(build_general_loop(library=_StubLibrary()))

    assert "search_documents" not in without
    assert "search_documents" in with_library
    # And the general framing is not lost when retrieval is added.
    assert GENERAL_ASSISTANCE.split("\n")[0] in with_library
