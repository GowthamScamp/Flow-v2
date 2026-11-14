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
    how_it_failed,
)
from app.tools.base import ApprovalMode, FileWritten, ToolContext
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
    assert not BARE_LOOP.revisits
    assert HarnessFlags().stuck_detection
    assert HarnessFlags().edit_matching
    assert HarnessFlags().revisits


# -- files changed back to a version that already failed (B-207) -----------------

_CHECK = 'run_tests\x00{"command": "python -m pytest -q"}'


def _write(
    detector: StuckDetector, content: str, path: str = "tests/test_stats.py"
) -> None:
    detector.note_call(
        "edit_file",
        repeated=False,
        ok=True,
        ran=False,
        error=None,
        changes_state=True,
        wrote=(FileWritten(key=path.lower(), path=path, sha256=f"sha-{content}"),),
    )


def _test(detector: StuckDetector, failure: str, *, check: str = _CHECK) -> str | None:
    detector.note_call(
        "run_tests",
        repeated=False,
        ok=False,
        ran=True,
        error=f"tests exited with code 1 (ran python -m pytest -q)\nFAILED {failure}\n"
        "1 failed, 2 passed in 0.08s",
        changes_state=True,
        check=check,
    )
    return detector.end_round()


def test_a_check_failing_again_on_files_put_back_is_a_loop() -> None:
    # The final verification's real-server run: one test rewritten between the
    # same two versions while the tests failed the same two ways.
    detector = StuckDetector()
    _write(detector, "A")
    assert _test(detector, "tests/test_stats.py::test_negative - 0 != -0.5") is None
    _write(detector, "B")
    assert _test(detector, "tests/test_stats.py::test_negative - 0 != True") is None
    _write(detector, "A")

    problem = _test(detector, "tests/test_stats.py::test_negative - 0 != -0.5")

    assert problem == (
        "changing tests/test_stats.py back to what it held when run_tests last "
        "failed, and seeing it fail the same way again"
    )
    # Told once; the next time round it is stopped.
    _write(detector, "B")
    assert _test(detector, "tests/test_stats.py::test_negative - 0 != True") is not None


def test_timings_and_counts_do_not_make_a_failure_new() -> None:
    detector = StuckDetector()
    _write(detector, "A")
    detector.note_call(
        "run_tests",
        repeated=False,
        ok=False,
        ran=True,
        error="tests exited with code 1\n1 failed in 0.08s",
        changes_state=True,
        check=_CHECK,
    )
    detector.end_round()
    _write(detector, "B")
    _write(detector, "A")
    detector.note_call(
        "run_tests",
        repeated=False,
        ok=False,
        ran=True,
        error="tests exited with code 1\n1 failed in 0.11s",
        changes_state=True,
        check=_CHECK,
    )
    assert detector.end_round() is not None


def test_running_a_check_again_with_no_edit_between_is_the_repeat_guards() -> None:
    detector = StuckDetector()
    _write(detector, "A")
    assert _test(detector, "test_one") is None
    assert _test(detector, "test_one") is None


def test_going_back_and_failing_differently_is_progress() -> None:
    detector = StuckDetector()
    _write(detector, "A")
    _test(detector, "test_one")
    _write(detector, "B")
    _test(detector, "test_two")
    _write(detector, "A")
    assert _test(detector, "test_three") is None


def test_files_that_only_look_alike_are_not_put_back() -> None:
    detector = StuckDetector()
    _write(detector, "A")
    _test(detector, "test_one")
    _write(detector, "B")
    _test(detector, "test_one")
    _write(detector, "C")
    assert _test(detector, "test_one") is None


def test_another_check_is_its_own() -> None:
    detector = StuckDetector()
    _write(detector, "A")
    _test(detector, "test_one")
    _write(detector, "B")
    _write(detector, "A")
    other = 'run_tests\x00{"command": "python -m pytest -q tests/test_other.py"}'
    assert _test(detector, "test_one", check=other) is None


def test_a_command_that_may_have_changed_files_forgets_what_they_held() -> None:
    detector = StuckDetector()
    _write(detector, "A")
    _test(detector, "test_one")
    _write(detector, "B")
    detector.note_call(
        "run_command",
        repeated=False,
        ok=True,
        ran=False,
        error=None,
        changes_state=True,
        opaque=True,
    )
    detector.end_round()
    _write(detector, "A")
    assert _test(detector, "test_one") is None


def test_only_the_files_that_went_back_are_named() -> None:
    detector = StuckDetector()
    _write(detector, "kept", path="stats.py")
    _write(detector, "A")
    _test(detector, "test_one")
    _write(detector, "B")
    _write(detector, "A")
    problem = _test(detector, "test_one") or ""
    # stats.py was written before the first failure and never since.
    assert problem.startswith("changing tests/test_stats.py back to what it held")


def test_the_harness_can_leave_files_put_back_alone() -> None:
    detector = StuckDetector(revisits=False)
    _write(detector, "A")
    _test(detector, "test_one")
    _write(detector, "B")
    _write(detector, "A")
    assert _test(detector, "test_one") is None


def test_a_failure_is_read_by_what_it_names_or_else_without_its_numbers() -> None:
    assert how_it_failed("FAILED tests/test_a.py::test_x - boom\n1 failed in 0.1s") == (
        frozenset({"tests/test_a.py::test_x"})
    )
    assert how_it_failed("exit 1 after 3.2 s") == how_it_failed("exit 1 after 4.9 s")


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
