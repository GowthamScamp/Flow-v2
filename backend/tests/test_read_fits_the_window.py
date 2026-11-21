"""A read pages to what the model's window can take (3.0, plan Phase 1 step 7).

A tool's output is shown to the model within a share of its context window
(context.fit_observation), cut from the middle when it is longer. For a file
that left a hole in the middle of what was read. read_file now stops at a whole
line within that share and says where to go on, as Pi's read tool does.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.agent.budget import Budget
from app.agent.context import fit_observation, observation_chars
from app.agent.loop import AgentLoop
from app.llm.mock_client import MockLLMClient
from app.tools.base import ApprovalMode, ToolContext, ToolResult
from app.tools.code.read_file import ReadFileTool
from app.tools.registry import ToolRegistry

LINE = "x" * 40


def _registry(tmp_path: Path, *, window: int | None) -> ToolRegistry:
    registry = ToolRegistry(
        ToolContext(workspace_dir=str(tmp_path), approval_mode=ApprovalMode.FULL)
    )
    registry.context.observation_chars = window
    registry.register(ReadFileTool())
    return registry


async def _read(registry: ToolRegistry, **arguments: object) -> ToolResult:
    return await registry.dispatch("read_file", json.dumps(arguments))


def test_the_share_is_the_one_fit_observation_keeps() -> None:
    for tokens in (2_000, 8_000, 48_000, 128_000):
        limit = observation_chars(tokens)
        assert fit_observation("y" * limit, tokens) == "y" * limit
        assert fit_observation("y" * (limit + 1), tokens) != "y" * (limit + 1)


@pytest.mark.asyncio
async def test_a_read_too_long_for_the_window_stops_at_a_whole_line(
    tmp_path: Path,
) -> None:
    (tmp_path / "big.txt").write_text(
        "".join(f"{LINE}\n" for _ in range(400)), encoding="utf-8"
    )
    window = observation_chars(8_000)

    result = await _read(_registry(tmp_path, window=window), file_path="big.txt")

    assert result.ok, result.error
    output = result.output or ""
    assert len(output) <= window
    numbered = [line for line in output.splitlines() if "\t" in line]
    last = int(numbered[-1].split("\t")[0])
    # Whole lines only, and no hole: 1 to last, every one of them.
    assert [int(line.split("\t")[0]) for line in numbered] == list(range(1, last + 1))
    assert all(line.endswith(LINE) for line in numbered)
    assert f"read with offset={last + 1}" in output
    assert "characters left out" not in fit_observation(output, 8_000)


@pytest.mark.asyncio
async def test_the_next_page_starts_where_the_last_one_stopped(tmp_path: Path) -> None:
    (tmp_path / "big.txt").write_text(
        "".join(f"{n}{LINE}\n" for n in range(1, 401)), encoding="utf-8"
    )
    registry = _registry(tmp_path, window=observation_chars(8_000))

    first = await _read(registry, file_path="big.txt")
    numbered = [line for line in (first.output or "").splitlines() if "\t" in line]
    after = int(numbered[-1].split("\t")[0]) + 1
    second = await _read(registry, file_path="big.txt", offset=after)

    assert second.ok
    assert (second.output or "").startswith(f"{after}\t{after}{LINE}")


@pytest.mark.asyncio
async def test_with_room_the_read_is_as_before(tmp_path: Path) -> None:
    (tmp_path / "big.txt").write_text(
        "".join(f"{LINE}\n" for _ in range(1_000)), encoding="utf-8"
    )

    for window in (None, observation_chars(128_000)):
        result = await _read(_registry(tmp_path, window=window), file_path="big.txt")
        assert "[lines 1-400 of 1000. For more, read with offset=401.]" in (
            result.output or ""
        )


@pytest.mark.asyncio
async def test_one_line_longer_than_the_window_is_cut_and_says_so(
    tmp_path: Path,
) -> None:
    (tmp_path / "wide.txt").write_text("z" * 50_000 + "\nnext\n", encoding="utf-8")
    window = observation_chars(8_000)

    result = await _read(_registry(tmp_path, window=window), file_path="wide.txt")

    output = result.output or ""
    assert len(output) <= window
    assert "line 1 is cut" in output
    assert "read with offset=2" in output


def test_the_loop_tells_its_tools_the_window(tmp_path: Path) -> None:
    registry = ToolRegistry(ToolContext(workspace_dir=str(tmp_path)))

    AgentLoop(MockLLMClient([]), registry, "system", budget=Budget(max_tokens=8_000))

    assert registry.context.observation_chars == observation_chars(8_000)
