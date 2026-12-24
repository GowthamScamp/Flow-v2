"""recall_memory — search what was said in earlier turns.

Recall used to be a fixed top-three injection on every turn, filtered to the
current session. The model could not ask for more, could not ask for something
different, and nothing ever crossed between conversations. Making it a tool
means retrieval happens because the model decided it was needed.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, ClassVar

from ... import config as config_module
from ..base import Tool, ToolContext, ToolResult

if TYPE_CHECKING:
    from ...memory.vector import Recollection

_MAX_LIMIT = 10
_DEFAULT_LIMIT = 5


#: How many times as many to ask for when some may have to be left out.
_SPARE = 4


async def _of_kept_tasks(found: list[Recollection], limit: int) -> list[Recollection]:
    """Leave out what was said in a task that is deleted, or in its undo window.

    Its memories go a while after it does. Quoting them in the meantime showed the
    user something they had just asked Flow to forget.
    """

    from ...memory.db import SessionStore

    store = await asyncio.to_thread(SessionStore, config_module.config.db_path)
    kept = await store.live_sessions(
        {str(item.metadata.get("session_id") or "") for item in found}
    )
    return [item for item in found if item.metadata.get("session_id") in kept][:limit]


class RecallMemoryTool(Tool):
    name = "recall_memory"
    description = (
        "Search earlier conversation turns for something previously discussed. "
        "Use it when the user refers back to something not in the visible "
        "history -- 'the approach we settled on', 'what I told you about my "
        "setup'. scope='session' (the default) searches this conversation; "
        "scope='all' searches every conversation."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "What to look for."},
            "scope": {
                "type": "string",
                "enum": ["session", "all"],
                "description": "Which conversations to search. Defaults to this one.",
            },
            "limit": {
                "type": "integer",
                "description": (
                    f"How many memories (1-{_MAX_LIMIT}, default {_DEFAULT_LIMIT})."
                ),
            },
        },
        "required": ["query"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.recall_memory is None:
            return ToolResult.failure(
                "no conversation memory is available for this run. Memory is "
                "switched off in Settings > Memory."
            )
        query = str(args.get("query") or "").strip()
        if not query:
            return ToolResult.failure("query must not be empty.")

        raw = args.get("limit")
        limit = (
            raw
            if isinstance(raw, int)
            and not isinstance(raw, bool)
            and 1 <= raw <= _MAX_LIMIT
            else _DEFAULT_LIMIT
        )
        # Widening to every conversation is explicit. Pulling another
        # conversation's contents in by default would be a surprise, and a
        # surprise about what the model knows is the worst kind.
        scope = str(args.get("scope") or "session")
        session_id = None if scope == "all" else ctx.session_id

        try:
            recalled = await ctx.recall_memory.recall(
                query,
                # Some of what is found may be from a deleted task (below).
                limit=limit if session_id else limit * _SPARE,
                session_id=session_id,
                # Library documents are search_documents' job. Returning one
                # here would present a document as something the user had said.
                # Excluded rather than requiring "conversation_turn": turns
                # written before that tag existed carry no source_type, and
                # requiring it made every one of them unfindable.
                exclude_source_type="document",
            )
            if session_id is None and recalled:
                recalled = await _of_kept_tasks(recalled, limit)
        except Exception as exc:
            return ToolResult.failure(f"memory recall failed: {exc}")

        if not recalled:
            return ToolResult.success(
                "Nothing in "
                f"{'any conversation' if scope == 'all' else 'this conversation'} "
                f"matched “{query}”."
            )

        lines = [f"{len(recalled)} earlier exchange(s):", ""]
        for item in recalled:
            lines.append(item.text)
            lines.append("")
        return ToolResult.success("\n".join(lines).rstrip())
