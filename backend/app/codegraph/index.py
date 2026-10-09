"""The workspace graph: outlines on disk, resolved edges in memory.

Each file's outline is stored in SQLite (``<DATA_DIR>/graphs/<key>/index.db``)
with its content hash, so a restart re-parses only what changed. The graph
itself — directories, files, symbols and external packages, joined by
contains / imports / calls / extends / implements / tests edges — is rebuilt
from the outlines in memory and then kept current one file at a time: an edit
replaces that file's nodes and re-resolves only the files whose edges could
point at them.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, TypeAlias

import networkx as nx

from ..file_security import ensure_private_directory
from ..sandbox.process import scrubbed_environment
from ..tools.code.workspace_files import iter_workspace_files
from .extract import FileOutline, Reference, Symbol, extract, language_of

#: The workspace graph: node ids are strings, attributes are plain data.
CodeGraph: TypeAlias = "nx.DiGraph[str]"

#: Bump whenever extraction output changes: stored outlines are then re-parsed.
INDEX_VERSION = 2
MAX_INDEX_FILES = 40_000
MAX_FILE_BYTES = 1_500_000

_TEST_FILE = re.compile(
    r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*\.py$|_test\.(py|go)$"
    r"|\.(test|spec)\.[jt]sx?$|Tests?\.java$",
    re.IGNORECASE,
)
_VENDORED = re.compile(
    r"(^|/)(vendor|third_party|external|node_modules)/", re.IGNORECASE
)
_GENERATED = re.compile(
    r"(^|/)(generated|gen|__generated__)/|\.generated\.|_pb2\.py$|\.pb\.go$|\.min\.js$",
    re.IGNORECASE,
)
_JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".d.ts")


def file_id(path: str) -> str:
    return f"file:{path}"


def symbol_id(path: str, qualname: str) -> str:
    return f"sym:{path}#{qualname}"


def dir_id(path: str) -> str:
    return f"dir:{path or '.'}"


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


class WorkspaceIndex:
    """One workspace's outlines and graph. Thread-safe for one writer."""

    def __init__(self, root: Path, data_dir: Path) -> None:
        self.root = root.resolve()
        self.data_dir = data_dir
        ensure_private_directory(data_dir)
        self._db_path = data_dir / "index.db"
        self._lock = threading.RLock()
        self.outlines: dict[str, FileOutline] = {}
        self.graph: CodeGraph = nx.DiGraph()
        self.version = 0
        self.built_at: float | None = None
        self.churn: dict[str, int] = {}
        self._symbols_by_name: dict[str, set[str]] = defaultdict(set)
        self._python_modules: dict[str, str] = {}
        self._files_by_suffix: dict[str, set[str]] = defaultdict(set)
        self._init_db()

    # -- persistence ----------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self) -> None:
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
        with closing(self._connect()) as conn:
            for path, sha, mtime, size, payload in conn.execute(
                "SELECT path, sha, mtime, size, outline FROM files"
            ):
                try:
                    data = json.loads(payload)
                    outline = FileOutline(
                        path=data["path"],
                        language=data["language"],
                        loc=data["loc"],
                        symbols=[Symbol(**item) for item in data["symbols"]],
                        references=[Reference(**item) for item in data["references"]],
                    )
                except (KeyError, TypeError, ValueError):
                    continue
                stored[path] = (sha, float(mtime), int(size), outline)
        return stored

    @staticmethod
    def _payload(outline: FileOutline) -> str:
        return json.dumps(
            {
                "path": outline.path,
                "language": outline.language,
                "loc": outline.loc,
                "symbols": [vars(item) for item in outline.symbols],
                "references": [vars(item) for item in outline.references],
            },
            separators=(",", ":"),
        )

    # -- building -------------------------------------------------------------

    def _relative(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def _source_files(self) -> list[Path]:
        files: list[Path] = []
        for path in iter_workspace_files(self.root, self.root):
            if language_of(path.name) is None:
                continue
            files.append(path)
            if len(files) >= MAX_INDEX_FILES:
                break
        return files

    def build(self, progress: ProgressCallback | None = None) -> None:
        """Index everything, reusing stored outlines whose files did not change."""

        started = time.perf_counter()
        files = self._source_files()
        stored = self._load_stored()
        outlines: dict[str, FileOutline] = {}
        writes: list[tuple[str, str, float, int, str]] = []
        total = len(files)
        for done, path in enumerate(files, start=1):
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
            if progress and (done % 200 == 0 or done == total):
                progress(BuildProgress("parsing", done, total))
        with closing(self._connect()) as conn, conn:
            conn.executemany(
                "INSERT OR REPLACE INTO files(path, sha, mtime, size, outline) "
                "VALUES (?,?,?,?,?)",
                writes,
            )
            removed = set(stored) - set(outlines)
            conn.executemany("DELETE FROM files WHERE path=?", [(p,) for p in removed])
        churn = self._git_churn()
        if progress:
            progress(BuildProgress("linking", 0, 1))
        with self._lock:
            self.outlines = outlines
            self.churn = churn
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
                ["git", "log", "-n", "1000", "--name-only", "--format="],
                cwd=self.root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                env=scrubbed_environment(),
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

    def update_files(self, paths: Iterable[Path]) -> set[str]:
        """Re-index changed or deleted files; returns the relative paths touched."""

        touched: set[str] = set()
        writes: list[tuple[str, str, float, int, str]] = []
        deletes: list[str] = []
        new_outlines: dict[str, FileOutline | None] = {}
        for path in paths:
            try:
                relative = self._relative(path.resolve())
            except ValueError:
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
        with closing(self._connect()) as conn, conn:
            conn.executemany(
                "INSERT OR REPLACE INTO files(path, sha, mtime, size, outline) "
                "VALUES (?,?,?,?,?)",
                writes,
            )
            conn.executemany("DELETE FROM files WHERE path=?", [(p,) for p in deletes])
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
            self._apply_incremental(set(new_outlines), names)
        return touched

    # -- graph construction ---------------------------------------------------

    def _register_lookups(self) -> None:
        self._symbols_by_name = defaultdict(set)
        self._python_modules = {}
        self._files_by_suffix = defaultdict(set)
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
                self._python_modules.setdefault(".".join(parts[start:]), path)
        parts = path.split("/")
        for start in range(len(parts)):
            self._files_by_suffix["/".join(parts[start:])].add(path)

    def _unregister_file_lookups(self, path: str, outline: FileOutline) -> None:
        for symbol in outline.symbols:
            self._symbols_by_name[symbol.name].discard(symbol_id(path, symbol.qualname))
        for key in [k for k, v in self._python_modules.items() if v == path]:
            del self._python_modules[key]
        parts = path.split("/")
        for start in range(len(parts)):
            self._files_by_suffix["/".join(parts[start:])].discard(path)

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
        for symbol in outline.symbols:
            sid = symbol_id(path, symbol.qualname)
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
                if found:
                    return file_id(found)
            return f"pkg:{parts[0]}"
        if language in {"javascript", "typescript", "tsx"}:
            if target.startswith("."):
                js_base = os.path.normpath(str(directory / target)).replace("\\", "/")
                js_base = js_base.removeprefix("./")
                for candidate in [
                    js_base,
                    *(js_base + ext for ext in _JS_EXTENSIONS),
                    *(f"{js_base}/index{ext}" for ext in _JS_EXTENSIONS),
                ]:
                    if candidate in self.outlines:
                        return file_id(candidate)
                return None
            name = (
                "/".join(target.split("/")[:2])
                if target.startswith("@")
                else target.split("/")[0]
            )
            return f"pkg:{name}" if name else None
        if language in {"c", "cpp"}:
            local = str(directory / target).removeprefix("./")
            if local in self.outlines:
                return file_id(local)
            matches = self._files_by_suffix.get(target)
            if matches and len(matches) == 1:
                return file_id(next(iter(matches)))
            return None
        if language == "java":
            suffix = target.replace(".", "/") + ".java"
            matches = self._files_by_suffix.get(suffix)
            if matches:
                return file_id(sorted(matches)[0])
            return f"pkg:{'.'.join(target.split('.')[:2])}"
        if language == "rust":
            parts = [
                p
                for p in target.split("::")
                if p not in {"crate", "self", "super", "*"}
            ]
            for end in range(len(parts), 0, -1):
                stem = "/".join(parts[:end])
                for suffix in (f"{stem}.rs", f"{stem}/mod.rs"):
                    matches = self._files_by_suffix.get(suffix)
                    if matches:
                        return file_id(sorted(matches)[0])
            return (
                f"pkg:{parts[0]}"
                if parts and not target.startswith(("crate", "self", "super"))
                else None
            )
        if language == "go":
            for length in (3, 2, 1):
                tail = "/".join(target.split("/")[-length:])
                for candidate in self.outlines:
                    if str(PurePosixPath(candidate).parent).endswith(tail):
                        return dir_id(str(PurePosixPath(candidate).parent))
            return f"pkg:{target}"
        return None

    def _resolve_name(self, path: str, name: str, imported: set[str]) -> list[str]:
        candidates = self._symbols_by_name.get(name)
        if not candidates:
            return []
        same_file = [c for c in candidates if c.startswith(f"sym:{path}#")]
        if same_file:
            return same_file[:1]
        from_imports = [c for c in candidates if c.split("#", 1)[0][4:] in imported]
        if from_imports:
            return from_imports[:2]
        return list(candidates) if len(candidates) == 1 else []

    def _link_file(self, path: str) -> None:
        g = self.graph
        outline = self.outlines.get(path)
        if outline is None:
            return
        source_file = file_id(path)
        imported: set[str] = set()
        for reference in outline.references:
            if reference.kind != "import":
                continue
            target = self._resolve_import(path, outline, reference.target)
            if target is None or target == source_file:
                continue
            if target.startswith("pkg:") and not g.has_node(target):
                g.add_node(
                    target, kind="package", label=target[4:], path="", directory=""
                )
            g.add_edge(source_file, target, kind="imports")
            if target.startswith("file:"):
                imported.add(target[5:])
                if is_test_path(path) and not is_test_path(target[5:]):
                    g.add_edge(source_file, target, kind="tests")
        for reference in outline.references:
            if reference.kind == "import":
                continue
            source = (
                symbol_id(path, reference.source)
                if reference.source and g.has_node(symbol_id(path, reference.source))
                else source_file
            )
            for target in self._resolve_name(path, reference.target, imported):
                if target == source:
                    continue
                kind = (
                    reference.kind
                    if reference.kind in {"extends", "implements"}
                    else "calls"
                )
                if not g.has_edge(source, target):
                    g.add_edge(source, target, kind=kind)

    def _rebuild_graph(self) -> None:
        self.graph = nx.DiGraph()
        self._register_lookups()
        for path, outline in self.outlines.items():
            self._add_file_nodes(path, outline)
        for path in self.outlines:
            self._link_file(path)
        self.version += 1

    def _remove_file_nodes(self, path: str) -> None:
        g = self.graph
        prefix = f"sym:{path}#"
        doomed = [
            node
            for node in g.nodes
            if node == file_id(path) or str(node).startswith(prefix)
        ]
        g.remove_nodes_from(doomed)

    def _outgoing_name_edges(self, path: str) -> None:
        """Drop a file's resolved import/call edges so they can be re-resolved."""

        g = self.graph
        prefix = f"sym:{path}#"
        nodes = [file_id(path), *(n for n in g.nodes if str(n).startswith(prefix))]
        doomed = [
            (u, v)
            for node in nodes
            if g.has_node(node)
            for u, v, data in g.out_edges(node, data=True)
            if data.get("kind") != "contains"
        ]
        g.remove_edges_from(doomed)

    def _apply_incremental(self, changed: set[str], names: set[str]) -> None:
        # Files whose edges may point into the changed files: importers of
        # them and files that reference any name they defined before or after.
        affected: set[str] = set()
        for path in changed:
            node = file_id(path)
            if self.graph.has_node(node):
                for predecessor in self.graph.predecessors(node):
                    data = self.graph.nodes[predecessor]
                    if data.get("kind") == "file":
                        affected.add(str(data["path"]))
        for path, outline in self.outlines.items():
            if path in changed:
                continue
            if any(reference.target in names for reference in outline.references):
                affected.add(path)
        for path in changed:
            old_nodes_prefix = f"sym:{path}#"
            for node in [
                n for n in self.graph.nodes if str(n).startswith(old_nodes_prefix)
            ]:
                data = self.graph.nodes[node]
                self._symbols_by_name.get(str(data.get("label", "")), set()).discard(
                    node
                )
            self._remove_file_nodes(path)
            for key in [k for k, v in self._python_modules.items() if v == path]:
                del self._python_modules[key]
            parts = path.split("/")
            for start in range(len(parts)):
                self._files_by_suffix["/".join(parts[start:])].discard(path)
            current = self.outlines.get(path)
            if current is not None:
                self._register_file_lookups(path, current)
                self._add_file_nodes(path, current)
        for path in affected - changed:
            self._outgoing_name_edges(path)
        for path in changed | affected:
            if path in self.outlines:
                self._link_file(path)
        self.version += 1

    # -- views ----------------------------------------------------------------

    def stats(self) -> dict[str, Any]:
        with self._lock:
            kinds = Counter(
                str(data.get("kind")) for _, data in self.graph.nodes(data=True)
            )
            return {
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

    def snapshot(self) -> CodeGraph:
        """A copy to analyse without holding the lock."""

        with self._lock:
            return self.graph.copy()
