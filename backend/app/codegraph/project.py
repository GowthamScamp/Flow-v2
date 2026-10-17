"""Project files that change what an import means: tsconfig paths and go.mod.

``import { x } from "@/lib/x"`` names a file only through the ``paths`` (or
``baseUrl``) of the tsconfig/jsconfig that governs the importing file, and a Go
import path names a folder only through its module's ``go.mod``. Without them
the graph drew such imports as external packages. Read once per build; nothing
here runs a tool or follows a path out of the workspace.
"""

from __future__ import annotations

import json
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

#: The config files this module reads, by name.
_TS_CONFIG = re.compile(r"^(?:tsconfig(?:\.[\w.-]+)?|jsconfig)\.json$", re.IGNORECASE)
_GO_MOD = "go.mod"
_MAX_CONFIG_BYTES = 256 * 1024
_MAX_EXTENDS = 3


def is_project_config(name: str) -> bool:
    return name == _GO_MOD or _TS_CONFIG.match(name) is not None


def strip_jsonc(text: str) -> str:
    """JSON with comments and trailing commas (tsconfig's dialect) made JSON."""

    out: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char == '"':
            end = index + 1
            while end < length and text[end] != '"':
                end += 2 if text[end] == "\\" else 1
            out.append(text[index : end + 1])
            index = end + 1
        elif text.startswith("//", index):
            newline = text.find("\n", index)
            index = length if newline < 0 else newline
        elif text.startswith("/*", index):
            close = text.find("*/", index + 2)
            index = length if close < 0 else close + 2
        else:
            out.append(char)
            index += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        if path.stat().st_size > _MAX_CONFIG_BYTES:
            return None
        value = json.loads(strip_jsonc(path.read_text(encoding="utf-8-sig")))
    except (OSError, UnicodeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _inside(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root)
    except (OSError, ValueError):
        return False
    return True


def _relative(root: Path, path: Path) -> str:
    text = path.resolve().relative_to(root).as_posix()
    return "" if text == "." else text


@dataclass
class TsPaths:
    """The path mapping one tsconfig/jsconfig gives the files below it."""

    #: The folder the config sits in, relative to the workspace ("" is the root).
    directory: str
    #: ``baseUrl`` relative to the workspace, when set.
    base_url: str | None = None
    #: ``paths`` patterns with their targets, relative to the workspace.
    paths: list[tuple[str, list[str]]] = field(default_factory=list)


@dataclass
class GoModule:
    directory: str
    module: str


def _join(directory: str, relative: str) -> str | None:
    """``directory/relative`` normalised, or None when it leaves the workspace."""

    joined = posixpath.normpath(posixpath.join(directory or ".", relative))
    if joined == ".":
        return ""
    if joined.startswith("../") or joined == ".." or joined.startswith("/"):
        return None
    return joined


def _compiler_options(
    root: Path, config: Path, depth: int = 0
) -> tuple[dict[str, tuple[Any, str]], bool]:
    """``baseUrl`` and ``paths`` with the folder each was declared in,
    following relative ``extends`` a few levels; and whether anything was read."""

    data = _read_json(config)
    if data is None:
        return {}, False
    found: dict[str, tuple[Any, str]] = {}
    extends = data.get("extends")
    if isinstance(extends, str) and extends.startswith(".") and depth < _MAX_EXTENDS:
        parent = (config.parent / extends).resolve()
        if parent.suffix != ".json":
            parent = parent.with_name(parent.name + ".json")
        if _inside(root, parent) and parent.is_file():
            found, _read = _compiler_options(root, parent, depth + 1)
    options = data.get("compilerOptions")
    if isinstance(options, dict):
        here = _relative(root, config.parent)
        for key in ("baseUrl", "paths"):
            if key in options:
                found[key] = (options[key], here)
    return found, True


def _ts_paths(root: Path, config: Path) -> TsPaths | None:
    options, read = _compiler_options(root, config)
    if not read:
        return None
    entry = TsPaths(directory=_relative(root, config.parent))
    base_url: str | None = None
    if "baseUrl" in options:
        value, declared = options["baseUrl"]
        if isinstance(value, str):
            base_url = _join(declared, value)
    entry.base_url = base_url
    if "paths" in options:
        value, declared = options["paths"]
        if isinstance(value, dict):
            # Targets are relative to baseUrl when there is one, otherwise to
            # the config that declares ``paths`` (TypeScript 4.1+).
            anchor = base_url if base_url is not None else declared
            for pattern, targets in value.items():
                if not isinstance(pattern, str) or pattern.count("*") > 1:
                    continue
                if not isinstance(targets, list):
                    continue
                resolved = [
                    joined
                    for target in targets
                    if isinstance(target, str)
                    and target.count("*") <= 1
                    and (joined := _join(anchor, target)) is not None
                ]
                if resolved:
                    entry.paths.append((pattern, resolved))
    if entry.base_url is None and not entry.paths:
        return None
    return entry


def _go_module(root: Path, path: Path) -> GoModule | None:
    try:
        if path.stat().st_size > _MAX_CONFIG_BYTES:
            return None
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r"^\s*module\s+\"?([^\s\"]+)\"?", text, re.MULTILINE)
    if match is None:
        return None
    return GoModule(directory=_relative(root, path.parent), module=match.group(1))


class ProjectConfig:
    """The tsconfig mappings and Go modules of one workspace."""

    def __init__(
        self, ts: list[TsPaths] | None = None, go: list[GoModule] | None = None
    ) -> None:
        self.ts = ts or []
        self.go = go or []
        self._ts_by_directory: dict[str, list[TsPaths]] = {}
        for entry in self.ts:
            self._ts_by_directory.setdefault(entry.directory, []).append(entry)

    @classmethod
    def load(cls, root: Path, files: list[Path]) -> ProjectConfig:
        root = root.resolve()
        ts: list[TsPaths] = []
        go: list[GoModule] = []
        # tsconfig.json before tsconfig.app.json: the first mapping wins.
        for path in sorted(files, key=lambda item: (len(item.name), item.name)):
            if not _inside(root, path):
                continue
            if path.name == _GO_MOD:
                module = _go_module(root, path)
                if module is not None:
                    go.append(module)
            elif _TS_CONFIG.match(path.name):
                entry = _ts_paths(root, path)
                if entry is not None:
                    ts.append(entry)
        return cls(ts, go)

    def _governing(self, importer: str) -> list[TsPaths]:
        """The mappings of the nearest folder above ``importer`` that has any."""

        folder = PurePosixPath(importer).parent
        while True:
            key = "" if str(folder) == "." else str(folder)
            entries = self._ts_by_directory.get(key)
            if entries:
                return entries
            if key == "":
                return []
            folder = folder.parent

    def ts_candidates(self, importer: str, specifier: str) -> list[str]:
        """Workspace paths (without extension) a bare specifier may name."""

        candidates: list[str] = []
        for entry in self._governing(importer):
            best: tuple[int, list[str]] | None = None
            for pattern, targets in entry.paths:
                if "*" not in pattern:
                    if specifier == pattern:
                        best = (len(pattern) + 1, targets)
                        break
                    continue
                prefix, suffix = pattern.split("*", 1)
                if (
                    specifier.startswith(prefix)
                    and specifier.endswith(suffix)
                    and len(specifier) >= len(prefix) + len(suffix)
                    and (best is None or len(prefix) > best[0])
                ):
                    star = specifier[len(prefix) : len(specifier) - len(suffix)]
                    best = (
                        len(prefix),
                        [target.replace("*", star) for target in targets],
                    )
            if best is not None:
                candidates.extend(best[1])
            if entry.base_url is not None:
                joined = _join(entry.base_url, specifier)
                if joined is not None:
                    candidates.append(joined)
        return list(dict.fromkeys(candidates))

    def go_directory(self, import_path: str) -> str | None:
        """The workspace folder a Go import path names, through its go.mod."""

        best: GoModule | None = None
        for module in self.go:
            names_module = import_path == module.module or import_path.startswith(
                module.module + "/"
            )
            if names_module and (best is None or len(module.module) > len(best.module)):
                best = module
        if best is None:
            return None
        rest = import_path[len(best.module) :].lstrip("/")
        return _join(best.directory, rest) if rest else best.directory

    @property
    def has_go_modules(self) -> bool:
        return bool(self.go)
