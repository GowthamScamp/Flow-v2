"""edit_file's edits[]: several replacements in one call (3.0, after Pi's edit tool).

Ported from Pi v1.5.2's edit-tool cases: each edit is matched against the file
as it was, must be found once, must not overlap another, and all of them land as
one change or none does. Off until measured: HarnessFlags.multi_edit.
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
from app.tools.base import ApprovalMode, ToolContext, ToolResult
from app.tools.code.all import coding_tools
from app.tools.code.edit_file import EditFileTool, MultiEditFileTool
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


def test_edits_are_off_until_measured() -> None:
    assert not HarnessFlags().multi_edit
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
    def schema(flags: HarnessFlags) -> str:
        loop = build_coding_loop(
            workspace_dir=tmp_path,
            llm=MockLLMClient([]),
            sandbox=LocalSandbox(tmp_path),
            flags=flags,
        )
        return json.dumps(loop._tools.schemas())

    assert '"edits"' not in schema(HarnessFlags())
    assert '"edits"' in schema(HarnessFlags(multi_edit=True))
