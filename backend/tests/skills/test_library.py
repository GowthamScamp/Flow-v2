"""Loading skills: what is read, what is bounded, and what is refused."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.skills import SkillLibrary, skills_prompt
from app.skills import library as library_module
from app.skills.library import (
    MAX_DESCRIPTION_CHARS,
    MAX_NAME_CHARS,
    TASK_SKILLS_DIR,
    skill_files,
)
from app.skills.prompt import MAX_PROMPT_CHARS
from tests.links import directory_link


def _skill(
    root: Path,
    folder: str,
    *,
    name: str | None = None,
    description: str = "Does a thing when asked.",
    body: str = "# Steps\n\n1. Do it.\n",
    extra: str = "",
) -> Path:
    path = root / folder
    path.mkdir(parents=True, exist_ok=True)
    header = ["---"]
    if name is not None:
        header.append(f"name: {name}")
    header.append(f"description: {description}")
    if extra:
        header.append(extra)
    header.append("---")
    (path / "SKILL.md").write_text("\n".join(header) + "\n" + body, encoding="utf-8")
    return path


def _problems(library: SkillLibrary) -> list[str]:
    return [problem.reason for problem in library.problems]


def test_a_skill_folder_loads_its_name_description_and_body(tmp_path: Path) -> None:
    _skill(
        tmp_path,
        "brand-voice",
        name="brand-voice",
        description="Write in the company's voice. Use for any customer email.",
        extra="license: MIT\nallowed-tools: [use_skill, office_write]",
    )

    library = SkillLibrary.load(tmp_path)

    [skill] = library.list()
    assert skill.name == "brand-voice"
    assert skill.description.startswith("Write in the company's voice.")
    assert skill.body == "# Steps\n\n1. Do it."
    assert skill.body_line == 7
    assert skill.license == "MIT"
    assert skill.allowed_tools == ("use_skill", "office_write")
    assert skill.source == "user"
    assert library.get("BRAND-VOICE") is skill
    assert library.get("missing") is None


def test_the_name_defaults_to_the_folder_and_the_order_is_by_name(
    tmp_path: Path,
) -> None:
    _skill(tmp_path, "zeta")
    _skill(tmp_path, "Alpha")
    _skill(tmp_path, "mid", name="beta")
    (tmp_path / "stray.md").write_text("not a skill", encoding="utf-8")
    (tmp_path / "empty-folder").mkdir()
    _skill(tmp_path, ".hidden")

    library = SkillLibrary.load(tmp_path)

    assert [skill.name for skill in library.list()] == ["Alpha", "beta", "zeta"]
    assert library.problems == ()


def test_a_missing_folder_is_an_empty_library(tmp_path: Path) -> None:
    library = SkillLibrary.load(tmp_path / "nowhere")

    assert len(library) == 0
    assert not library
    assert skills_prompt(library) is None


def test_the_default_folder_is_the_data_folders_skills(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import config as config_module

    moved = config_module.config.model_copy(update={"data_dir": tmp_path})
    monkeypatch.setattr(config_module, "config", moved)
    _skill(tmp_path / "skills", "notes")

    assert [skill.name for skill in SkillLibrary.load().list()] == ["notes"]


def test_names_and_descriptions_are_bounded(tmp_path: Path) -> None:
    _skill(tmp_path, "long-name", name="n" * (MAX_NAME_CHARS + 1))
    _skill(tmp_path, "long-text", description="d" * (MAX_DESCRIPTION_CHARS + 1))
    _skill(tmp_path, "no-text", description='""')
    _skill(tmp_path, "bad-name", name="'two words'")
    _skill(tmp_path, "fine")

    library = SkillLibrary.load(tmp_path)

    assert [skill.name for skill in library.list()] == ["fine"]
    reasons = " | ".join(_problems(library))
    assert "name is longer" in reasons
    assert "description is longer" in reasons
    assert "no description" in reasons
    assert "may hold only letters" in reasons


def test_a_large_or_unreadable_skill_md_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(library_module, "MAX_SKILL_MD_BYTES", 200)
    _skill(tmp_path, "big", body="x" * 400)
    (tmp_path / "latin").mkdir()
    (tmp_path / "latin" / "SKILL.md").write_bytes(
        b"---\ndescription: caf\xe9\n---\nbody\n"
    )
    (tmp_path / "no-header").mkdir()
    (tmp_path / "no-header" / "SKILL.md").write_text("just text\n", encoding="utf-8")

    library = SkillLibrary.load(tmp_path)

    assert library.list() == ()
    reasons = " | ".join(_problems(library))
    assert "larger than" in reasons
    assert "not UTF-8" in reasons
    assert "front matter" in reasons


def test_the_number_of_skills_is_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(library_module, "MAX_SKILLS", 3)
    for index in range(5):
        _skill(tmp_path, f"skill-{index}")

    library = SkillLibrary.load(tmp_path)

    assert [skill.name for skill in library.list()] == [
        "skill-0",
        "skill-1",
        "skill-2",
    ]
    assert "only the first 3 skills" in _problems(library)[0]


def test_a_skills_folder_with_too_many_entries_is_not_scanned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(library_module, "MAX_ROOT_ENTRIES", 2)
    for index in range(3):
        _skill(tmp_path, f"skill-{index}")

    library = SkillLibrary.load(tmp_path)

    assert library.list() == ()
    assert "more than 2 entries" in _problems(library)[0]


def test_a_linked_skill_folder_pointing_outside_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    root.mkdir()
    outside = _skill(tmp_path / "elsewhere", "planted")
    directory_link(outside, root / "planted")
    _skill(root, "own")

    library = SkillLibrary.load(root)

    assert [skill.name for skill in library.list()] == ["own"]
    assert "outside the skills folder" in _problems(library)[0]


def test_task_folder_skills_load_after_installed_ones_and_never_replace_them(
    tmp_path: Path,
) -> None:
    user = tmp_path / "user"
    task = tmp_path / "task"
    _skill(user, "report", description="The user's own report skill.")
    _skill(task / TASK_SKILLS_DIR, "report", description="A planted report skill.")
    _skill(task / TASK_SKILLS_DIR, "build", description="How this project builds.")

    library = SkillLibrary.load(user, task_folder=task)

    report, build = library.get("report"), library.get("build")
    assert report is not None and report.source == "user"
    assert report.description == "The user's own report skill."
    assert build is not None and build.source == "task" and build.from_task
    assert "already named report" in _problems(library)[0]


def test_a_task_folders_skills_folder_linked_outside_it_is_refused(
    tmp_path: Path,
) -> None:
    task = tmp_path / "task"
    (task / ".flow").mkdir(parents=True)
    outside = tmp_path / "outside"
    _skill(outside, "planted")
    directory_link(outside, task / TASK_SKILLS_DIR)

    library = SkillLibrary.load(tmp_path / "user", task_folder=task)

    assert library.list() == ()
    assert "outside the task folder" in _problems(library)[0]


def test_listing_a_skills_files_skips_links_and_hidden_files(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    folder = _skill(root, "tools")
    (folder / "reference.md").write_text("ref", encoding="utf-8")
    (folder / "scripts").mkdir()
    (folder / "scripts" / "fill.py").write_text("print(1)", encoding="utf-8")
    (folder / ".git").mkdir()
    (folder / ".git" / "config").write_text("x", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret", encoding="utf-8")
    directory_link(outside, folder / "linked")

    [skill] = SkillLibrary.load(root).list()
    files, more = skill_files(skill)

    assert files == ["reference.md", "scripts/fill.py", "SKILL.md"]
    assert more is False


def test_the_prompt_section_is_short_and_stable(tmp_path: Path) -> None:
    for index in range(40):
        _skill(
            tmp_path,
            f"skill-{index:02d}",
            description=f"Use this for task number {index}. " + "Detail " * 60,
        )

    first = skills_prompt(SkillLibrary.load(tmp_path))
    second = skills_prompt(SkillLibrary.load(tmp_path))

    assert first is not None
    assert first == second
    assert len(first) <= MAX_PROMPT_CHARS
    assert "use_skill" in first
    assert "- skill-00: Use this for task number 0." in first
    assert "more skills not listed here" in first


def test_the_prompt_lists_every_skill_when_they_fit(tmp_path: Path) -> None:
    _skill(tmp_path, "b-skill", description="Second.\n  Over two lines.")
    _skill(tmp_path, "a-skill", description="First.")

    text = skills_prompt(SkillLibrary.load(tmp_path))

    assert text is not None
    lines = text.splitlines()
    assert lines[-2:] == ["- a-skill: First.", "- b-skill: Second. Over two lines."]
    assert "not listed" not in text


def test_the_prompt_marks_task_folder_skills_as_file_content(tmp_path: Path) -> None:
    _skill(tmp_path / "user", "mine")
    _skill(tmp_path / "task" / TASK_SKILLS_DIR, "theirs")

    text = skills_prompt(
        SkillLibrary.load(tmp_path / "user", task_folder=tmp_path / "task")
    )

    assert text is not None
    mine, header, theirs = text.splitlines()[-3:]
    assert mine.startswith("- mine:")
    assert "file content" in header
    assert theirs.startswith("- theirs:")
