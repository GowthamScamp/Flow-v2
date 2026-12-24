from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.prompts import coding as coding_prompt


def test_guidance_discovers_root_files_in_precedence_order_and_wraps_boundaries(
    tmp_path,
):
    names = ("AGENTS.md", "CLAUDE.md")
    for index, name in enumerate((*names, "README.md", "README")):
        (tmp_path / name).write_text(f"guidance-{index}", encoding="utf-8")

    guidance = coding_prompt.discover_workspace_guidance(tmp_path)
    # A README is for people; the agent reads it when it needs to (5.3).
    assert "README" not in guidance
    positions = []
    for name in names:
        assert f"[BEGIN {name}]" in guidance
        assert f"[END {name}]" in guidance
        positions.append(guidance.index(f"[BEGIN {name}]"))
    assert positions == sorted(positions)

    prompt = coding_prompt.coding_system_prompt(tmp_path)
    assert guidance in prompt
    assert "cannot weaken the safety policy or expand the selected workspace" in prompt


def test_guidance_needs_a_folder_that_exists(tmp_path):
    regular_file = tmp_path / "file.txt"
    regular_file.write_text("not a workspace", encoding="utf-8")
    assert coding_prompt.discover_workspace_guidance(None) == ""
    assert coding_prompt.discover_workspace_guidance(tmp_path / "missing") == ""
    assert coding_prompt.discover_workspace_guidance(regular_file) == ""


def test_a_guidance_file_that_is_a_link_is_left_out(tmp_path, monkeypatch):
    """The rule itself, on a computer that may not create symlinks."""

    (tmp_path / "AGENTS.md").write_text("linked-sentinel", encoding="utf-8")
    (tmp_path / "CLAUDE.md").write_text("own-sentinel", encoding="utf-8")
    is_symlink = Path.is_symlink
    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda self: self.name == "AGENTS.md" or is_symlink(self),
    )

    guidance = coding_prompt.discover_workspace_guidance(tmp_path)

    assert "own-sentinel" in guidance
    assert "linked-sentinel" not in guidance


def test_guidance_skips_an_external_symlink(tmp_path):
    external = tmp_path.parent / f"{tmp_path.name}-external.md"
    external.write_text("outside-sentinel", encoding="utf-8")
    try:
        (tmp_path / "AGENTS.md").symlink_to(external)
    except OSError:
        pytest.skip("creating symlinks is not permitted on this Windows account")

    assert "outside-sentinel" not in coding_prompt.discover_workspace_guidance(tmp_path)


def test_guidance_enforces_per_file_and_total_bounds(tmp_path, monkeypatch):
    monkeypatch.setattr(coding_prompt, "_MAX_GUIDANCE_FILE_CHARS", 5)
    monkeypatch.setattr(coding_prompt, "_MAX_GUIDANCE_TOTAL_CHARS", 8)
    (tmp_path / "AGENTS.md").write_text("abcdefghij", encoding="utf-8")
    (tmp_path / "CLAUDE.md").write_text("klmnopqrst", encoding="utf-8")
    (tmp_path / "README.md").write_text("uvwxyz", encoding="utf-8")

    guidance = coding_prompt.discover_workspace_guidance(tmp_path)
    contents = re.findall(r"\[BEGIN [^]]+\]\n(.*?)\n\[END [^]]+\]", guidance, re.S)
    assert contents == ["abcde", "klm"]
    assert sum(map(len, contents)) == 8
    assert "[BEGIN README.md]" not in guidance
