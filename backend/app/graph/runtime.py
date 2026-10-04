"""GraphifyRuntime — build, update, and query a workspace code knowledge graph.

The graph is produced by the external ``graphify`` CLI (``pip install
graphifyy``) and lives in the workspace's own ``graphify-out/`` directory —
graphify's convention, which every ``update``/``query``/``path``/``explain``
subcommand defaults to. Storing it under DATA_DIR would force ``--graph``
plumbing onto every invocation while the extraction still scans the workspace.

Safety posture:
- The binary is never assumed: the packaged desktop app does not bundle it, so
  everything degrades to an actionable "not available" status.
- Builds and updates run as bounded subprocesses (wall-clock timeout, process
  tree kill) under ``scrubbed_environment()``. The scrubbed environment is what
  *guarantees* AST-only extraction: graphify's optional LLM community labeling
  auto-detects provider API keys and finds none.
- All invocations are argv-only (never a shell), with output caps.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..logging_security import reported_failure
from ..operations.models import OperationKind, OperationRecord, OperationStatus
from ..sandbox.process import (
    scrubbed_environment,
    subprocess_group_options,
    terminate_process_tree,
)

# Import the settings package before operations: settings.store and
# operations.models import each other, and that pre-existing cycle only
# resolves when app.settings finishes initializing first.
from ..settings.models import CodeGraphSettings, utc_now
from ..settings.service import SettingsService
from .view import (
    DEFAULT_VIEW_NODES,
    GraphIndex,
    GraphView,
    GraphViewError,
    build_index,
    symbols_from_index,
    view_from_index,
)

#: The only flags this module ever passes through. Everything else reaching
#: ``run_query`` is caller text and must stay positional — see the check there.
_FIXED_FLAGS = frozenset({"--budget", "--depth", "--top"})

#: The read-only graphify subcommands a caller may reach, and the single source
#: of truth for that decision. Three places used to spell this list out
#: independently -- the check in ``run_query``, the ``code_graph`` tool's
#: ``action`` enum, and the REST ``Literal`` in ``api/schemas.py`` -- which is
#: how the list drifted from what it was believed to permit the last time it was
#: touched. The other two now derive from or are asserted against this one, and
#: ``test_graph_action_contract.py`` fails if any of them disagrees.
GRAPH_QUERY_ACTIONS = frozenset({"query", "path", "explain", "affected", "god-nodes"})

_QUERY_TIMEOUT_S = 60.0
_MAX_QUERY_OUTPUT_CHARS = 24_000
_MAX_STATUS_PARSE_BYTES = 50 * 1024 * 1024
_PROGRESS_TAIL_CHARS = 1_000
#: graphify's own prose about the repository, rendered read-only in the app.
_MAX_OVERVIEW_DOC_BYTES = 512 * 1024
_MAX_OVERVIEW_DOC_CHARS = 400_000


class GraphifyError(RuntimeError):
    """A graphify invocation could not run or complete."""


@dataclass(frozen=True)
class GraphStatus:
    available: bool  # a usable graphify binary was found
    binary: str | None
    enabled: bool
    built: bool  # graphify-out/graph.json exists
    building: bool  # a build/update for this workspace is in flight
    node_count: int | None = None
    edge_count: int | None = None
    built_at: datetime | None = None
    graph_bytes: int | None = None
    last_error: str | None = None


def _graph_json(workspace_dir: str | Path) -> Path:
    return Path(workspace_dir) / "graphify-out" / "graph.json"


def _resolved_directory(path: Path) -> str | None:
    """The resolved path of ``path`` if it is a directory, else None."""

    return str(path.resolve()) if path.is_dir() else None


def _read_confined(root: Path, relative: str) -> str | None:
    """Read one bounded text file, refusing anything that escapes ``root``.

    The workspace is user-supplied, so ``graphify-out/`` is not a directory this
    process owns: a symlink dropped there would otherwise turn a documentation
    read into a read of any file the backend can reach.
    """

    candidate = root / relative
    try:
        if candidate.is_symlink() or not candidate.is_file():
            return None
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(root):
            return None
        if resolved.stat().st_size > _MAX_OVERVIEW_DOC_BYTES:
            text = resolved.read_text(encoding="utf-8", errors="replace")[
                :_MAX_OVERVIEW_DOC_CHARS
            ]
            return text + "\n\n*(truncated)*"
        return resolved.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


class GraphifyRuntime:
    def __init__(self, settings: SettingsService) -> None:
        self._settings = settings
        self._locks: dict[str, asyncio.Lock] = {}
        self._building: dict[str, OperationRecord] = {}
        self._build_tasks: dict[str, asyncio.Task[None]] = {}
        self._update_timers: dict[str, asyncio.Task[None]] = {}
        self._update_rearm: set[str] = set()
        self._last_error: dict[str, str] = {}
        # (path, mtime_ns, size) -> (node_count, edge_count) parse cache.
        self._count_cache: dict[str, tuple[int, int, int, int]] = {}
        # One indexed workspace at a time: (path, mtime_ns, size, index).
        # Deliberately not a per-workspace dict -- the index of a large repo is
        # the biggest object this process holds, and a user looks at one
        # workspace's map at a time. Keeping every workspace ever opened would
        # trade a re-parse nobody notices for memory that never comes back.
        self._index_cache: tuple[str, int, int, GraphIndex] | None = None

    # -- configuration -----------------------------------------------------

    def _config(self) -> CodeGraphSettings:
        try:
            return self._settings.get_settings().code_graph
        except Exception:
            return CodeGraphSettings()

    def resolve_binary(self) -> str | None:
        config = self._config()
        if config.binary_path is not None:
            candidate = Path(config.binary_path)
            return str(candidate) if candidate.exists() else None
        return shutil.which("graphify")

    # -- status ------------------------------------------------------------

    def status(self, workspace_dir: str | Path) -> GraphStatus:
        config = self._config()
        binary = self.resolve_binary()
        key = str(Path(workspace_dir).resolve())
        graph = _graph_json(workspace_dir)
        built = graph.is_file()
        node_count = edge_count = None
        built_at = None
        graph_bytes = None
        if built:
            try:
                stat = graph.stat()
                graph_bytes = stat.st_size
                built_at = datetime.fromtimestamp(stat.st_mtime, tz=UTC)
                if stat.st_size <= _MAX_STATUS_PARSE_BYTES:
                    node_count, edge_count = self._counts(
                        graph, stat.st_mtime_ns, stat.st_size
                    )
            except OSError:
                built = False
        return GraphStatus(
            available=binary is not None,
            binary=binary,
            enabled=config.enabled,
            built=built,
            building=key in self._building,
            node_count=node_count,
            edge_count=edge_count,
            built_at=built_at,
            graph_bytes=graph_bytes,
            last_error=self._last_error.get(key),
        )

    def _counts(
        self, graph: Path, mtime_ns: int, size: int
    ) -> tuple[int | None, int | None]:
        cached = self._count_cache.get(str(graph))
        if cached is not None and cached[0] == mtime_ns and cached[1] == size:
            return cached[2], cached[3]
        try:
            data = json.loads(graph.read_text(encoding="utf-8", errors="replace"))
            nodes = data.get("nodes")
            edges = data.get("edges") or data.get("links")
            node_count = len(nodes) if isinstance(nodes, list) else None
            edge_count = len(edges) if isinstance(edges, list) else None
        except Exception:
            return None, None
        if node_count is not None and edge_count is not None:
            self._count_cache[str(graph)] = (mtime_ns, size, node_count, edge_count)
        return node_count, edge_count

    # -- drawable views ----------------------------------------------------

    def _load_index(self, workspace_dir: str | Path) -> GraphIndex:
        """Parse and index this workspace's graph, reusing the last parse.

        Synchronous and potentially slow on a large graph: every caller reaches
        it through ``asyncio.to_thread`` so the event loop keeps serving the
        rest of the app while a 50 MB document is parsed.
        """

        graph = _graph_json(workspace_dir)
        try:
            stat = graph.stat()
        except OSError as exc:
            raise GraphifyError(
                "no code graph is built for this workspace yet; build it from "
                "the Graph panel, or it will build automatically in the "
                "background once a coding session starts."
            ) from exc
        if stat.st_size > _MAX_STATUS_PARSE_BYTES:
            raise GraphifyError(
                f"this workspace's graph is {stat.st_size // (1024 * 1024)} MB, "
                f"larger than the {_MAX_STATUS_PARSE_BYTES // (1024 * 1024)} MB "
                "this build will parse. Use the query box, which streams through "
                "graphify instead of loading the whole graph."
            )
        cached = self._index_cache
        key = str(graph)
        if (
            cached is not None
            and cached[0] == key
            and cached[1] == stat.st_mtime_ns
            and cached[2] == stat.st_size
        ):
            return cached[3]
        try:
            data = json.loads(graph.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError) as exc:
            raise GraphifyError(f"the code graph could not be read: {exc}") from exc
        try:
            index = build_index(data)
        except GraphViewError as exc:
            raise GraphifyError(str(exc)) from exc
        self._index_cache = (key, stat.st_mtime_ns, stat.st_size, index)
        return index

    async def graph_view(
        self,
        workspace_dir: str | Path,
        *,
        focus: str | None = None,
        group: str | None = None,
        depth: int = 2,
        limit: int = DEFAULT_VIEW_NODES,
    ) -> GraphView:
        """A bounded, drawable projection of the workspace graph."""

        index = await asyncio.to_thread(self._load_index, workspace_dir)
        try:
            return view_from_index(
                index, focus=focus, group=group, depth=depth, limit=limit
            )
        except GraphViewError as exc:
            raise GraphifyError(str(exc)) from exc

    async def graph_symbols(
        self, workspace_dir: str | Path, query: str, *, limit: int = 20
    ) -> list[dict[str, object]]:
        """Node labels matching ``query``, for ``@symbol`` completion."""

        if not query.strip():
            return []
        index = await asyncio.to_thread(self._load_index, workspace_dir)
        return symbols_from_index(index, query, limit=limit)

    async def overview_documents(
        self, workspace_dir: str | Path
    ) -> dict[str, str | None]:
        """graphify's own prose about the repository, if the build wrote any.

        ``GRAPH_REPORT.md`` and ``wiki/index.md`` are produced alongside
        graph.json and were never surfaced anywhere. Both are read strictly from
        inside ``graphify-out/`` and capped, because the workspace they live in
        is user-supplied and a symlink placed there must not become a read of an
        arbitrary file.
        """

        return await asyncio.to_thread(self._read_overview_documents, workspace_dir)

    def _read_overview_documents(
        self, workspace_dir: str | Path
    ) -> dict[str, str | None]:
        out = Path(workspace_dir) / "graphify-out"
        try:
            root = out.resolve(strict=True)
        except OSError:
            return {"report": None, "wiki": None}
        documents: dict[str, str | None] = {}
        for key, relative in (("report", "GRAPH_REPORT.md"), ("wiki", "wiki/index.md")):
            documents[key] = _read_confined(root, relative)
        return documents

    # -- build / update ----------------------------------------------------

    async def ensure_built(
        self,
        workspace_id: str,
        workspace_dir: str | Path,
        *,
        force: bool = False,
    ) -> OperationRecord | None:
        """Start a background graph build; coalesce duplicates per workspace.

        Returns the (new or already-running) operation record, or None when the
        integration cannot run (disabled, binary missing, workspace missing, or
        the graph already exists and ``force`` is False).
        """

        config = self._config()
        if not config.enabled:
            return None
        binary = self.resolve_binary()
        if binary is None:
            return None
        # Resolving the workspace touches the disk; keep it off the event loop.
        key = await asyncio.to_thread(_resolved_directory, Path(workspace_dir))
        if key is None:
            return None
        workspace = Path(workspace_dir)
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            active = self._building.get(key)
            if active is not None:
                return active
            if not force and await asyncio.to_thread(_graph_json(workspace).is_file):
                return None
            operation = self._settings.store.save_operation(
                OperationRecord(
                    kind=OperationKind.GRAPH_BUILD,
                    provider_id=workspace_id,
                    target=(workspace.name or str(workspace))[:200],
                    message=f"Waiting to index {workspace.name or workspace}",
                )
            )
            self._building[key] = operation
            task = asyncio.create_task(
                self._run_build(operation.id, key, binary, workspace, config),
                name=f"open-friday-graph-build-{operation.id}",
            )
            self._build_tasks[key] = task

            def remove_build(_task: asyncio.Task[None]) -> None:
                self._build_tasks.pop(key, None)

            task.add_done_callback(remove_build)
            return operation

    async def _run_build(
        self,
        operation_id: str,
        key: str,
        binary: str,
        workspace: Path,
        config: CodeGraphSettings,
    ) -> None:
        operation = self._settings.store.get_operation(operation_id)
        operation.status = OperationStatus.RUNNING
        operation.message = f"Indexing {operation.target} (AST only)"
        operation.started_at = utc_now()
        self._settings.store.save_operation(operation)
        try:
            tail = await self._run_cli(
                binary,
                ["extract", str(workspace), "--code-only"],
                cwd=workspace,
                timeout_s=config.build_timeout_seconds,
            )
            if not _graph_json(workspace).is_file():
                raise GraphifyError(
                    f"graphify finished but wrote "
                    f"no graph.json. Output tail: {tail[-500:]}"
                )
            self._last_error.pop(key, None)
            operation = self._settings.store.get_operation(operation_id)
            operation.status = OperationStatus.SUCCEEDED
            operation.progress = 1.0
            operation.message = f"Indexed {operation.target}"
            operation.error = None
            operation.finished_at = utc_now()
            self._settings.store.save_operation(operation)
        except asyncio.CancelledError:
            operation = self._settings.store.get_operation(operation_id)
            operation.status = OperationStatus.CANCELLED
            operation.message = f"Cancelled indexing {operation.target}"
            operation.finished_at = utc_now()
            self._settings.store.save_operation(operation)
            raise
        except Exception as exc:
            message = str(exc)[:2_000] or type(exc).__name__
            self._last_error[key] = message
            operation = self._settings.store.get_operation(operation_id)
            operation.status = OperationStatus.FAILED
            operation.message = f"Could not index {operation.target}"
            operation.error = message
            operation.finished_at = utc_now()
            self._settings.store.save_operation(operation)
        finally:
            self._building.pop(key, None)

    def schedule_update(self, workspace_dir: str | Path) -> None:
        """Debounced incremental re-extraction after a file change.

        Cancel-and-rearm: rapid successive edits collapse into one ``graphify
        update`` run once the workspace has been quiet for the debounce window.
        Failures land in status ``last_error`` — never in the agent turn.
        """

        config = self._config()
        if not (config.enabled and config.auto_update):
            return
        workspace = Path(workspace_dir)
        if self.resolve_binary() is None or not _graph_json(workspace).is_file():
            return
        key = str(workspace.resolve())
        existing = self._update_timers.get(key)
        if existing is not None and not existing.done():
            existing.cancel()
        self._update_timers[key] = asyncio.create_task(
            self._debounced_update(key, workspace, config.update_debounce_seconds),
            name=f"open-friday-graph-update-{workspace.name}",
        )

    async def _debounced_update(self, key: str, workspace: Path, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            if key in self._building:
                # A full build is in flight; run once more after it finishes.
                if key not in self._update_rearm:
                    self._update_rearm.add(key)
                    task = self._build_tasks.get(key)
                    if task is not None:
                        with reported_failure("_debounced_update"):
                            await asyncio.wait_for(task, timeout=3_600)
                    self._update_rearm.discard(key)
                else:
                    return
            binary = self.resolve_binary()
            if binary is None:
                return
            config = self._config()
            await self._run_cli(
                binary,
                ["update", str(workspace)],
                cwd=workspace,
                timeout_s=config.build_timeout_seconds,
            )
            self._last_error.pop(key, None)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._last_error[key] = f"graph update failed: {str(exc)[:1_500]}"
        finally:
            timer = self._update_timers.get(key)
            if timer is not None and timer.done():
                self._update_timers.pop(key, None)

    # -- queries -----------------------------------------------------------

    async def run_query(
        self,
        workspace_dir: str | Path,
        action: str,
        arguments: list[str],
    ) -> str:
        """Run a read-only graph subcommand and return its capped text output."""

        binary = self.resolve_binary()
        if binary is None:
            raise GraphifyError(
                "the graphify CLI is not installed — run `pip install graphifyy` "
                "or set its path in Settings > Code graph."
            )
        workspace = Path(workspace_dir)
        if not _graph_json(workspace).is_file():
            raise GraphifyError(
                "no code graph is built for this workspace yet; it builds "
                "automatically in the background, or can be started from the "
                "Graph panel."
            )
        if action not in GRAPH_QUERY_ACTIONS:
            raise GraphifyError(f"unsupported graph action: {action}")

        # Free-text arguments here originate from the model (via the code_graph
        # tool) or a REST caller, and land in graphify's positional slots. Today
        # graphify reads those positionally *before* it scans for flags, so a
        # value like "--graph=/etc/passwd" is treated as a node name and simply
        # does not match. That is a property of an external CLI the user
        # installs at a version of their choosing, not a guarantee this code
        # controls: if a future graphify moved these subcommands to argparse,
        # such a value would silently become a real flag. Rejecting a leading
        # dash keeps the boundary owned here.
        for value in arguments:
            if value.startswith("-") and value not in _FIXED_FLAGS:
                raise GraphifyError(
                    "graph query arguments must not begin with '-'; node names "
                    "and questions are positional."
                )
        return await self._run_cli(
            binary, [action, *arguments], cwd=workspace, timeout_s=_QUERY_TIMEOUT_S
        )

    # -- shared subprocess plumbing ----------------------------------------

    async def _run_cli(
        self,
        binary: str,
        arguments: list[str],
        *,
        cwd: Path,
        timeout_s: float,
    ) -> str:
        try:
            proc = await asyncio.create_subprocess_exec(
                binary,
                *arguments,
                cwd=str(cwd),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                stdin=asyncio.subprocess.DEVNULL,
                env=scrubbed_environment(),
                **subprocess_group_options(),
            )
        except OSError as exc:
            raise GraphifyError(f"could not start graphify: {exc}") from exc
        chunks: list[bytes] = []
        size = 0
        try:
            async with asyncio.timeout(max(1.0, float(timeout_s))):
                assert proc.stdout is not None
                while True:
                    chunk = await proc.stdout.read(65_536)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size <= 4 * _MAX_QUERY_OUTPUT_CHARS:
                        chunks.append(chunk)
                await proc.wait()
        except TimeoutError:
            await terminate_process_tree(proc)
            raise GraphifyError(
                f"graphify did not complete within {timeout_s:g} seconds."
            ) from None
        except asyncio.CancelledError:
            await terminate_process_tree(proc)
            raise
        output = b"".join(chunks).decode("utf-8", errors="replace")
        if len(output) > _MAX_QUERY_OUTPUT_CHARS:
            output = (
                output[:_MAX_QUERY_OUTPUT_CHARS]
                + f"\n[truncated — {len(output) - _MAX_QUERY_OUTPUT_CHARS} more chars]"
            )
        if proc.returncode != 0:
            raise GraphifyError(
                f"graphify exited with status {proc.returncode}: "
                f"{output[-800:] or '(no output)'}"
            )
        return output

    async def aclose(self) -> None:
        """Cancel timers and in-flight builds before shutdown."""

        tasks = [
            *(t for t in self._update_timers.values() if not t.done()),
            *(t for t in self._build_tasks.values() if not t.done()),
        ]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._update_timers.clear()
        self._build_tasks.clear()
        self._building.clear()
