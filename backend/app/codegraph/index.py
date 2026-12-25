"""The workspace graph: outlines on disk, resolved edges in memory.

Each file's outline is stored in SQLite (``<DATA_DIR>/graphs/<key>/index.db``)
with its content hash, so a restart re-parses only what changed. The graph
itself — directories, files, symbols and external packages, joined by
contains / imports / calls / extends / implements / tests edges — is rebuilt
from the outlines in memory and then kept current one file at a time: an edit
replaces that file's nodes and re-resolves only the files whose edges could
point at them.

Every file has an import table (each name its imports bind, and where it
comes from), so a call resolves through what the file actually imported --
``services.search()`` reaches ``services.py``'s ``search`` -- before falling
back to matching the bare name. Edges keep the lines they occur on, and import
edges the names they bring in.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import posixpath
import re
import sqlite3
import subprocess
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, TypeAlias

import networkx as nx

from ..file_security import ensure_private_directory
from ..sandbox.git_reading import reading_environment
from ..sandbox.process import scrubbed_environment
from ..tools.code.workspace_files import (
    SKIP_DIRS,
    _ignore_spec,
    iter_workspace_files,
)
from .extract import (
    MAX_REFERENCE_LINES,
    FileOutline,
    Reference,
    extract,
    language_of,
    outline_from_json,
    outline_json,
)
from .project import ProjectConfig, is_project_config
from .standard_library import is_standard_module

_log = logging.getLogger(__name__)

#: The workspace graph: node ids are strings, attributes are plain data.
CodeGraph: TypeAlias = "nx.DiGraph[str]"

#: Bump whenever extraction output changes: stored outlines are then re-parsed.
INDEX_VERSION = 4
MAX_INDEX_FILES = 40_000
MAX_FILE_BYTES = 1_500_000
#: Outlines are kept as they are read, this many at a time, so a first index
#: stopped partway (Flow closed) carries on from there the next time.
_SAVE_EVERY = 500
#: With more files than this changed at once (a branch switch), or this share of
#: the workspace, the whole graph is linked again: it is quicker than one by one.
_RELINK_ABOVE = 100
_RELINK_SHARE = 0.1
#: SQLite's primary codes for a file that is damaged, or not a database at all.
_DAMAGED = frozenset({sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB})

_TEST_FILE = re.compile(
    r"(^|/)([\w-]+[_-])?(tests?|specs?)/"
    r"|(^|/)(__tests__|e2e|evals|fixtures?|__fixtures__|testdata)/"
    r"|(^|/)test_[^/]*\.py$|_test\.(py|go)$"
    r"|\.(test|spec)\.([cm]?[jt]s|[jt]sx)$|Tests?\.java$",
    re.IGNORECASE,
)
_VENDORED = re.compile(
    r"(^|/)(vendor|third_party|external|node_modules)/", re.IGNORECASE
)
_GENERATED = re.compile(
    r"(^|/)(generated|gen|__generated__)/|\.generated\.|(^|/)generated\.\w+$"
    r"|_generated\.\w+$|\.gen\.\w+$|_pb2\.py$|\.pb\.go$|\.min\.js$",
    re.IGNORECASE,
)
_JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".d.ts")
#: An ES-module TypeScript import names the emitted file: ``./util.js`` is
#: ``util.ts`` in the source tree.
_EMITTED_EXTENSIONS = {
    ".js": (".ts", ".tsx"),
    ".jsx": (".tsx",),
    ".mjs": (".mts",),
    ".cjs": (".cts",),
}
#: Receivers that mean "this object": resolved within the file.
_SELF_RECEIVERS = frozenset({"self", "this", "cls", "super"})
#: Languages that call each other's code directly.
_FAMILY = {"typescript": "javascript", "tsx": "javascript", "cpp": "c"}
#: Languages whose files see their package's names without an import.
_PACKAGE_SCOPED = frozenset({"go", "java"})
#: Languages whose files see every declared function.
_GLOBAL_SCOPED = frozenset({"c", "cpp"})
_MAX_RE_EXPORT_HOPS = 3


def file_id(path: str) -> str:
    return f"file:{path}"


def symbol_id(path: str, qualname: str) -> str:
    return f"sym:{path}#{qualname}"


def dir_id(path: str) -> str:
    return f"dir:{path or '.'}"


def _nearest_root(path: str) -> tuple[int, str]:
    return path.count("/"), path


class BuildStopped(Exception):
    """The build was told to stop (Flow is closing, the workspace was let go)."""


def _damaged(error: sqlite3.Error) -> bool:
    return (getattr(error, "sqlite_errorcode", 0) & 0xFF) in _DAMAGED


def is_test_path(path: str) -> bool:
    return bool(_TEST_FILE.search(path))


def is_vendored_path(path: str) -> bool:
    return bool(_VENDORED.search(path))


def is_generated_path(path: str) -> bool:
    return bool(_GENERATED.search(path))


@dataclass
class BuildProgress:
    phase: str
    done: int
    total: int


ProgressCallback = Callable[[BuildProgress], None]


@dataclass
class _Imports:
    """One file's resolved imports."""

    #: local name -> (module node, imported name; "" for the module itself).
    table: dict[str, tuple[str, str]] = field(default_factory=dict)
    #: Each import reference with the node it resolved to.
    resolved: list[tuple[Reference, str]] = field(default_factory=list)


def _display_names(
    reference: Reference, target: str, table: dict[str, tuple[str, str]]
) -> list[str]:
    """The names an import edge is labelled with: what it brings in from
    ``target`` (a default import by the name the file gives it)."""

    names: list[str] = []
    for binding in reference.names:
        if not binding.name:
            continue
        if binding.name == "*":
            names.append("*")
        elif table.get(binding.local, ("", ""))[0] == target:
            names.append(binding.local if binding.name == "default" else binding.name)
    return names


class WorkspaceIndex:
    """One workspace's outlines and graph.

    Thread-safe: ``build`` and ``update_files`` take turns, so an edit seen while
    a build runs is applied after it rather than overwritten by what it read.
    """

    def __init__(self, root: Path, data_dir: Path) -> None:
        self.root = root.resolve()
        self.data_dir = data_dir
        ensure_private_directory(data_dir)
        self._db_path = data_dir / "index.db"
        self._lock = threading.RLock()
        self._writer = threading.Lock()
        self._stop_build = threading.Event()
        self.outlines: dict[str, FileOutline] = {}
        self.graph: CodeGraph = nx.DiGraph()
        self.version = 0
        self.built_at: float | None = None
        self.churn: dict[str, int] = {}
        self.project = ProjectConfig()
        self._config_files: set[Path] = set()
        self._symbols_by_name: dict[str, set[str]] = defaultdict(set)
        self._python_modules: dict[str, str] = {}
        self._files_by_suffix: dict[str, set[str]] = defaultdict(set)
        self._code_dirs: set[str] = set()
        self._imports: dict[str, _Imports] = {}
        #: Each file's own nodes, so taking one out does not search them all.
        self._nodes_of: dict[str, list[str]] = {}
        self._snapshot: CodeGraph | None = None
        self._snapshot_version = -1
        self._stats: dict[str, Any] | None = None
        self._stats_version = -1
        self._init_db()

    # -- persistence ----------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.Error:
            # Left open, a damaged file could not be removed on Windows.
            conn.close()
            raise
        return conn

    def _init_db(self) -> None:
        """Open the stored index, starting it again when it is damaged.

        It is only a cache of the workspace's own files. A damaged one (a power
        cut, a full disk) used to leave the workspace without a graph for good.
        """

        try:
            self._create_tables()
        except sqlite3.DatabaseError as exc:
            if not _damaged(exc):
                raise
            self._start_again(exc)

    def _start_again(self, cause: sqlite3.Error) -> None:
        _log.warning("The stored code graph was damaged and is built again: %s", cause)
        for suffix in ("", "-wal", "-shm"):
            Path(f"{self._db_path}{suffix}").unlink(missing_ok=True)
        self._create_tables()

    def _create_tables(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)"
            )
            row = conn.execute("SELECT value FROM meta WHERE key='version'").fetchone()
            if row is None or row[0] != str(INDEX_VERSION):
                conn.execute("DROP TABLE IF EXISTS files")
                conn.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES ('version', ?)",
                    (str(INDEX_VERSION),),
                )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, "
                "sha TEXT NOT NULL, mtime REAL NOT NULL, size INTEGER NOT NULL, "
                "outline TEXT NOT NULL)"
            )

    def _load_stored(self) -> dict[str, tuple[str, float, int, FileOutline]]:
        stored: dict[str, tuple[str, float, int, FileOutline]] = {}
        try:
            with closing(self._connect()) as conn:
                for path, sha, mtime, size, payload in conn.execute(
                    "SELECT path, sha, mtime, size, outline FROM files"
                ):
                    try:
                        outline = outline_from_json(json.loads(payload))
                    except (KeyError, TypeError, ValueError):
                        continue
                    stored[path] = (sha, float(mtime), int(size), outline)
        except sqlite3.DatabaseError as exc:
            if not _damaged(exc):
                raise
            self._start_again(exc)
            return {}
        return stored

    def _save(
        self,
        writes: list[tuple[str, str, float, int, str]],
        deletes: Iterable[str] = (),
    ) -> None:
        """Store outlines for the next start. One that cannot be stored (a full
        disk) is read again then; the graph in memory does not depend on it."""

        try:
            with closing(self._connect()) as conn, conn:
                conn.executemany(
                    "INSERT OR REPLACE INTO files(path, sha, mtime, size, outline) "
                    "VALUES (?,?,?,?,?)",
                    writes,
                )
                conn.executemany(
                    "DELETE FROM files WHERE path=?", [(path,) for path in deletes]
                )
        except sqlite3.Error as exc:
            _log.warning("Could not store the code graph: %s", exc)
            if _damaged(exc):
                self._start_again(exc)

    @staticmethod
    def _payload(outline: FileOutline) -> str:
        return json.dumps(outline_json(outline), separators=(",", ":"))

    # -- building -------------------------------------------------------------

    def _relative(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def _scan(self) -> tuple[list[Path], list[Path]]:
        """The source files to index, and the project configs among the rest."""

        files: list[Path] = []
        configs: list[Path] = []
        for path in iter_workspace_files(self.root, self.root):
            if is_project_config(path.name):
                configs.append(path)
                continue
            if language_of(path.name) is None:
                continue
            files.append(path)
            if len(files) >= MAX_INDEX_FILES:
                break
        return files, configs

    def stop_build(self) -> None:
        """Have a running build end soon; what it has read so far is kept."""

        self._stop_build.set()

    def build(self, progress: ProgressCallback | None = None) -> None:
        """Index everything, reusing stored outlines whose files did not change.

        Raises ``BuildStopped`` when ``stop_build`` was called meanwhile.
        """

        # Before its turn comes: told to stop while it waits, it must not start.
        stop = self._stop_build = threading.Event()
        with self._writer:
            self._build(progress, stop)

    def _build(self, progress: ProgressCallback | None, stop: threading.Event) -> None:
        started = time.perf_counter()
        files, configs = self._scan()
        stored = self._load_stored()
        outlines: dict[str, FileOutline] = {}
        writes: list[tuple[str, str, float, int, str]] = []
        total = len(files)
        for done, path in enumerate(files, start=1):
            if stop.is_set():
                self._save(writes)
                raise BuildStopped
            relative = self._relative(path)
            try:
                stat = path.stat()
            except OSError:
                continue
            cached = stored.get(relative)
            if cached and cached[1] == stat.st_mtime and cached[2] == stat.st_size:
                outlines[relative] = cached[3]
            else:
                try:
                    data = path.read_bytes() if stat.st_size <= MAX_FILE_BYTES else b""
                except OSError:
                    continue
                sha = hashlib.sha256(data).hexdigest()
                if cached and cached[0] == sha:
                    outline = cached[3]
                else:
                    outline = extract(relative, data)
                outlines[relative] = outline
                writes.append(
                    (relative, sha, stat.st_mtime, stat.st_size, self._payload(outline))
                )
            if len(writes) >= _SAVE_EVERY:
                self._save(writes)
                writes = []
            if progress and (done % 200 == 0 or done == total):
                progress(BuildProgress("parsing", done, total))
        self._save(writes, set(stored) - set(outlines))
        churn = self._git_churn()
        project = ProjectConfig.load(self.root, configs)
        if progress:
            progress(BuildProgress("linking", 0, 1))
        with self._lock:
            self.outlines = outlines
            self.churn = churn
            self.project = project
            self._config_files = set(configs)
            self._rebuild_graph()
            self.built_at = time.time()
        if progress:
            progress(BuildProgress("ready", 1, 1))
        self.build_seconds = time.perf_counter() - started

    def _git_churn(self) -> dict[str, int]:
        """Commits touching each file in the last 1,000 commits (0 without git)."""

        if not (self.root / ".git").exists():
            return {}
        try:
            done = subprocess.run(
                [
                    "git",
                    # Names as they are: quoted, one with an accent matched no file.
                    "-c",
                    "core.quotePath=false",
                    "log",
                    "-n",
                    "1000",
                    "--name-only",
                    # Looking for renames reads the files themselves, which a
                    # partial clone does not have.
                    "--no-renames",
                    "--format=",
                ],
                cwd=self.root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                # Reading history must run nothing the repository names.
                env=reading_environment("git", self.root, scrubbed_environment()),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return {}
        if done.returncode != 0:
            return {}
        return dict(
            Counter(line.strip() for line in done.stdout.splitlines() if line.strip())
        )

    # -- incremental ----------------------------------------------------------

    def has_folder(self, relative: str) -> bool:
        """Whether the graph holds files under this folder."""

        return self.graph.has_node(dir_id(relative))

    def _left_out(
        self, relative: str, specs: dict[str, Any], *, folder: bool = False
    ) -> bool:
        """Whether a full scan would pass this path over: a dependency or build
        folder, or something ``.gitignore`` names."""

        parts = PurePosixPath(relative).parts
        if any(part in SKIP_DIRS for part in (parts if folder else parts[:-1])):
            return True
        for depth in range(len(parts)):
            above = "/".join(parts[:depth])
            if above not in specs:
                specs[above] = _ignore_spec(self.root / above)
            spec = specs[above]
            inside = "/".join(parts[depth:]) + ("/" if folder else "")
            if spec is not None and spec.match_file(inside):
                return True
        return False

    def _files_meant(self, paths: Iterable[Path]) -> list[Path]:
        """The files a set of changed paths stands for.

        Renaming, moving or deleting a folder is reported as the folder alone, so
        it stands for the files now in it and the ones the graph had there. What a
        full scan leaves out stays out.
        """

        found: dict[Path, None] = {}
        specs: dict[str, Any] = {}
        for path in paths:
            try:
                relative = self._relative(path.resolve())
            except (OSError, ValueError):
                continue
            if language_of(path.name) is not None or is_project_config(path.name):
                if relative in self.outlines or not self._left_out(relative, specs):
                    found[path] = None
                continue
            prefix = f"{relative}/"
            for known in [p for p in list(self.outlines) if p.startswith(prefix)]:
                found[self.root / known] = None
            if path.is_dir() and not self._left_out(relative, specs, folder=True):
                for inside in iter_workspace_files(path, self.root):
                    found[inside] = None
        return list(found)

    def update_files(self, paths: Iterable[Path]) -> set[str]:
        """Re-index changed or deleted files and folders; returns the relative
        paths of the files touched."""

        with self._writer:
            return self._update_files(self._files_meant(paths))

    def _update_files(self, paths: list[Path]) -> set[str]:
        touched: set[str] = set()
        writes: list[tuple[str, str, float, int, str]] = []
        deletes: list[str] = []
        new_outlines: dict[str, FileOutline | None] = {}
        configs_changed = False
        for path in paths:
            try:
                relative = self._relative(path.resolve())
            except ValueError:
                continue
            if is_project_config(path.name):
                configs_changed = True
                if path.exists():
                    self._config_files.add(path)
                else:
                    self._config_files.discard(path)
                touched.add(relative)
                continue
            if language_of(path.name) is None:
                continue
            touched.add(relative)
            try:
                stat = path.stat()
                data = path.read_bytes() if stat.st_size <= MAX_FILE_BYTES else b""
            except OSError:
                new_outlines[relative] = None
                deletes.append(relative)
                continue
            outline = extract(relative, data)
            new_outlines[relative] = outline
            writes.append(
                (
                    relative,
                    hashlib.sha256(data).hexdigest(),
                    stat.st_mtime,
                    stat.st_size,
                    self._payload(outline),
                )
            )
        if not touched:
            return touched
        if writes or deletes:
            self._save(writes, deletes)
        with self._lock:
            names: set[str] = set()
            for relative, fresh in new_outlines.items():
                old = self.outlines.get(relative)
                if old is not None:
                    names.update(symbol.name for symbol in old.symbols)
                if fresh is None:
                    self.outlines.pop(relative, None)
                else:
                    names.update(symbol.name for symbol in fresh.symbols)
                    self.outlines[relative] = fresh
            if configs_changed:
                # What every bare import means may have changed: relink it all.
                self.project = ProjectConfig.load(self.root, sorted(self._config_files))
                self._rebuild_graph()
            elif len(new_outlines) > max(
                _RELINK_ABOVE, len(self.outlines) * _RELINK_SHARE
            ):
                self._rebuild_graph()
            else:
                self._apply_incremental(set(new_outlines), names)
        return touched

    # -- graph construction ---------------------------------------------------

    def _register_lookups(self) -> None:
        self._symbols_by_name = defaultdict(set)
        self._python_modules = {}
        self._files_by_suffix = defaultdict(set)
        self._code_dirs = set()
        for path, outline in self.outlines.items():
            self._register_file_lookups(path, outline)

    def _register_file_lookups(self, path: str, outline: FileOutline) -> None:
        for symbol in outline.symbols:
            self._symbols_by_name[symbol.name].add(symbol_id(path, symbol.qualname))
        if outline.language == "python":
            module = path[: -len(PurePosixPath(path).suffix)].replace("/", ".")
            if module.endswith(".__init__"):
                module = module[: -len(".__init__")]
            parts = module.split(".")
            for start in range(len(parts)):
                name = ".".join(parts[start:])
                held = self._python_modules.get(name)
                # Two files may answer to one name. Which one is taken must not
                # depend on the order they were read in.
                if held is None or _nearest_root(path) < _nearest_root(held):
                    self._python_modules[name] = path
        parts = path.split("/")
        for start in range(len(parts)):
            self._files_by_suffix["/".join(parts[start:])].add(path)
        parent = str(PurePosixPath(path).parent)
        self._code_dirs.add("" if parent == "." else parent)

    def _add_file_nodes(self, path: str, outline: FileOutline) -> None:
        g = self.graph
        posix = PurePosixPath(path)
        directory = str(posix.parent) if str(posix.parent) != "." else ""
        self._ensure_dirs(directory)
        g.add_node(
            file_id(path),
            kind="file",
            label=posix.name,
            path=path,
            language=outline.language or "",
            loc=outline.loc,
            directory=directory,
            churn=self.churn.get(path, 0),
            test=is_test_path(path),
            vendored=is_vendored_path(path),
            generated=is_generated_path(path),
        )
        g.add_edge(dir_id(directory), file_id(path), kind="contains")
        own = self._nodes_of[path] = [file_id(path)]
        for symbol in outline.symbols:
            sid = symbol_id(path, symbol.qualname)
            own.append(sid)
            g.add_node(
                sid,
                kind=symbol.kind,
                label=symbol.name,
                qualname=symbol.qualname,
                path=path,
                line=symbol.start_line,
                end_line=symbol.end_line,
                loc=symbol.end_line - symbol.start_line + 1,
                signature=symbol.signature,
                doc=symbol.doc,
                exported=symbol.exported,
                language=outline.language or "",
                directory=directory,
                test=is_test_path(path),
                vendored=is_vendored_path(path),
                generated=is_generated_path(path),
            )
            parent = symbol.qualname.rsplit(".", 1)[0] if "." in symbol.qualname else ""
            owner = (
                symbol_id(path, parent)
                if parent and g.has_node(symbol_id(path, parent))
                else file_id(path)
            )
            g.add_edge(owner, sid, kind="contains")

    def _ensure_dirs(self, directory: str) -> None:
        g = self.graph
        current = directory
        while True:
            node = dir_id(current)
            if not g.has_node(node):
                g.add_node(
                    node,
                    kind="directory",
                    label=PurePosixPath(current).name or ".",
                    path=current,
                    directory=current,
                )
            if not current:
                return
            parent = str(PurePosixPath(current).parent)
            parent = "" if parent == "." else parent
            g.add_edge(dir_id(parent), node, kind="contains")
            current = parent

    # -- resolving imports --------------------------------------------------------

    def _js_file(self, base: str) -> str | None:
        """The indexed file a JS/TS module path without its extension names."""

        candidates = [
            base,
            *(base + ext for ext in _JS_EXTENSIONS),
            *(f"{base}/index{ext}" for ext in _JS_EXTENSIONS),
        ]
        suffix = PurePosixPath(base).suffix
        for replacement in _EMITTED_EXTENSIONS.get(suffix, ()):
            candidates.append(base[: -len(suffix)] + replacement)
        for candidate in candidates:
            if candidate in self.outlines:
                return candidate
        return None

    def _rust_module_dir(self, path: str) -> PurePosixPath:
        """The folder a Rust file's child modules live in."""

        posix = PurePosixPath(path)
        if posix.name in {"mod.rs", "lib.rs", "main.rs"}:
            return posix.parent
        return posix.with_suffix("")

    def _rust_module_file(self, stem: str) -> str | None:
        for candidate in (f"{stem}.rs", f"{stem}/mod.rs"):
            clean = candidate.removeprefix("./")
            if clean in self.outlines:
                return clean
        return None

    @staticmethod
    def _stands_for_the_library(found: str, module: list[str]) -> bool:
        """Whether ``found`` only shares its last names with a standard module.

        ``import logging`` is Python's own even where the project has an
        app/utils/logging.py; that one is ``app.utils.logging``. A file at the
        top of the project does take the library's place, as it does in Python.
        A name the library does not have (``email.sender``) is the project's.
        """

        if not is_standard_module(".".join(module)):
            return False
        stem = "/".join(module)
        return not found.startswith((f"{stem}.", f"{stem}/__init__."))

    def _resolve_import(
        self, path: str, outline: FileOutline, target: str
    ) -> str | None:
        language = outline.language
        directory = PurePosixPath(path).parent
        if language == "python":
            if target.startswith("."):
                dots = len(target) - len(target.lstrip("."))
                base = directory
                for _ in range(dots - 1):
                    base = base.parent
                rest = target.lstrip(".").replace(".", "/")
                for candidate in (f"{base}/{rest}.py", f"{base}/{rest}/__init__.py"):
                    clean = str(PurePosixPath(candidate)).removeprefix("./")
                    if clean in self.outlines:
                        return file_id(clean)
                return None
            parts = target.split(".")
            for end in range(len(parts), 0, -1):
                found = self._python_modules.get(".".join(parts[:end]))
                if found and not self._stands_for_the_library(found, parts[:end]):
                    return file_id(found)
            return f"pkg:{parts[0]}"
        if language in {"javascript", "typescript", "tsx"}:
            if target.startswith("."):
                js_base = os.path.normpath(str(directory / target)).replace("\\", "/")
                js_base = js_base.removeprefix("./")
                found_js = self._js_file(js_base)
                return file_id(found_js) if found_js else None
            for mapped in self.project.ts_candidates(path, target):
                found_js = self._js_file(mapped)
                if found_js:
                    return file_id(found_js)
            name = (
                "/".join(target.split("/")[:2])
                if target.startswith("@")
                else target.split("/")[0]
            )
            return f"pkg:{name}" if name else None
        if language in {"c", "cpp"}:
            local = posixpath.normpath(str(directory / target))
            if local in self.outlines:
                return file_id(local)
            matches = self._files_by_suffix.get(target)
            if matches and len(matches) == 1:
                return file_id(next(iter(matches)))
            return None
        if language == "java":
            parts = target.split(".")
            # ``a.b.C`` is a/b/C.java; ``a.b.C.Inner`` lives in C.java too.
            for end in range(len(parts), 1, -1):
                matches = self._files_by_suffix.get("/".join(parts[:end]) + ".java")
                if matches:
                    return file_id(sorted(matches)[0])
            return f"pkg:{'.'.join(parts[:2])}"
        if language == "rust":
            return self._resolve_rust(path, target)
        if language == "go":
            directory_name = self.project.go_directory(target)
            if directory_name is not None:
                return (
                    dir_id(directory_name)
                    if directory_name in self._code_dirs
                    else None
                )
            if self.project.has_go_modules:
                # Not under any module in this workspace: the standard library
                # or a dependency.
                return f"pkg:{target}"
            for length in (3, 2, 1):
                tail = "/".join(target.split("/")[-length:])
                for candidate in sorted(self._code_dirs):
                    if candidate == tail or candidate.endswith("/" + tail):
                        return dir_id(candidate)
            return f"pkg:{target}"
        return None

    def _resolve_rust(self, path: str, target: str) -> str | None:
        parts = [part for part in target.split("::") if part]
        if parts and parts[0] in {"self", "super"}:
            base = self._rust_module_dir(path)
            while parts and parts[0] in {"self", "super"}:
                if parts.pop(0) == "super":
                    base = base.parent
            base_parts = [] if str(base) == "." else [str(base)]
            # The longest path that is a module file: ``super::h`` is either
            # the module ``h`` or a name in the parent module.
            for end in range(len(parts), -1, -1):
                stem = "/".join([*base_parts, *parts[:end]])
                if not stem:
                    break
                found = self._rust_module_file(stem)
                if found:
                    return file_id(found)
            return None
        names = [part for part in parts if part not in {"crate", "*"}]
        for end in range(len(names), 0, -1):
            stem = "/".join(names[:end])
            for suffix in (f"{stem}.rs", f"{stem}/mod.rs"):
                matches = self._files_by_suffix.get(suffix)
                if matches:
                    return file_id(sorted(matches)[0])
        return f"pkg:{names[0]}" if names and not target.startswith("crate") else None

    def _import_info(self, path: str) -> _Imports:
        """A file's resolved imports and the names they bind, memoised until the
        graph next changes."""

        cached = self._imports.get(path)
        if cached is not None:
            return cached
        info = _Imports()
        self._imports[path] = info
        outline = self.outlines.get(path)
        if outline is None:
            return info
        own = file_id(path)
        for reference in outline.references:
            if reference.kind != "import":
                continue
            target = self._resolve_import(path, outline, reference.target)
            if target is None or target == own:
                continue
            info.resolved.append((reference, target))
            for binding in reference.names:
                if not binding.local or binding.local == "*":
                    continue
                current = info.table.get(binding.local)
                if binding.name == "":
                    # A module binding wins over a name binding only when it is
                    # a module of its own: ``from pkg import sub`` naming
                    # ``pkg/sub.py`` rather than a name in ``pkg/__init__.py``.
                    if current is None or (
                        current[0] != target and not target.startswith("pkg:")
                    ):
                        info.table[binding.local] = (target, "")
                elif current is None:
                    info.table[binding.local] = (target, binding.name)
        return info

    # -- resolving names ------------------------------------------------------------

    def _symbol_in(
        self, module: str, qualname: str, name: str, hops: int = 0
    ) -> str | None:
        """The symbol ``qualname`` (or a unique ``name``) inside a module node."""

        if module.startswith("file:"):
            path = module[5:]
            exact = symbol_id(path, qualname)
            if self.graph.has_node(exact):
                return exact
            prefix = f"sym:{path}#"
            candidates = [
                node
                for node in self._symbols_by_name.get(name, ())
                if node.startswith(prefix)
            ]
            if len(candidates) == 1:
                return candidates[0]
            if hops < _MAX_RE_EXPORT_HOPS and "." not in qualname:
                # A re-export (``export { x } from``; ``from .core import x`` in
                # an ``__init__``): follow it to the definition.
                bound = self._import_info(path).table.get(qualname)
                if bound is not None and bound[1] not in {"", "*"}:
                    inner = qualname if bound[1] == "default" else bound[1]
                    return self._symbol_in(bound[0], inner, inner, hops + 1)
            return None
        if module.startswith("dir:"):
            directory = module[4:]
            directory = "" if directory == "." else directory
            in_package = [
                node
                for node in self._symbols_by_name.get(name, ())
                if self.graph.has_node(node)
                and self.graph.nodes[node].get("directory") == directory
            ]
            exported = [
                node for node in in_package if self.graph.nodes[node].get("exported")
            ]
            for group in (exported, in_package):
                if len(group) == 1:
                    return group[0]
        return None

    def _resolve_reference(
        self, path: str, reference: Reference, info: _Imports, imported: set[str]
    ) -> list[str]:
        name = reference.target
        receiver = reference.receiver
        if receiver and receiver.split(".", 1)[0] not in _SELF_RECEIVERS:
            parts = receiver.split(".")
            for cut in range(len(parts), 0, -1):
                bound = info.table.get(".".join(parts[:cut]))
                if bound is None:
                    continue
                module, bound_name = bound
                head = [] if bound_name in {"", "*", "default"} else [bound_name]
                qualname = ".".join([*head, *parts[cut:], name])
                found = self._symbol_in(module, qualname, name)
                # Reached through something imported: never guess another
                # symbol of the same name (``np.array`` is not a local array).
                return [found] if found is not None else []
        elif not receiver:
            bound = info.table.get(name)
            if bound is not None:
                module, bound_name = bound
                if bound_name not in {"", "*"}:
                    inner = name if bound_name == "default" else bound_name
                    found = self._symbol_in(module, inner, inner.rsplit(".", 1)[-1])
                    if found is not None:
                        return [found]
                if module.startswith("pkg:"):
                    return []
        if receiver in {"", "self", "this", "cls"}:
            near = self._in_scope(path, reference.source, name, of_self=bool(receiver))
            if near is not None:
                return [near]
        return self._resolve_name(path, name, imported, method=bool(receiver))

    def _in_scope(
        self, path: str, source: str, name: str, *, of_self: bool
    ) -> str | None:
        """What ``name`` means where it is written: for ``self.name`` the method of
        the class around it, for a bare name the nearest definition outwards.

        Two classes in a file may each have a ``run``. Taking any one of them drew
        calls between classes that never call each other.
        """

        outline = self.outlines.get(path)
        python = outline is not None and outline.language == "python"
        around = source.split(".") if source else []
        for depth in range(len(around), -1, -1):
            node = symbol_id(path, ".".join([*around[:depth], name]))
            if not self.graph.has_node(node):
                continue
            holder = self.graph.nodes.get(symbol_id(path, ".".join(around[:depth])), {})
            in_class = holder.get("kind") in {"class", "interface", "type"}
            # In Python a bare name inside a class does not reach its methods.
            if in_class if of_self else not (python and in_class):
                return node
        return None

    def _resolve_name(
        self, path: str, name: str, imported: set[str], *, method: bool = False
    ) -> list[str]:
        """A bare name's definition: in this file, then in what it imports.

        Python, JavaScript/TypeScript and Rust reach another file's names only
        through an import, so nothing else is guessed for them. Go and Java see
        their package (the folder) without one, and C/C++ every declared
        function, so a name defined once there is taken. A method called on an
        object the graph cannot see (``observer.disconnect()``) is never
        guessed, and no call crosses into another language or, from non-test
        code, into a test.
        """

        named = self._symbols_by_name.get(name)
        if not named:
            return []
        # In a fixed order: a set's own differs from one start to the next.
        candidates = sorted(named)
        same_file = [c for c in candidates if c.startswith(f"sym:{path}#")]
        if same_file:
            return same_file[:1]
        from_imports = [c for c in candidates if c.split("#", 1)[0][4:] in imported]
        if from_imports:
            return from_imports[:2]
        outline = self.outlines.get(path)
        language = outline.language if outline is not None else None
        if method or language not in _PACKAGE_SCOPED | _GLOBAL_SCOPED:
            return []
        family = _FAMILY.get(language or "", language)
        from_test = is_test_path(path)
        pool = [
            node
            for node in candidates
            if (data := self.graph.nodes.get(node)) is not None
            and _FAMILY.get(str(data.get("language")), data.get("language")) == family
            and (from_test or not data.get("test"))
        ]
        directory = str(PurePosixPath(path).parent)
        nearby = [
            node
            for node in pool
            if str(PurePosixPath(node.split("#", 1)[0][4:]).parent) == directory
        ]
        groups = (nearby, pool) if language in _GLOBAL_SCOPED else (nearby,)
        for group in groups:
            if len(group) == 1:
                return group
        return []

    # -- linking ---------------------------------------------------------------------

    def _merge_edge(
        self,
        source: str,
        target: str,
        kind: str,
        lines: Iterable[int],
        names: Iterable[str] = (),
    ) -> None:
        """Add an edge, or fold this occurrence into the one already there
        (keeping its kind: a test's import stays a ``tests`` edge)."""

        g = self.graph
        data = g.get_edge_data(source, target)
        if data is None:
            g.add_edge(source, target, kind=kind)
            data = g.edges[source, target]
        data["lines"] = sorted({*data.get("lines", ()), *lines})[:MAX_REFERENCE_LINES]
        added = list(names)
        if added or "names" in data:
            data["names"] = sorted({*data.get("names", ()), *added})

    def _link_file(self, path: str) -> None:
        g = self.graph
        outline = self.outlines.get(path)
        if outline is None:
            return
        source_file = file_id(path)
        info = self._import_info(path)
        imported: set[str] = set()
        for reference, target in info.resolved:
            if target.startswith("pkg:") and not g.has_node(target):
                g.add_node(
                    target, kind="package", label=target[4:], path="", directory=""
                )
            self._merge_edge(
                source_file,
                target,
                "imports",
                reference.lines,
                _display_names(reference, target, info.table),
            )
            if target.startswith("file:"):
                imported.add(target[5:])
                if is_test_path(path) and not is_test_path(target[5:]):
                    g.edges[source_file, target]["kind"] = "tests"
        for reference in outline.references:
            if reference.kind == "import":
                continue
            source = (
                symbol_id(path, reference.source)
                if reference.source and g.has_node(symbol_id(path, reference.source))
                else source_file
            )
            kind = (
                reference.kind
                if reference.kind in {"extends", "implements"}
                else "calls"
            )
            for target in self._resolve_reference(path, reference, info, imported):
                if target != source:
                    self._merge_edge(source, target, kind, reference.lines)

    def _rebuild_graph(self) -> None:
        self.graph = nx.DiGraph()
        self._imports = {}
        self._nodes_of = {}
        self._register_lookups()
        for path, outline in self.outlines.items():
            self._add_file_nodes(path, outline)
        for path in self.outlines:
            self._link_file(path)
        self.version += 1

    def _packages_of(self, path: str) -> set[str]:
        """The external packages a file's edges point at."""

        g = self.graph
        return {
            target
            for node in self._nodes_of.get(path, ())
            if g.has_node(node)
            for target in g.successors(node)
            if target.startswith("pkg:")
        }

    def _remove_file_nodes(self, path: str) -> None:
        self.graph.remove_nodes_from(self._nodes_of.pop(path, ()))

    def _drop_empty_folders(self, path: str) -> None:
        """Take out the folders above a file that hold nothing any more."""

        g = self.graph
        for folder in PurePosixPath(path).parents:
            node = dir_id("" if str(folder) == "." else str(folder))
            if node == dir_id("") or not g.has_node(node) or g.out_degree(node):
                return
            g.remove_node(node)

    def _outgoing_name_edges(self, path: str) -> None:
        """Drop a file's resolved import/call edges so they can be re-resolved."""

        g = self.graph
        doomed = [
            (u, v)
            for node in self._nodes_of.get(path, ())
            if g.has_node(node)
            for u, v, data in g.out_edges(node, data=True)
            if data.get("kind") != "contains"
        ]
        g.remove_edges_from(doomed)

    @staticmethod
    def _module_words(path: str) -> set[str]:
        """Words an import of ``path`` would contain: its stem, and its folder's
        name for an index or package file."""

        posix = PurePosixPath(path)
        words = {posix.stem}
        if posix.stem in {"index", "__init__", "mod", "lib", "main"}:
            words.add(posix.parent.name)
        return {word for word in words if word}

    def _apply_incremental(self, changed: set[str], names: set[str]) -> None:
        # Files whose edges may point into the changed files: importers of them,
        # files that reference any name they defined before or after, and files
        # whose imports could now name them (a new module someone imported).
        self._imports = {}
        affected: set[str] = set()
        for path in changed:
            node = file_id(path)
            if self.graph.has_node(node):
                for predecessor in self.graph.predecessors(node):
                    data = self.graph.nodes[predecessor]
                    if data.get("kind") == "file":
                        affected.add(str(data["path"]))
        words: set[str] = set()
        for path in changed:
            words |= self._module_words(path)
        for path, outline in self.outlines.items():
            if path in changed:
                continue
            for reference in outline.references:
                if reference.target in names or (
                    reference.kind == "import"
                    and words & set(re.split(r"[./:\\@-]+", reference.target))
                ):
                    affected.add(path)
                    break
        packages = {p for path in changed | affected for p in self._packages_of(path)}
        for path in changed:
            for node in self._nodes_of.get(path, ()):
                data = self.graph.nodes[node]
                self._symbols_by_name.get(str(data.get("label", "")), set()).discard(
                    node
                )
            self._remove_file_nodes(path)
            parts = path.split("/")
            for start in range(len(parts)):
                self._files_by_suffix["/".join(parts[start:])].discard(path)
            for key in [k for k, v in self._python_modules.items() if v == path]:
                del self._python_modules[key]
                # Another file may answer to the same name (two utils.py).
                stem = key.replace(".", "/")
                others = self._files_by_suffix.get(
                    f"{stem}.py", set()
                ) | self._files_by_suffix.get(f"{stem}/__init__.py", set())
                if others:
                    self._python_modules[key] = min(others, key=_nearest_root)
            current = self.outlines.get(path)
            if current is not None:
                self._register_file_lookups(path, current)
                self._add_file_nodes(path, current)
            else:
                self._drop_empty_folders(path)
        self._code_dirs = {
            ""
            if str(PurePosixPath(path).parent) == "."
            else str(PurePosixPath(path).parent)
            for path in self.outlines
        }
        for path in affected - changed:
            self._outgoing_name_edges(path)
        for path in changed | affected:
            if path in self.outlines:
                self._link_file(path)
        # A package nothing imports any more goes with its last import.
        self.graph.remove_nodes_from([p for p in packages if not self.graph.degree(p)])
        self.version += 1

    # -- views ----------------------------------------------------------------

    def stats(self) -> dict[str, Any]:
        with self._lock:
            if self._stats is not None and self._stats_version == self.version:
                return {**self._stats, "built_at": self.built_at}
            kinds = Counter(
                str(data.get("kind")) for _, data in self.graph.nodes(data=True)
            )
            self._stats_version = self.version
            self._stats = {
                "files": kinds.get("file", 0),
                "symbols": sum(
                    count
                    for kind, count in kinds.items()
                    if kind not in {"file", "directory", "package"}
                ),
                "packages": kinds.get("package", 0),
                "edges": self.graph.number_of_edges(),
                "loc": sum(outline.loc for outline in self.outlines.values()),
                "version": self.version,
                "built_at": self.built_at,
            }
            return dict(self._stats)

    def snapshot(self) -> CodeGraph:
        """A read-only copy to analyse without holding the lock.

        One copy per version, frozen, so repeated questions about an unchanged
        graph share it -- and the analyses cached on it -- instead of copying
        the whole graph each time.
        """

        with self._lock:
            if self._snapshot is None or self._snapshot_version != self.version:
                snapshot = self.graph.copy()
                nx.freeze(snapshot)
                self._snapshot = snapshot
                self._snapshot_version = self.version
            return self._snapshot
