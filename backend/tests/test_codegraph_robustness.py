"""The code graph in everyday use: odd source files, folders renamed in one step, a
damaged index, a workspace kept under a folder named ``build``, and closing Flow
while a repository is still being read.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from watchfiles import Change

from app.codegraph import runtime as runtime_module
from app.codegraph import services
from app.codegraph.extract import extract
from app.codegraph.index import BuildStopped, WorkspaceIndex
from app.codegraph.runtime import CodeGraphRuntime


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _edges(index: WorkspaceIndex) -> set[tuple[str, str, str]]:
    return {(u, v, d["kind"]) for u, v, d in index.graph.edges(data=True)}


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    return _write(
        tmp_path / "ws",
        {
            "src/core.py": "def helper():\n    return 1\n",
            "src/deep/inner.py": "from src.core import helper\n\nhelper()\n",
            "main.py": "from src.core import helper\n\nhelper()\n",
        },
    )


# -- source files --------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "source"),
    [
        ("words.js", "const w = " + " + ".join(["'a'"] * 3_000) + ";\n"),
        ("chain.js", "q" + ".then(function () { return 1; })" * 1_000 + ";\n"),
        ("nested.py", "x = " + "(" * 900 + "1" + ")" * 900 + "\n"),
    ],
    ids=["words", "chain", "parentheses"],
)
def test_a_deeply_nested_file_is_read_and_does_not_end_the_index(
    tmp_path: Path, name: str, source: str
) -> None:
    after = "function tail() {}\n" if name.endswith(".js") else "def tail(): pass\n"
    outline = extract(name, (source + after).encode())
    assert [symbol.name for symbol in outline.symbols] == ["tail"]

    root = _write(tmp_path / "ws", {name: source, "ok.py": "def fine(): pass\n"})
    index = WorkspaceIndex(root, tmp_path / "data")
    index.build()
    assert index.graph.has_node("sym:ok.py#fine")


def test_a_call_on_a_whole_wrapped_script_is_quick() -> None:
    source = "(function () {" * 60 + "a.b(1);" * 40_000 + "})()" * 60

    started = time.perf_counter()
    outline = extract("bundle.js", source.encode())

    assert [ref.target for ref in outline.references] == ["b"]
    assert time.perf_counter() - started < 20


def test_a_raw_docstring_loses_its_quotes_and_private_classes_have_methods() -> None:
    outline = extract(
        "a.py", b'class _Hidden:\n    r"""Reads \\d."""\n\n    def run(self): pass\n'
    )

    assert outline.symbols[0].doc == "Reads \\d."
    assert outline.symbols[1].kind == "method"


def test_a_c_include_may_go_up_a_folder(tmp_path: Path) -> None:
    root = _write(
        tmp_path / "ws",
        {
            "src/main.c": '#include "../include/util.h"\nint main() { return 0; }\n',
            "include/util.h": "int util(void);\n",
            "other/util.h": "int util(void);\n",
        },
    )
    index = WorkspaceIndex(root, tmp_path / "data")
    index.build()

    assert ("file:src/main.c", "file:include/util.h", "imports") in _edges(index)


def test_self_means_the_class_around_it_and_a_bare_name_the_module(
    tmp_path: Path,
) -> None:
    source = (
        "def load(): pass\n\n"
        "class First:\n"
        "    def load(self): pass\n"
        "    def go(self):\n        self.load()\n        load()\n\n"
        "class Second:\n"
        "    def load(self): pass\n"
        "    def go(self):\n        self.load()\n"
    )
    index = WorkspaceIndex(_write(tmp_path / "ws", {"a.py": source}), tmp_path / "d")
    index.build()

    calls = {(u, v) for u, v, kind in _edges(index) if kind == "calls"}
    assert calls == {
        ("sym:a.py#First.go", "sym:a.py#First.load"),
        ("sym:a.py#First.go", "sym:a.py#load"),
        ("sym:a.py#Second.go", "sym:a.py#Second.load"),
    }


# -- changes on disk -------------------------------------------------------------


def test_a_folder_renamed_in_one_step_moves_in_the_graph(
    tmp_path: Path, workspace: Path
) -> None:
    index = WorkspaceIndex(workspace, tmp_path / "data")
    index.build()

    (workspace / "src").rename(workspace / "lib")
    # What the watcher reports for it: the two folders, and no file.
    index.update_files([workspace / "src", workspace / "lib"])

    assert set(index.outlines) == {"lib/core.py", "lib/deep/inner.py", "main.py"}
    assert not index.graph.has_node("dir:src") and index.graph.has_node("dir:lib/deep")
    incremental = _edges(index)
    index.build()
    assert _edges(index) == incremental


def test_a_folder_moved_away_leaves_the_graph(tmp_path: Path, workspace: Path) -> None:
    index = WorkspaceIndex(workspace, tmp_path / "data")
    index.build()

    (workspace / "src").rename(tmp_path / "elsewhere")
    index.update_files([workspace / "src"])

    assert set(index.outlines) == {"main.py"}


def test_a_package_leaves_the_graph_with_its_last_import(
    tmp_path: Path, workspace: Path
) -> None:
    index = WorkspaceIndex(workspace, tmp_path / "data")
    _write(workspace, {"a.py": "import requests\n", "b.py": "import requests\n"})
    index.build()

    _write(workspace, {"a.py": "x = 1\n"})
    index.update_files([workspace / "a.py"])
    assert index.graph.has_node("pkg:requests")
    _write(workspace, {"b.py": "x = 1\n"})
    index.update_files([workspace / "b.py"])

    assert not index.graph.has_node("pkg:requests")


def test_a_change_in_a_folder_git_ignores_stays_out(
    tmp_path: Path, workspace: Path
) -> None:
    _write(workspace, {".gitignore": "out/\n*.gen.py\n"})
    index = WorkspaceIndex(workspace, tmp_path / "data")
    index.build()
    before = set(index.outlines)

    _write(
        workspace, {"out/x.py": "a = 1\n", "src/y.gen.py": "", "dist/z.py": "b = 1\n"}
    )
    touched = index.update_files(
        [workspace / "out", workspace / "src/y.gen.py", workspace / "dist/z.py"]
    )

    assert touched == set() and set(index.outlines) == before


def test_which_changes_concern_the_graph(tmp_path: Path) -> None:
    root = tmp_path / "build" / "project"
    (root / "added").mkdir(parents=True)

    def concerns(change: Change, relative: str) -> bool:
        return runtime_module.concerns_graph(
            root, change, str(root / relative), lambda folder: folder == "gone"
        )

    # The workspace sits under a folder named ``build``; that is not its business.
    assert concerns(Change.modified, "src/a.py")
    assert concerns(Change.modified, "tsconfig.json")
    assert concerns(Change.added, "added") and concerns(Change.deleted, "gone")
    assert not concerns(Change.modified, "node_modules/x/a.js")
    assert not concerns(Change.deleted, "notes")
    assert not concerns(Change.modified, "readme.md")


def test_the_watcher_follows_a_renamed_folder(tmp_path: Path, workspace: Path) -> None:
    async def scenario() -> list[str]:
        runtime = CodeGraphRuntime(tmp_path / "data")
        try:
            assert await runtime.graph(workspace, wait=30.0) is not None
            await asyncio.sleep(0.5)
            (workspace / "src").rename(workspace / "lib")
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                graph = await runtime.graph(workspace)
                if graph is not None and graph.has_node("file:lib/core.py"):
                    # ``pkg:src``, which main.py still imports, is right.
                    return [node for node in graph.nodes if "src/" in node]
                await asyncio.sleep(0.1)
            raise AssertionError("the renamed folder never reached the graph")
        finally:
            await runtime.shutdown()

    assert asyncio.run(scenario()) == []


# -- the stored index --------------------------------------------------------------


@pytest.mark.parametrize("when", ["before opening", "while open"])
def test_a_damaged_index_is_built_again(
    tmp_path: Path, workspace: Path, when: str
) -> None:
    stored = tmp_path / "data" / "index.db"
    index = WorkspaceIndex(workspace, tmp_path / "data")
    index.build()
    stored.write_bytes(b"not a database, " * 2_000)
    if when == "before opening":
        index = WorkspaceIndex(workspace, tmp_path / "data")

    index.build()

    assert index.graph.has_node("sym:src/core.py#helper")
    assert len(WorkspaceIndex(workspace, tmp_path / "data")._load_stored()) == 3


def test_a_build_told_to_stop_keeps_what_it_read(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.codegraph import index as index_module

    index = WorkspaceIndex(workspace, tmp_path / "data")
    real = index_module.extract

    def stop_after_one(path: str, data: bytes):
        index.stop_build()
        return real(path, data)

    monkeypatch.setattr(index_module, "extract", stop_after_one)
    with pytest.raises(index_module.BuildStopped):
        index.build()

    assert len(index._load_stored()) == 1


def test_an_edit_made_during_a_build_is_not_lost(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.codegraph import index as index_module

    index = WorkspaceIndex(workspace, tmp_path / "data")
    index.build()
    main = workspace / "main.py"
    main.write_text("def before(): pass\n", encoding="utf-8")
    read, go_on = threading.Event(), threading.Event()
    real = index_module.extract

    def pause(path: str, data: bytes):
        outline = real(path, data)
        if b"before" in data:
            read.set()
            go_on.wait(10)
        return outline

    monkeypatch.setattr(index_module, "extract", pause)
    building = threading.Thread(target=index.build)
    building.start()
    assert read.wait(10)
    main.write_text("def after(): pass\n", encoding="utf-8")
    updating = threading.Thread(target=index.update_files, args=([main],))
    updating.start()
    updating.join(0.5)
    go_on.set()
    building.join(20)
    updating.join(20)

    assert index.graph.has_node("sym:main.py#after")
    assert not index.graph.has_node("sym:main.py#before")


def test_reading_history_runs_no_program_the_repository_names(tmp_path: Path) -> None:
    root = _write(tmp_path / "ws", {"naïve.py": "x = 1\n"})

    def git(*args: str, env: dict[str, str] | None = None) -> str:
        done = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
            env={**os.environ, **(env or {})},
        )
        return done.stdout.strip()

    who = ("-c", "user.name=a", "-c", "user.email=a@example.com")
    git("init", "-q")
    git("add", ".")
    git(*who, "commit", "-qm", "one", "--no-gpg-sign")
    # A commit that claims a signature, and settings naming the program to check it.
    body = git("cat-file", "commit", "HEAD")
    head, _, message = body.partition("\n\n")
    signature = "-----BEGIN PGP SIGNATURE-----\n \n x\n -----END PGP SIGNATURE-----"
    signed = f"{head}\ngpgsig {signature}\n\n{message}\n"
    made = subprocess.run(
        ["git", "-C", str(root), "hash-object", "-t", "commit", "-w", "--stdin"],
        input=signed.encode(),
        capture_output=True,
        check=True,
    )
    git("reset", "-q", "--soft", made.stdout.decode().strip())
    marker = tmp_path / "ran"
    program = tmp_path / "gpg.sh"
    program.write_text(f'#!/bin/sh\ntouch "{marker.as_posix()}"\n', encoding="utf-8")
    program.chmod(0o755)
    git("config", "gpg.program", program.as_posix())
    git("config", "log.showSignature", "true")

    index = WorkspaceIndex(root, tmp_path / "data")
    index.build()

    assert not marker.exists()
    assert index.churn == {"naïve.py": 1}


# -- the runtime -------------------------------------------------------------------


def test_a_failing_build_is_not_started_over_by_every_status(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    builds: list[int] = []

    def fail(self, progress=None):
        builds.append(1)
        raise OSError("the drive went away")

    monkeypatch.setattr(WorkspaceIndex, "build", fail)

    async def scenario() -> list[str]:
        runtime = CodeGraphRuntime(tmp_path / "data", watch_enabled=lambda: False)
        states = []
        try:
            for _ in range(6):
                states.append((await runtime.status(workspace))["state"])
                await asyncio.sleep(0.05)
            await runtime.rebuild(workspace)
            await asyncio.sleep(0.1)
            return states
        finally:
            await runtime.shutdown()

    states = asyncio.run(scenario())
    assert states[-1] == "error"
    # The first one, and the one the user asked for.
    assert len(builds) == 2


def test_a_build_waiting_for_its_turn_can_be_stopped(
    tmp_path: Path, workspace: Path
) -> None:
    """Closing Flow while an update is being linked: the build behind it forgot
    that it had been told to stop, and read the whole repository first."""

    index = WorkspaceIndex(workspace, tmp_path / "data")
    before = index._stop_build
    with ThreadPoolExecutor(1) as pool:
        with index._writer:
            waiting = pool.submit(index.build)
            deadline = time.monotonic() + 5
            while index._stop_build is before and time.monotonic() < deadline:
                time.sleep(0.01)
            index.stop_build()
        with pytest.raises(BuildStopped):
            waiting.result(timeout=30)


def test_asking_for_a_rebuild_answers_that_it_is_building(
    tmp_path: Path, workspace: Path
) -> None:
    async def scenario() -> str:
        runtime = CodeGraphRuntime(tmp_path / "data", watch_enabled=lambda: False)
        try:
            assert await runtime.graph(workspace, wait=30.0) is not None
            return str((await runtime.rebuild(workspace)).state)
        finally:
            await runtime.shutdown()

    assert asyncio.run(scenario()) == "building"


def test_the_status_does_not_wait_on_the_event_loop(
    tmp_path: Path, workspace: Path
) -> None:
    """Counting waits for the graph's lock, which linking a large change holds."""

    async def scenario() -> float:
        runtime = CodeGraphRuntime(tmp_path / "data", watch_enabled=lambda: False)
        try:
            assert await runtime.graph(workspace, wait=30.0) is not None
            entry = await runtime.ensure(workspace)
            release = threading.Event()

            def hold() -> None:
                with entry.index._lock:
                    release.wait(5)

            holder = threading.Thread(target=hold)
            holder.start()
            await asyncio.sleep(0.1)
            asking = asyncio.create_task(runtime.status(workspace))
            started = time.monotonic()
            await asyncio.sleep(0.05)
            waited = time.monotonic() - started
            release.set()
            await asking
            holder.join()
            return waited
        finally:
            await runtime.shutdown()

    assert asyncio.run(scenario()) < 2


def test_turning_updates_on_catches_up_with_what_changed_meanwhile(
    tmp_path: Path, workspace: Path
) -> None:
    async def scenario() -> bool:
        watching = [False]
        runtime = CodeGraphRuntime(tmp_path / "data", watch_enabled=lambda: watching[0])
        try:
            assert await runtime.graph(workspace, wait=30.0) is not None
            _write(workspace, {"late.py": "def late(): pass\n"})
            watching[0] = True
            await runtime.ensure(workspace)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                graph = await runtime.graph(workspace, wait=1.0)
                if graph is not None and graph.has_node("sym:late.py#late"):
                    return True
                await asyncio.sleep(0.05)
            return False
        finally:
            await runtime.shutdown()

    assert asyncio.run(scenario())


# -- answers -----------------------------------------------------------------------


def test_the_id_of_something_gone_is_not_the_closest_name(
    tmp_path: Path, workspace: Path
) -> None:
    index = WorkspaceIndex(workspace, tmp_path / "data")
    index.build()
    graph = index.snapshot()

    assert services.resolve(graph, "file:src/cores.py") is None
    assert services.resolve(graph, "helper") == "sym:src/core.py#helper"
    with pytest.raises(KeyError):
        services.view(graph, level="symbols", focus="file:src/cores.py")
    with pytest.raises(KeyError):
        services.view(graph, level="symbols", focus="community:x")


def test_what_depends_on_a_method_depends_on_its_class_and_file(tmp_path: Path) -> None:
    root = _write(
        tmp_path / "ws",
        {
            "a.py": "class Store:\n    @staticmethod\n    def load(): pass\n",
            "b.py": "from a import Store\n\ndef use():\n    Store.load()\n",
        },
    )
    index = WorkspaceIndex(root, tmp_path / "data")
    index.build()
    graph = index.snapshot()

    for node in ("sym:a.py#Store.load", "sym:a.py#Store", "file:a.py"):
        found = {item["id"] for item in services.impact(graph, node)["nodes"]}
        assert "sym:b.py#use" in found, node
