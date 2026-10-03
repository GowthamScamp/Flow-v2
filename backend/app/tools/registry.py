"""
The tool registry: holds the tools available in the current mode, advertises
their schemas to the model, and dispatches a tool call by name.

Dispatch is the single choke point where a model's raw tool call meets a real
executor, so it does the defensive work in one place: parse the JSON arguments
without throwing, validate them against the tool's schema, and turn any problem
into a ``ToolResult.failure`` the loop can hand back to the model. A malformed or
hallucinated call therefore becomes a correctable observation, never a crash.
"""

from __future__ import annotations

import json
from typing import Any

from .base import (
    ApprovalRequest,
    CiteDocumentCallback,
    FileChangeCallback,
    PersistSourceCallback,
    Tool,
    ToolContext,
    ToolOutputCallback,
    ToolResult,
)
from .validate import validate_against_schema

_MAX_RAW_ARGUMENT_BYTES = 2 * 1024 * 1024


class ToolRegistry:
    def __init__(self, ctx: ToolContext | None = None) -> None:
        self._tools: dict[str, Tool] = {}
        self._ctx = ctx or ToolContext()

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def schemas(self) -> list[dict[str, Any]]:
        """Advertised signatures for every registered tool, for the model."""
        return [t.schema() for t in self._tools.values()]

    def set_output_callback(self, callback: ToolOutputCallback | None) -> None:
        self._ctx.emit_output = callback

    def set_file_change_callback(self, callback: FileChangeCallback | None) -> None:
        self._ctx.record_file_change = callback

    def set_persist_source_callback(
        self, callback: PersistSourceCallback | None
    ) -> None:
        self._ctx.persist_source = callback

    def set_cite_document_callback(self, callback: CiteDocumentCallback | None) -> None:
        self._ctx.cite_document = callback

    @property
    def current_tool_call_id(self) -> str | None:
        """The model tool invocation currently executing, if any."""
        return self._ctx.current_tool_call_id

    async def dispatch(
        self, name: str, raw_arguments: str, *, tool_call_id: str | None = None
    ) -> ToolResult:
        """Run the named tool with raw (string) JSON arguments.

        Never raises for a bad call — the failure is returned so the loop feeds
        it back to the model.
        """
        tool = self._tools.get(name)
        if tool is None:
            available = ", ".join(self._tools) or "(none)"
            return ToolResult.failure(
                f"unknown tool '{name}'. Available tools: {available}."
            )

        if len((raw_arguments or "").encode("utf-8")) > _MAX_RAW_ARGUMENT_BYTES:
            return ToolResult.failure("tool arguments exceeded the 2 MiB limit")
        parsed = _parse_arguments(raw_arguments)
        if not parsed.ok:
            return ToolResult.failure(parsed.error or "invalid tool arguments")

        errors = validate_against_schema(tool.schema()["parameters"], parsed.value)
        if errors:
            detail = "; ".join(f"{e.path}: {e.message}" for e in errors)
            return ToolResult.failure(
                f"arguments did not match {name}'s schema — {detail}. "
                "Fix the arguments and call the tool again."
            )

        capability = _TOOL_CAPABILITIES.get(name)
        decision = (
            self._ctx.permission_policy.get(capability)
            if capability and self._ctx.permission_policy
            else None
        )
        if decision == "deny":
            return ToolResult.failure(
                f"{name} refused: the '{capability}' capability is denied for "
                f"this workspace."
            )
        # Mutating/executing tools perform their contextual approval in the
        # shared gates, where diffs and command details are available. Reads and
        # integrations without a later gate are confirmed here.
        if decision == "ask" and name not in _GATED_TOOLS:
            summary, detail = _approval_text(name, capability, parsed.value)
            approval = await self._ctx.approve(
                ApprovalRequest(
                    kind=capability or "tool",
                    summary=summary,
                    detail=detail,
                    tool_call_id=tool_call_id,
                )
            )
            if not approval.approved:
                return ToolResult.failure(
                    f"{name} was not approved for the '{capability}' capability."
                )

        previous_call_id = self._ctx.current_tool_call_id
        previous_name = self._ctx.current_tool_name
        self._ctx.current_tool_call_id = tool_call_id
        self._ctx.current_tool_name = name
        try:
            return await tool.execute(parsed.value, self._ctx)
        except Exception as exc:  # a tool bug shouldn't kill the turn
            return ToolResult.failure(f"{name} raised an unexpected error: {exc}")
        finally:
            self._ctx.current_tool_call_id = previous_call_id
            self._ctx.current_tool_name = previous_name


def _approval_text(
    name: str, capability: str | None, args: dict[str, Any]
) -> tuple[str, str]:
    """What an ungated approval asks, in terms of what will actually happen.

    "Allow web_search for this action" asked the user to approve a request they
    could not see. A network call is the one ask where the exact query or URL is
    the thing being decided on.
    """

    if name == "web_search":
        query = str(args.get("query", "")).strip()[:500]
        return (
            f"Search the web for “{query}”" if query else "Search the web",
            "The query is sent to the configured search service.",
        )
    if name == "fetch_page":
        url = str(args.get("url", "")).strip()[:2_000]
        return (
            f"Read {url}" if url else "Read a web page",
            "open Friday fetches this page from its site.",
        )
    return (
        f"Allow {name} for this action",
        f"This tool requires the '{capability}' capability.",
    )


class _Parsed:
    __slots__ = ("error", "ok", "value")

    def __init__(self, ok: bool, value: dict[str, Any], error: str | None) -> None:
        self.ok = ok
        self.value = value
        self.error = error


def _parse_arguments(raw: str) -> _Parsed:
    """Parse a model-emitted JSON argument string into a dict, tolerantly.

    An empty string means "no arguments" ({}). Anything that isn't a JSON object
    is an error the model can correct.
    """
    if raw is None or not raw.strip():
        return _Parsed(True, {}, None)
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, RecursionError) as exc:
        return _Parsed(False, {}, f"tool arguments were not valid JSON: {exc}")
    if not isinstance(value, dict):
        return _Parsed(False, {}, "tool arguments must be a JSON object")
    return _Parsed(True, value, None)


_TOOL_CAPABILITIES = {
    "list_dir": "filesystem_read",
    "read_file": "filesystem_read",
    "search_code": "filesystem_read",
    # Fixed argv against the user-pinned local graphify binary, reading a
    # workspace artifact (graphify-out/graph.json) — read-only, not shell or
    # code execution.
    "code_graph": "filesystem_read",
    "write_file": "filesystem_write",
    "edit_file": "filesystem_write",
    "run_command": "shell_commands",
    "run_tests": "code_execution",
    "web_search": "external_apis",
    "fetch_page": "external_apis",
    # Chat-mode retrieval. Both read only what the user themselves put into the
    # app -- their own documents and their own past turns -- and neither touches
    # the workspace or the network, so they sit with the other reads.
    "search_documents": "filesystem_read",
    "recall_memory": "filesystem_read",
}

_GATED_TOOLS = {"write_file", "edit_file", "run_command", "run_tests"}
