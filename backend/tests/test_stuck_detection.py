"""A run going round in circles is told once, then stopped; real work is left alone."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.context import fit_observation
from app.agent.flags import BARE_LOOP, HarnessFlags
from app.agent.stuck import (
    ROUNDS_WITHOUT_CHANGE_LIMIT,
    SAME_FAILURE_LIMIT,
    StuckDetector,
)
from app.tools.base import ApprovalMode, ToolContext
from app.tools.code.read_file import ReadFileTool
from app.tools.registry import ToolRegistry


def _fail(detector: StuckDetector, error: str, name: str = "edit_file") -> None:
    detector.note_call(
        name, repeated=False, ok=False, ran=False, error=error, changes_state=False
    )


def test_the_same_failure_in_a_row_is_a_loop() -> None:
    detector = StuckDetector()
    for _ in range(SAME_FAILURE_LIMIT - 1):
        _fail(detector, "old_string not found in a.py. closest text differs")
        assert detector.end_round() is None
    _fail(detector, "old_string not found in a.py. closest text differs")
    assert "edit_file keeps failing the same way" in (detector.end_round() or "")


def test_only_the_first_line_of_a_failure_counts() -> None:
    detector = StuckDetector()
    for attempt in range(SAME_FAILURE_LIMIT):
        _fail(detector, f"old_string not found\nclosest text, try {attempt}")
    assert detector.end_round() is not None


def test_different_failures_are_not_a_loop() -> None:
    detector = StuckDetector()
    for attempt in range(SAME_FAILURE_LIMIT * 2):
        _fail(detector, f"failure number {attempt}")
    assert detector.end_round() is None


def test_a_change_that_lands_starts_the_count_again() -> None:
    detector = StuckDetector()
    for _ in range(SAME_FAILURE_LIMIT - 1):
        _fail(detector, "same failure")
    detector.note_call(
        "edit_file", repeated=False, ok=True, ran=False, error=None, changes_state=True
    )
    _fail(detector, "same failure")
    assert detector.end_round() is None


def test_failing_tests_are_the_work_not_a_loop() -> None:
    detector = StuckDetector()
    for _ in range(SAME_FAILURE_LIMIT * 2):
        detector.note_call(
            "run_tests",
            repeated=False,
            ok=False,
            ran=True,
            error="exit code 1",
            changes_state=True,
        )
        assert detector.end_round() is None


def test_a_repeated_call_is_a_loop_straight_away() -> None:
    detector = StuckDetector()
    detector.note_call(
        "read_file", repeated=True, ok=False, ran=False, error="x", changes_state=False
    )
    assert "read_file again" in (detector.end_round() or "")


def test_a_long_read_with_nothing_changing_is_noticed() -> None:
    detector = StuckDetector()
    for _ in range(ROUNDS_WITHOUT_CHANGE_LIMIT - 1):
        detector.note_call(
            "read_file",
            repeated=False,
            ok=True,
            ran=False,
            error=None,
            changes_state=False,
        )
        assert detector.end_round() is None
    detector.note_call(
        "read_file", repeated=False, ok=True, ran=False, error=None, changes_state=False
    )
    assert "nothing changed" in (detector.end_round() or "")


def test_reading_is_no_loop_where_nothing_can_change() -> None:
    detector = StuckDetector(can_change=False)
    for _ in range(ROUNDS_WITHOUT_CHANGE_LIMIT * 3):
        detector.note_call(
            "web_search",
            repeated=False,
            ok=True,
            ran=False,
            error=None,
            changes_state=False,
        )
        assert detector.end_round() is None


def test_a_repeat_is_still_a_loop_where_nothing_can_change() -> None:
    detector = StuckDetector(can_change=False)
    detector.note_call(
        "web_search", repeated=True, ok=False, ran=False, error="x", changes_state=False
    )
    assert detector.end_round() is not None


def test_saying_so_starts_the_counts_again() -> None:
    detector = StuckDetector()
    for _ in range(ROUNDS_WITHOUT_CHANGE_LIMIT):
        detector.end_round()
    assert detector.end_round() is None


def test_the_bare_loop_goes_without() -> None:
    assert not BARE_LOOP.stuck_detection
    assert not BARE_LOOP.edit_matching
    assert HarnessFlags().stuck_detection
    assert HarnessFlags().edit_matching


def test_a_short_output_is_left_alone() -> None:
    assert fit_observation("short", 32_768) == "short"


def test_a_long_output_keeps_its_start_and_its_end() -> None:
    text = "START" + "x" * 200_000 + "END"
    fitted = fit_observation(text, 32_768)
    assert fitted.startswith("START")
    assert fitted.endswith("END")
    assert "characters left out here" in fitted
    assert len(fitted) < 32_768 * 3


def test_a_tiny_window_still_gets_something_useful() -> None:
    assert len(fit_observation("y" * 100_000, 1_000)) >= 4_000


def _reader(tmp_path: Path) -> ToolRegistry:
    registry = ToolRegistry(
        ToolContext(workspace_dir=str(tmp_path), approval_mode=ApprovalMode.FULL)
    )
    registry.register(ReadFileTool())
    return registry


@pytest.mark.asyncio
async def test_a_read_stops_at_400_lines_and_says_how_to_go_on(tmp_path: Path) -> None:
    (tmp_path / "big.txt").write_text(
        "".join(f"line {i}\n" for i in range(1, 1001)), encoding="utf-8"
    )
    result = await _reader(tmp_path).dispatch("read_file", '{"file_path": "big.txt"}')

    assert result.ok
    assert "400\tline 400" in (result.output or "")
    assert "401\tline 401" not in (result.output or "")
    assert "[lines 1-400 of 1000. For more, read with offset=401.]" in (
        result.output or ""
    )


@pytest.mark.asyncio
async def test_asking_for_more_gets_more_and_the_end_says_nothing(
    tmp_path: Path,
) -> None:
    (tmp_path / "big.txt").write_text(
        "".join(f"line {i}\n" for i in range(1, 1001)), encoding="utf-8"
    )
    result = await _reader(tmp_path).dispatch(
        "read_file", '{"file_path": "big.txt", "offset": 401, "limit": 600}'
    )
    assert "1000\tline 1000" in (result.output or "")
    assert "For more" not in (result.output or "")


@pytest.mark.asyncio
async def test_a_short_file_says_nothing_about_more(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("one\ntwo", encoding="utf-8")
    result = await _reader(tmp_path).dispatch("read_file", '{"file_path": "a.txt"}')
    assert "For more" not in (result.output or "")
