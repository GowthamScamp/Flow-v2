"""edit_file's edits[]: several replacements in one call (3.0, after Pi's edit tool).

Ported from Pi v1.5.2's edit-tool cases: each edit is matched against the file
as it was, must be found once, must not overlap another, and all of them land as
one change or none does. HarnessFlags.multi_edit, on since it was measured.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.agent.factory import build_coding_loop
from app.agent.flags import BARE_LOOP, HarnessFlags
from app.llm.mock_client import MockLLMClient
from app.sandbox.local_sandbox import LocalSandbox
from app.tools.base import (
    ApprovalDecision,
    ApprovalMode,
    ApprovalRequest,
    ToolContext,
    ToolResult,
)
from app.tools.code.all import coding_tools
from app.tools.code.edit_file import USERS_VERSION, EditFileTool, MultiEditFileTool
from app.tools.registry import ToolRegistry

SOURCE = "def first():\n    return 1\n\n\ndef second():\n    return 2\n"


def _registry(tmp_path: Path, *, exact: bool = False) -> ToolRegistry:
    registry = ToolRegistry(
        ToolContext(workspace_dir=str(tmp_path), approval_mode=ApprovalMode.FULL)
    )
    registry.context.exact_edits_only = exact
    registry.register(MultiEditFileTool())
    return registry


async def _edit(registry: ToolRegistry, **arguments: Any) -> ToolResult:
    return await registry.dispatch("edit_file", json.dumps(arguments))


def _pair(old: str, new: str) -> dict[str, str]:
    return {"old_string": old, "new_string": new}


@pytest.mark.asyncio
async def test_several_edits_land_as_one_change(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text(SOURCE, encoding="utf-8")

    result = await _edit(
        _registry(tmp_path),
        file_path="a.py",
        edits=[_pair("return 1", "return 10"), _pair("return 2", "return 20")],
    )

    assert result.ok, result.error
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == SOURCE.replace(
        "return 1", "return 10"
    ).replace("return 2", "return 20")
    assert "2 edits" in (result.output or "")
    # Both changed places are shown, so the model need not read them again.
    assert "return 10" in (result.output or "")
    assert "return 20" in (result.output or "")
    assert len(result.wrote) == 1


@pytest.mark.asyncio
async def test_edits_in_any_order_land_in_file_order(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text(SOURCE, encoding="utf-8")

    result = await _edit(
        _registry(tmp_path),
        file_path="a.py",
        edits=[_pair("return 2", "return 20"), _pair("return 1", "return 10")],
    )

    assert result.ok, result.error
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == SOURCE.replace(
        "return 1", "return 10"
    ).replace("return 2", "return 20")


@pytest.mark.asyncio
async def test_each_edit_is_matched_against_the_file_as_it_was(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text(SOURCE, encoding="utf-8")

    # The second only exists once the first has been made: not found.
    result = await _edit(
        _registry(tmp_path, exact=True),
        file_path="a.py",
        edits=[_pair("return 1", "return 3"), _pair("return 3", "return 4")],
    )

    assert not result.ok
    assert (result.error or "").startswith("edit 2: old_string not found")
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == SOURCE


@pytest.mark.asyncio
async def test_an_edit_found_twice_is_refused_and_nothing_changes(
    tmp_path: Path,
) -> None:
    (tmp_path / "a.py").write_text(SOURCE, encoding="utf-8")

    result = await _edit(
        _registry(tmp_path),
        file_path="a.py",
        edits=[_pair("return 1", "return 10"), _pair("    return", "    yield")],
    )

    assert not result.ok
    assert "edit 2: old_string is not unique" in (result.error or "")
    assert "at lines 2, 6" in (result.error or "")
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == SOURCE


@pytest.mark.asyncio
async def test_overlapping_edits_are_refused(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text(SOURCE, encoding="utf-8")

    result = await _edit(
        _registry(tmp_path),
        file_path="a.py",
        edits=[
            _pair("def first():\n    return 1", "def first():\n    return 10"),
            _pair("return 1\n\n\ndef second", "return 1\n\n\ndef later"),
        ],
    )

    assert not result.ok
    assert "edits 1 and 2 overlap" in (result.error or "")
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == SOURCE


@pytest.mark.parametrize(
    ("edits", "message"),
    [
        ([], "edits is empty"),
        ([_pair("", "x")], "edit 1: old_string must not be empty"),
        ([_pair("return 1", "return 1")], "edit 1: old_string and new_string are"),
        # Refused by the argument check, before the tool runs.
        (["return 1"], "expected object"),
    ],
)
@pytest.mark.asyncio
async def test_an_edit_that_says_nothing_is_refused(
    tmp_path: Path, edits: list[Any], message: str
) -> None:
    (tmp_path / "a.py").write_text(SOURCE, encoding="utf-8")

    result = await _edit(_registry(tmp_path), file_path="a.py", edits=edits)

    assert not result.ok
    assert message in (result.error or "")
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == SOURCE


@pytest.mark.asyncio
async def test_edits_and_old_string_together_are_refused(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text(SOURCE, encoding="utf-8")

    result = await _edit(
        _registry(tmp_path),
        file_path="a.py",
        old_string="return 1",
        new_string="return 10",
        edits=[_pair("return 2", "return 20")],
    )

    assert not result.ok
    assert "either edits or old_string" in (result.error or "")


@pytest.mark.asyncio
async def test_line_endings_and_a_byte_order_mark_are_kept(tmp_path: Path) -> None:
    path = tmp_path / "a.py"
    path.write_bytes(("﻿" + SOURCE.replace("\n", "\r\n")).encode("utf-8"))

    result = await _edit(
        _registry(tmp_path),
        file_path="a.py",
        edits=[_pair("def first():\n    return 1", "def first():\n    return 10")],
    )

    assert result.ok, result.error
    raw = path.read_bytes().decode("utf-8")
    assert raw.startswith("﻿def first():\r\n    return 10\r\n")
    assert "\n" not in raw.replace("\r\n", "")


@pytest.mark.asyncio
async def test_an_inexact_edit_is_found_unless_exact_edits_are_asked_for(
    tmp_path: Path,
) -> None:
    (tmp_path / "a.py").write_text(SOURCE, encoding="utf-8")
    inexact = [_pair("return 1   ", "return 10")]

    refused = await _edit(
        _registry(tmp_path, exact=True), file_path="a.py", edits=inexact
    )
    assert not refused.ok

    found = await _edit(_registry(tmp_path), file_path="a.py", edits=inexact)
    assert found.ok, found.error
    assert "    return 10\n" in (tmp_path / "a.py").read_text(encoding="utf-8")


# ---- what the user sees and allows ------------------------------------------------


class _Asked:
    """Answers the approval window, and keeps what it showed."""

    def __init__(self, tmp_path: Path, answer: ApprovalDecision, meanwhile: str = ""):
        self.shown: list[ApprovalRequest] = []
        self.file = tmp_path / "a.py"
        self.file.write_text(SOURCE, encoding="utf-8")
        self.answer, self.meanwhile = answer, meanwhile
        self.registry = _registry(tmp_path)
        context = self.registry.context
        context.approval_mode = ApprovalMode.AUTO
        context.confirm_writes = True
        context.approve = self._approve

    async def _approve(self, request: ApprovalRequest) -> ApprovalDecision:
        self.shown.append(request)
        if self.meanwhile:
            self.file.write_text(self.meanwhile, encoding="utf-8")
        return self.answer

    async def edit(self) -> ToolResult:
        return await _edit(
            self.registry,
            file_path="a.py",
            edits=[_pair("return 2", "return 20"), _pair("return 1", "return 10")],
        )

    def text(self) -> str:
        return self.file.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_the_window_shows_every_edit_and_exactly_that_is_written(
    tmp_path: Path,
) -> None:
    asked = _Asked(tmp_path, ApprovalDecision.approve())

    result = await asked.edit()

    assert result.ok, result.error
    [request] = asked.shown
    # The window compares these two; the second is the file that is written.
    assert request.original_content == SOURCE
    assert request.proposed_content == asked.text()
    for line in ("-    return 1", "+    return 10", "-    return 2", "+    return 20"):
        assert line in request.detail.splitlines()


@pytest.mark.asyncio
async def test_a_part_kept_is_the_part_written_and_the_agent_hears_it(
    tmp_path: Path,
) -> None:
    only_second = SOURCE.replace("return 2", "return 20")
    asked = _Asked(tmp_path, ApprovalDecision.approve(edited_content=only_second))

    result = await asked.edit()

    assert result.ok, result.error
    assert asked.text() == only_second
    # It used to read "2 edits replaced", as if both were there.
    output = result.output or ""
    assert USERS_VERSION in output and "2 edits" not in output
    assert "+    return 20" in output and "return 10" not in output


@pytest.mark.asyncio
async def test_nothing_kept_changes_nothing_and_says_so(tmp_path: Path) -> None:
    asked = _Asked(tmp_path, ApprovalDecision.approve(edited_content=SOURCE))

    result = await asked.edit()

    assert not result.ok and "kept none" in (result.error or "")
    assert asked.text() == SOURCE and not result.wrote


@pytest.mark.asyncio
async def test_a_file_changed_while_the_window_was_open_is_left_alone(
    tmp_path: Path,
) -> None:
    asked = _Asked(tmp_path, ApprovalDecision.approve(), meanwhile="mine now\n")

    result = await asked.edit()

    assert not result.ok and "conflict" in (result.error or "")
    assert asked.text() == "mine now\n"


def test_edits_are_what_ships() -> None:
    assert HarnessFlags().multi_edit
    assert not BARE_LOOP.multi_edit
    assert "edits" not in json.dumps(EditFileTool.parameters)
    assert "edits" in json.dumps(MultiEditFileTool.parameters)
    names = [type(tool).__name__ for tool in coding_tools()]
    assert "EditFileTool" in names


def test_with_edits_the_tools_still_fit_the_prompt_pin() -> None:
    # The same pin as test_prompt_cache.test_tool_descriptions_stay_small.
    size = sum(
        len(json.dumps({"n": t.name, "d": t.description, "p": t.parameters}))
        for t in coding_tools(include_graph=True, multi_edit=True)
    )
    assert size < 6_500


def test_the_coding_loop_offers_edits_only_with_the_flag(tmp_path: Path) -> None:
    def schema(flags: HarnessFlags | None) -> str:
        loop = build_coding_loop(
            workspace_dir=tmp_path,
            llm=MockLLMClient([]),
            sandbox=LocalSandbox(tmp_path),
            flags=flags,
        )
        return json.dumps(loop._tools.schemas())

    assert '"edits"' not in schema(HarnessFlags(multi_edit=False))
    # The app names no flags, and gets what ships.
    assert '"edits"' in schema(None)


SECRETS = "STRIPE_SECRET_KEY=sk_live_abc123\nDB_PASSWORD=hunter2\nPORT=3000\n"
#: Close enough for the file's own lines to be quoted back.
NEARLY = "STRIPE_SECRET_KEY=\nDB_PASSWORD=\nPORT="


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments",
    [
        {"old_string": NEARLY, "new_string": "x"},
        {"edits": [_pair(NEARLY, "x")]},
        {"old_string": NEARLY, "new_string": "x", "replace_all": True},
    ],
)
async def test_a_miss_in_a_secret_file_quotes_none_of_it(
    tmp_path: Path, arguments: dict[str, Any]
) -> None:
    # The user is asked before read_file shows one; a failed edit showed it (B-313).
    (tmp_path / ".env").write_text(SECRETS, encoding="utf-8")
    (tmp_path / "plain.txt").write_text(SECRETS, encoding="utf-8")

    secret = await _edit(_registry(tmp_path), file_path=".env", **arguments)
    plain = await _edit(_registry(tmp_path), file_path="plain.txt", **arguments)

    assert not secret.ok and not plain.ok
    assert "sk_live" not in str(secret) and "hunter2" not in str(secret)
    if "replace_all" not in arguments:
        assert "read_file" in (secret.error or "")
        assert "sk_live" in (plain.error or "")


@pytest.mark.asyncio
async def test_an_allowed_edit_of_a_secret_file_shows_no_other_line(
    tmp_path: Path,
) -> None:
    (tmp_path / ".env").write_text(SECRETS, encoding="utf-8")
    registry = _registry(tmp_path)
    asked: list[ApprovalRequest] = []

    async def allow(request: ApprovalRequest) -> ApprovalDecision:
        asked.append(request)
        return ApprovalDecision(approved=True)

    registry.context.approve = allow
    result = await _edit(
        registry, file_path=".env", old_string="PORT=3000", new_string="PORT=8080"
    )

    assert result.ok, result.error
    assert len(asked) == 1
    assert "PORT=8080" in (tmp_path / ".env").read_text(encoding="utf-8")
    assert "sk_live" not in str(result) and "hunter2" not in str(result)
