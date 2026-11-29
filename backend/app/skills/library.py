"""The skills one Work conversation can use: folders of instructions.

A skill is a folder holding a ``SKILL.md``. Its front matter gives the skill a
``name`` and a ``description`` (and optional fields such as ``license``); the
Markdown after it is the instructions, and any other files in the folder are
there for those instructions to point at (references, templates, scripts).
This follows Anthropic's skill format, so a skill made for Claude works here.

Where skills come from, and how far they are trusted:

- ``<data folder>/skills``: skills the user chose to install. Their text is
  instructions the user wants followed, as a prompt they typed would be.
- ``<task folder>/.flow/skills``: skills that came with a folder the user is
  working in. Whoever made the folder wrote them, so their text is treated as
  file content: using one marks the chat as having read a file (access/taint.py),
  and a skill there never replaces an installed skill of the same name.

Nothing here runs, imports or evaluates a skill: Flow reads text and lists
files. ``allowed-tools`` is read for the listing and grants nothing.

Everything is bounded: how many skills, how large a SKILL.md, how long a name
and a description. A skill folder, its SKILL.md and every file listed for it
must really be inside the folder it was found in: a symlink or a junction that
points elsewhere is refused, as the workspace jail refuses one
(sandbox/jail.py).
"""

from __future__ import annotations

import logging
import os
import re
import stat
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .frontmatter import FrontMatterError, normalise_newlines, parse_front_matter

logger = logging.getLogger(__name__)

SkillSource = Literal["user", "task"]

#: The task folder's own skills, inside it.
TASK_SKILLS_DIR = Path(".flow") / "skills"
#: How many skills one library holds, installed ones first.
MAX_SKILLS = 64
#: How many entries of one skills folder are looked at.
MAX_ROOT_ENTRIES = 512
#: A SKILL.md larger than this is not loaded.
MAX_SKILL_MD_BYTES = 256 * 1024
MAX_NAME_CHARS = 64
#: Anthropic's limit for a skill's description.
MAX_DESCRIPTION_CHARS = 1_024
#: What listing a skill's files may cover.
MAX_LISTED_FILES = 100
MAX_LIST_DEPTH = 4

#: Letters, digits, ``.``, ``_`` and ``-``, starting with a letter or digit:
#: something a model can pass back as one word.
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
#: Folders a listing leaves out: tools' own state, not the skill's content.
_SKIPPED_DIRS = frozenset({"__pycache__", "node_modules"})


@dataclass(frozen=True)
class Skill:
    """One loaded skill."""

    name: str
    description: str
    #: The skill's folder, as its real path.
    folder: Path
    #: SKILL.md after its front matter: the instructions.
    body: str
    #: The line of SKILL.md the body starts on, so a later read can carry on.
    body_line: int
    source: SkillSource
    license: str | None = None
    allowed_tools: tuple[str, ...] = ()

    @property
    def from_task(self) -> bool:
        return self.source == "task"

    @property
    def summary(self) -> str:
        """The description on one line, as the prompt lists it."""

        return " ".join(self.description.split())


@dataclass(frozen=True)
class SkillProblem:
    """A folder that looked like a skill but was not loaded, and why."""

    folder: str
    reason: str


class SkillLibrary:
    """The skills of one conversation, sorted by name.

    Build it with ``SkillLibrary.load(...)`` once per conversation, off the
    event loop (it reads files). The listing it gives is then fixed for the
    conversation, which keeps the system prompt, and so the prompt cache, the
    same from turn to turn.
    """

    def __init__(
        self, skills: Sequence[Skill] = (), problems: Sequence[SkillProblem] = ()
    ) -> None:
        ordered = sorted(skills, key=lambda skill: (skill.name.casefold(), skill.name))
        self._skills: tuple[Skill, ...] = tuple(ordered)
        self._by_name = {skill.name.casefold(): skill for skill in self._skills}
        self._problems: tuple[SkillProblem, ...] = tuple(problems)

    @classmethod
    def load(
        cls,
        user_dir: str | os.PathLike[str] | None = None,
        task_folder: str | os.PathLike[str] | None = None,
    ) -> SkillLibrary:
        """The installed skills in ``user_dir`` (``<data folder>/skills`` when
        None), then the task folder's ``.flow/skills`` when a task folder is
        given. An installed skill keeps its name against a task folder's."""

        if user_dir is None:
            from ..config import config

            user_dir = config.data_dir / "skills"
        skills: list[Skill] = []
        problems: list[SkillProblem] = []
        taken: set[str] = set()
        _load_root(Path(user_dir), "user", skills, problems, taken)
        if task_folder is not None:
            root = _task_skills_root(Path(task_folder), problems)
            if root is not None:
                _load_root(root, "task", skills, problems, taken)
        return cls(skills, problems)

    def list(self) -> tuple[Skill, ...]:
        """Every skill, sorted by name."""

        return self._skills

    def get(self, name: str) -> Skill | None:
        """The skill of this name, ignoring case, or None."""

        return self._by_name.get(" ".join(str(name).split()).casefold())

    @property
    def problems(self) -> tuple[SkillProblem, ...]:
        """Folders that were not loaded, for the settings page and the log."""

        return self._problems

    def __len__(self) -> int:
        return len(self._skills)

    def __bool__(self) -> bool:
        return bool(self._skills)


def real_path(path: str | os.PathLike[str]) -> Path:
    """The real path, following symlinks and junctions."""

    return Path(os.path.realpath(path))


def is_inside(path: Path, folder: Path) -> bool:
    """Whether the real ``path`` is ``folder`` or inside it (both real)."""

    return path == folder or folder in path.parents


def _task_skills_root(task_folder: Path, problems: list[SkillProblem]) -> Path | None:
    """``<task>/.flow/skills``, when it really is inside the task folder."""

    candidate = task_folder / TASK_SKILLS_DIR
    try:
        if not candidate.is_dir():
            return None
    except OSError:
        return None
    if not is_inside(real_path(candidate), real_path(task_folder)):
        problems.append(
            SkillProblem(str(candidate), "it links to a folder outside the task folder")
        )
        return None
    return candidate


def _load_root(
    root: Path,
    source: SkillSource,
    skills: list[Skill],
    problems: list[SkillProblem],
    taken: set[str],
) -> None:
    try:
        real_root = real_path(root)
        if not real_root.is_dir():
            return
        entries = _bounded_entries(real_root)
    except OSError as exc:
        logger.debug("Could not list skills in %s: %s", root, exc)
        return
    if entries is None:
        problems.append(
            SkillProblem(
                str(root),
                f"it holds more than {MAX_ROOT_ENTRIES} entries; none were loaded",
            )
        )
        return
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if len(skills) >= MAX_SKILLS:
            problems.append(
                SkillProblem(
                    entry.path, f"only the first {MAX_SKILLS} skills are loaded"
                )
            )
            return
        try:
            skill = _load_skill(Path(entry.path), real_root, source)
        except _NotASkill:
            continue
        except _Refused as exc:
            problems.append(SkillProblem(entry.path, str(exc)))
            continue
        key = skill.name.casefold()
        if key in taken:
            problems.append(
                SkillProblem(entry.path, f"another skill is already named {skill.name}")
            )
            continue
        taken.add(key)
        skills.append(skill)


def _bounded_entries(folder: Path) -> list[os.DirEntry[str]] | None:
    """The folder's entries sorted by name, or None when there are too many."""

    entries: list[os.DirEntry[str]] = []
    with os.scandir(folder) as scan:
        for entry in scan:
            entries.append(entry)
            if len(entries) > MAX_ROOT_ENTRIES:
                return None
    entries.sort(key=lambda entry: (entry.name.casefold(), entry.name))
    return entries


class _NotASkill(Exception):
    """Not a skill folder at all (a stray file, a folder without SKILL.md)."""


class _Refused(Exception):
    """A skill folder that may not be loaded; the message says why."""


def _load_skill(folder: Path, real_root: Path, source: SkillSource) -> Skill:
    try:
        is_dir = folder.is_dir()
    except OSError as exc:
        raise _NotASkill from exc
    if not is_dir:
        raise _NotASkill
    real_folder = real_path(folder)
    if folder.is_symlink() or not is_inside(real_folder, real_root):
        raise _Refused("it is a link to a folder outside the skills folder")
    skill_md = real_folder / "SKILL.md"
    try:
        info = os.lstat(skill_md)
    except FileNotFoundError as exc:
        raise _NotASkill from exc
    except OSError as exc:
        raise _Refused(f"its SKILL.md could not be read: {exc}") from exc
    if not stat.S_ISREG(info.st_mode) or real_path(skill_md) != skill_md:
        raise _Refused("its SKILL.md is not a plain file in the skill's folder")
    if info.st_size > MAX_SKILL_MD_BYTES:
        raise _Refused(f"its SKILL.md is larger than {MAX_SKILL_MD_BYTES // 1024} KB")
    try:
        with open(skill_md, "rb") as handle:
            data = handle.read(MAX_SKILL_MD_BYTES + 1)
    except OSError as exc:
        raise _Refused(f"its SKILL.md could not be read: {exc}") from exc
    if len(data) > MAX_SKILL_MD_BYTES:
        raise _Refused(f"its SKILL.md is larger than {MAX_SKILL_MD_BYTES // 1024} KB")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _Refused("its SKILL.md is not UTF-8 text") from exc
    try:
        parsed = parse_front_matter(text)
    except FrontMatterError as exc:
        raise _Refused(f"its SKILL.md front matter is not readable: {exc}") from exc

    fields = parsed.fields
    name = _text_field(fields.get("name")) or folder.name
    name = " ".join(name.split())
    if len(name) > MAX_NAME_CHARS:
        raise _Refused(f"its name is longer than {MAX_NAME_CHARS} characters")
    if not _NAME.fullmatch(name):
        raise _Refused(
            "its name may hold only letters, digits, '.', '_' and '-', and must "
            "start with a letter or a digit"
        )
    description = (_text_field(fields.get("description")) or "").strip()
    if not description:
        raise _Refused("its SKILL.md has no description")
    if len(description) > MAX_DESCRIPTION_CHARS:
        raise _Refused(
            f"its description is longer than {MAX_DESCRIPTION_CHARS} characters"
        )
    normalised = normalise_newlines(text.removeprefix("﻿"))
    return Skill(
        name=name,
        description=description,
        folder=real_folder,
        body=parsed.body.strip("\n"),
        body_line=_body_line(normalised, parsed.body_offset, parsed.body),
        source=source,
        license=_text_field(fields.get("license")),
        allowed_tools=_tools_field(fields.get("allowed-tools")),
    )


def _body_line(text: str, offset: int, body: str) -> int:
    """The 1-based line of ``text`` where the stripped body begins."""

    leading = len(body) - len(body.lstrip("\n"))
    return text[: offset + leading].count("\n") + 1


def _text_field(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _tools_field(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        items = value.replace(",", " ").split()
    elif isinstance(value, list):
        items = [str(item).strip() for item in value]
    else:
        return ()
    return tuple(item for item in items if item)[:64]


def skill_files(skill: Skill) -> tuple[list[str], bool]:
    """The files in a skill's folder, as ``/`` paths relative to it, and whether
    the listing stopped at its bound. Links are neither listed nor followed."""

    found: list[str] = []
    try:
        for relative in _walk(skill.folder, skill.folder, 0):
            if len(found) >= MAX_LISTED_FILES:
                return found, True
            found.append(relative)
    except OSError as exc:
        logger.debug("Could not list the files of skill %s: %s", skill.name, exc)
    return found, False


def _walk(folder: Path, top: Path, depth: int) -> Iterator[str]:
    with os.scandir(folder) as scan:
        entries = sorted(scan, key=lambda entry: (entry.name.casefold(), entry.name))
    for entry in entries:
        if entry.name.startswith(".") or entry.name in _SKIPPED_DIRS:
            continue
        path = Path(entry.path)
        # Not a link of either kind: its real path is where it appears to be.
        if entry.is_symlink() or real_path(path) != folder / entry.name:
            continue
        if entry.is_dir(follow_symlinks=False):
            if depth + 1 < MAX_LIST_DEPTH:
                yield from _walk(path, top, depth + 1)
        elif entry.is_file(follow_symlinks=False):
            yield path.relative_to(top).as_posix()


__all__ = [
    "MAX_DESCRIPTION_CHARS",
    "MAX_LISTED_FILES",
    "MAX_NAME_CHARS",
    "MAX_SKILLS",
    "MAX_SKILL_MD_BYTES",
    "TASK_SKILLS_DIR",
    "Skill",
    "SkillLibrary",
    "SkillProblem",
    "SkillSource",
    "is_inside",
    "real_path",
    "skill_files",
]
