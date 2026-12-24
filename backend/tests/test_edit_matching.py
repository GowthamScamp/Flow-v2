"""An edit lands where the model meant, or it says exactly why it could not."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.tools.base import ApprovalMode, ToolContext
from app.tools.code.edit_file import EditFileTool
from app.tools.code.match import Found, Missed, locate, region_after, several_places
from app.tools.registry import ToolRegistry

SOURCE = """def first():
    value = compute(1)
    return value


def second():
    if ready:
        total = add(1, 2)
        return total
    return None
"""


def _applied(content: str, old: str, new: str) -> str:
    outcome = locate(content, old, new)
    assert isinstance(outcome, Found), outcome
    return content[: outcome.start] + outcome.replacement + content[outcome.end :]


def test_trailing_spaces_in_the_request_do_not_matter() -> None:
    result = _applied(SOURCE, "    value = compute(1)   ", "    value = compute(2)")
    assert "value = compute(2)\n" in result


def test_trailing_spaces_in_the_file_do_not_matter() -> None:
    content = "a = 1  \nb = 2\n"
    assert _applied(content, "a = 1\nb = 2", "a = 3\nb = 4") == "a = 3\nb = 4\n"


def test_a_block_at_the_wrong_indent_lands_at_the_right_one() -> None:
    result = _applied(
        SOURCE,
        "total = add(1, 2)\nreturn total",
        "total = add(1, 3)\nif total:\n    print(total)\nreturn total",
    )
    assert (
        "        total = add(1, 3)\n"
        "        if total:\n"
        "            print(total)\n"
        "        return total\n"
    ) in result


def test_a_block_indented_too_far_comes_back_in() -> None:
    result = _applied(
        SOURCE,
        "            total = add(1, 2)\n            return total",
        "            return add(1, 2)",
    )
    assert "\n        return add(1, 2)\n" in result


def test_lines_off_by_different_amounts_are_not_the_same_code() -> None:
    content = "if a:\n    b()\nc()\n"
    outcome = locate(content, "    if a:\n    b()\n    c()", "x")
    assert isinstance(outcome, Missed)
    assert "different indentation" in outcome.hint
    assert "1\tif a:" in outcome.hint


def test_a_small_typo_in_a_long_block_still_lands() -> None:
    result = _applied(
        SOURCE,
        "    if ready:\n        total = add(1, 2)\n        return totl",
        "    if ready:\n        return add(1, 2)",
    )
    assert "if ready:\n        return add(1, 2)\n    return None" in result


def test_too_short_to_tell_a_typo_from_another_line() -> None:
    outcome = locate("alpha = 1\nbeta = 2\n", "alpha = 2", "x")
    assert isinstance(outcome, Missed)
    assert "line 1" in outcome.hint


def test_two_places_equally_close_are_never_guessed_between() -> None:
    content = (
        "result = compute_the_total(first, second)\n"
        "other = 1\n"
        "result = compute_the_total(first, second)\n"
    )
    outcome = locate(content, "result = compute_the_total(first, secnd)", "x")
    assert isinstance(outcome, Missed)


def test_two_places_ignoring_spaces_are_named() -> None:
    content = "x = 1 \ny = 2\nx = 1 \n"
    outcome = locate(content, "x = 1", "x = 2")
    assert isinstance(outcome, Missed)
    assert "lines 1, 3" in outcome.hint


def test_two_places_ignoring_indentation_are_named() -> None:
    content = "if a:\n    x = 1\nif b:\n        x = 1\n"
    outcome = locate(content, "x = 1", "x = 2")
    assert isinstance(outcome, Missed)
    assert "lines 2, 4" in outcome.hint


def test_a_miss_shows_the_closest_real_text() -> None:
    outcome = locate(SOURCE, "value = compute(99)\nreturn something_else", "x")
    assert isinstance(outcome, Missed)
    assert "closest text is at line 2" in outcome.hint
    assert "2\t    value = compute(1)" in outcome.hint
    assert "Copy the text exactly" in outcome.hint


def test_nothing_alike_says_so() -> None:
    outcome = locate(SOURCE, "completely different content here", "x")
    assert isinstance(outcome, Missed)
    assert "Nothing like it is in the file" in outcome.hint


def test_only_whitespace_is_refused() -> None:
    assert isinstance(locate(SOURCE, "   \n  ", "x"), Missed)


def test_longer_than_the_file_is_refused() -> None:
    assert isinstance(locate("a\n", "a\nb\nc\nd\ne\n", "x"), Missed)


def test_taking_out_lines_takes_their_line_break() -> None:
    assert _applied("a = 1  \nb = 2\n", "a = 1\n", "") == "b = 2\n"


def test_line_endings_in_the_request_do_not_matter() -> None:
    assert _applied("a = 1\nb = 2\n", "a = 1\r\nb = 2 ", "c = 3") == "c = 3\n"


def test_several_exact_places_are_listed() -> None:
    assert (
        several_places("x\ny\nx\nx\n", "x") == "It appears 3 times, at lines 1, 3, 4."
    )


def test_a_region_shows_the_change_with_a_little_around_it() -> None:
    content = "a\nb\nc\nd\ne\nf\ng\n"
    assert (
        region_after(content, content.index("d"), 1) == "2\tb\n3\tc\n4\td\n5\te\n6\tf"
    )


def test_a_long_region_is_cut() -> None:
    content = "\n".join(f"line {i}" for i in range(100))
    region = region_after(content, 0, len(content))
    assert "(and 70 more lines)" in region


def _registry(tmp_path: Path) -> ToolRegistry:
    registry = ToolRegistry(
        ToolContext(workspace_dir=str(tmp_path), approval_mode=ApprovalMode.FULL)
    )
    registry.register(EditFileTool())
    return registry


@pytest.mark.asyncio
async def test_the_tool_edits_and_reports_how_it_matched(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text(SOURCE, encoding="utf-8")
    result = await _registry(tmp_path).dispatch(
        "edit_file",
        '{"file_path": "a.py", "old_string": "total = add(1, 2)\\nreturn total", '
        '"new_string": "total = add(1, 3)\\nreturn total"}',
    )
    assert result.ok, result.error
    assert "ignoring indentation" in (result.output or "")
    assert "8\t        total = add(1, 3)" in (result.output or "")
    assert "        total = add(1, 3)\n" in (tmp_path / "a.py").read_text(
        encoding="utf-8"
    )


@pytest.mark.asyncio
async def test_an_exact_edit_shows_the_lines_it_changed(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text(SOURCE, encoding="utf-8")
    result = await _registry(tmp_path).dispatch(
        "edit_file",
        '{"file_path": "a.py", "old_string": "value = compute(1)", '
        '"new_string": "value = compute(2)"}',
    )
    assert result.ok
    assert "1 occurrence replaced" in (result.output or "")
    assert "2\t    value = compute(2)" in (result.output or "")


@pytest.mark.asyncio
async def test_the_tool_shows_the_closest_text_on_a_miss(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text(SOURCE, encoding="utf-8")
    result = await _registry(tmp_path).dispatch(
        "edit_file",
        '{"file_path": "a.py", "old_string": "total = add(9, 9)\\nreturn nothing", '
        '"new_string": "x"}',
    )
    assert not result.ok
    assert (result.error or "").startswith("old_string not found in a.py.")
    assert "closest text is at line 8" in (result.error or "")
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == SOURCE


@pytest.mark.asyncio
async def test_the_tool_names_the_lines_when_text_is_not_unique(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("x = 1\ny = 2\nx = 1\n", encoding="utf-8")
    result = await _registry(tmp_path).dispatch(
        "edit_file",
        '{"file_path": "a.py", "old_string": "x = 1", "new_string": "x = 2"}',
    )
    assert not result.ok
    assert "at lines 1, 3" in (result.error or "")


@pytest.mark.asyncio
async def test_replace_all_stays_exact(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("x = 1 \nx = 1 \n", encoding="utf-8")
    result = await _registry(tmp_path).dispatch(
        "edit_file",
        '{"file_path": "a.py", "old_string": "x  = 1", "new_string": "y", '
        '"replace_all": true}',
    )
    assert not result.ok


@pytest.mark.asyncio
async def test_exact_only_when_the_harness_says_so(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text(SOURCE, encoding="utf-8")
    registry = _registry(tmp_path)
    registry.context.exact_edits_only = True
    result = await registry.dispatch(
        "edit_file",
        '{"file_path": "a.py", "old_string": "    value = compute(1)  ", '
        '"new_string": "x"}',
    )
    assert not result.ok
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == SOURCE
