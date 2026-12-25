"""How code connects: imported names, precise calls, project configs, the
folders view, connection details, outlines, hotspots and the repository map.

Real workspaces are indexed with tree-sitter; nothing is mocked.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import networkx as nx
import pytest

from app.codegraph import services
from app.codegraph.extract import Binding, extract
from app.codegraph.index import WorkspaceIndex
from app.codegraph.project import ProjectConfig, strip_jsonc
from app.codegraph.source import read_lines
from tests.links import directory_link
from tests.test_codegraph import _workspace
from tests.test_codegraph_areas import _graph as _areas_graph


def _write(root: Path, files: dict[str, str]) -> Path:
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    return root


def _index(tmp_path: Path, files: dict[str, str]) -> WorkspaceIndex:
    built = WorkspaceIndex(_write(tmp_path / "ws", files), tmp_path / "data")
    built.build()
    return built


def _imports(source: str, path: str = "a.py") -> dict[str, list[Binding]]:
    outline = extract(path, source.encode())
    return {ref.target: ref.names for ref in outline.references if ref.kind == "import"}


# -- extraction ----------------------------------------------------------------


def test_python_imports_record_the_names_they_bind():
    found = _imports(
        "import numpy as np\nimport os.path\nfrom .core import Base, helper as h\n"
        "from pkg import *\n"
    )
    assert found["numpy"] == [Binding("np", "")]
    assert found["os.path"] == [Binding("os.path", "")]
    assert found[".core"] == [Binding("Base", "Base"), Binding("h", "helper")]
    assert found["pkg"] == [Binding("*", "*")]
    # ``from .core import Base`` may also name a submodule: offered too.
    assert found[".core.Base"] == [Binding("Base", "")]


def test_javascript_imports_record_default_named_namespace_and_require():
    found = _imports(
        "import X, { a, b as c } from './m';\n"
        "import * as ns from './n';\n"
        "export { d, e as f } from './o';\n"
        "export * from './p';\n"
        "const { g, h: k } = require('./q');\n"
        "const lib = require('./r');\n",
        "a.js",
    )
    assert found["./m"] == [
        Binding("X", "default"),
        Binding("a", "a"),
        Binding("c", "b"),
    ]
    assert found["./n"] == [Binding("ns", "")]
    assert found["./o"] == [Binding("d", "d"), Binding("f", "e")]
    assert found["./p"] == [Binding("*", "*")]
    assert found["./q"] == [Binding("g", "g"), Binding("k", "h")]
    assert found["./r"] == [Binding("lib", "")]


def test_typescript_type_imports_and_import_require():
    found = _imports(
        "import type { T } from './t';\nimport u = require('./u');\n", "a.ts"
    )
    assert found["./t"] == [Binding("T", "T")]
    assert found["./u"] == [Binding("u", "")]


def test_rust_go_and_java_imports_bind_names():
    rust = _imports("use crate::a::b::{c, d as e};\nuse super::h;\n", "src/x.rs")
    assert rust["crate::a::b"] == [Binding("c", "c"), Binding("e", "d")]
    assert rust["super"] == [Binding("h", "h")]
    go = _imports(
        'package p\nimport (\n f "fmt"\n "example.com/app/pkg/z"\n'
        ' "gopkg.in/yaml.v3"\n)\n',
        "main.go",
    )
    assert go["fmt"] == [Binding("f", "")]
    assert go["example.com/app/pkg/z"] == [Binding("z", "")]
    assert go["gopkg.in/yaml.v3"] == [Binding("yaml", "")]
    java = _imports("import a.b.C;\nimport static a.b.D.m;\nclass X {}\n", "X.java")
    assert java["a.b.C"] == [Binding("C", "C")]
    assert java["a.b.D"] == [Binding("m", "D.m")]


def test_calls_record_their_receiver_and_every_line():
    outline = extract(
        "a.py",
        b"import json\n\n\ndef go():\n    json.dumps(1)\n    json.dumps(2)\n"
        b"    App().start()\n",
    )
    calls = {
        (ref.target, ref.receiver): ref.lines
        for ref in outline.references
        if ref.kind == "call"
    }
    assert calls[("dumps", "json")] == [5, 6]
    assert ("start", "App") in calls


# -- the index: names and precise calls -------------------------------------------


def test_import_edges_carry_the_names_brought_in(tmp_path: Path):
    index = WorkspaceIndex(_workspace(tmp_path / "ws"), tmp_path / "data")
    index.build()
    graph = index.snapshot()
    edge = graph.get_edge_data("file:pkg/app.py", "file:pkg/core.py")
    assert edge["names"] == ["Base", "helper"]
    assert edge["lines"] == [1]
    ts = graph.get_edge_data("file:web/main.ts", "file:web/util.ts")
    assert ts["names"] == ["add"]
    # A default import is labelled with the name the file gives it.
    react = graph.get_edge_data("file:web/main.ts", "pkg:react")
    assert react["names"] == ["React"]


def test_a_call_through_a_module_alias_reaches_that_module(tmp_path: Path):
    index = _index(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "pkg/services.py": "def search():\n    return 1\n",
            "pkg/other.py": "def search():\n    return 2\n",
            "pkg/api.py": (
                "import pkg.services as services\n\n\n"
                "def handler():\n    return services.search()\n"
            ),
        },
    )
    graph = index.snapshot()
    assert graph.has_edge("sym:pkg/api.py#handler", "sym:pkg/services.py#search")
    assert not graph.has_edge("sym:pkg/api.py#handler", "sym:pkg/other.py#search")


def test_a_call_through_an_external_module_never_lands_on_a_local_name(
    tmp_path: Path,
):
    index = _index(
        tmp_path,
        {
            "codec.py": "def dumps(value):\n    return str(value)\n",
            "app.py": "import json\n\n\ndef save():\n    return json.dumps({})\n",
        },
    )
    assert not index.snapshot().has_edge("sym:app.py#save", "sym:codec.py#dumps")


def test_the_standard_library_is_not_a_project_file_of_the_same_name(tmp_path: Path):
    """app/utils/logging.py is ``app.utils.logging``; ``import logging`` is Python's."""
    for name, text in {
        "app/utils/logging.py": "def getLogger(name):\n    return name\n",
        "app/main.py": "import logging\n\nlog = logging.getLogger('a')\n",
        "app/setup.py": "from app.utils.logging import getLogger\ngetLogger('b')\n",
        # At the top of the project a file does stand in for the library's own.
        "queue.py": "def put(item):\n    return item\n",
        "worker.py": "import queue\n\nqueue.put(1)\n",
    }.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")
    index = WorkspaceIndex(tmp_path, tmp_path.parent / f"{tmp_path.name}-index")
    index.build()
    graph = index.snapshot()

    def uses(source: str) -> set[str]:
        return {
            str(target)
            for _, target, data in graph.out_edges(f"file:{source}", data=True)
            if data.get("kind") in {"imports", "calls"}
        }

    own = "file:app/utils/logging.py"
    assert "pkg:logging" in uses("app/main.py")
    assert not any("app/utils/logging.py" in str(item) for item in uses("app/main.py"))
    assert own in uses("app/setup.py")
    assert "file:queue.py" in uses("worker.py")


def test_a_projects_package_named_like_a_standard_one_keeps_its_own_modules(
    tmp_path: Path,
):
    """Python has an ``email``, and no ``email.sender``: that one is the project's."""
    index = _index(
        tmp_path,
        {
            "backend/email/__init__.py": "",
            "backend/email/sender.py": "def send(to):\n    return to\n",
            "backend/profile/models.py": "class Profile:\n    pass\n",
            "backend/test/helpers.py": "def make():\n    return 1\n",
            # The library does have modules of these names.
            "backend/app/http/client.py": "class HTTPConnection:\n    pass\n",
            "backend/app/logging/config.py": "def dictConfig(settings):\n    pass\n",
            "backend/app/os/path.py": "def join(*parts):\n    return parts\n",
            "backend/app/orders.py": (
                "import http.client\n"
                "import logging.config\n"
                "import os.path\n"
                "from email import sender\n"
                "from email.sender import send\n"
                "from profile.models import Profile\n\n"
                "def order(to):\n"
                "    http.client.HTTPConnection(to)\n"
                "    sender.send(to)\n"
                "    return send(to)\n"
            ),
            "backend/app/check.py": "from test.helpers import make\n\nmake()\n",
        },
    )
    graph = index.snapshot()

    def imported(source: str) -> set[str]:
        return {
            str(target)
            for _, target, data in graph.out_edges(f"file:{source}", data=True)
            if data.get("kind") == "imports"
        }

    assert imported("backend/app/orders.py") == {
        "file:backend/email/sender.py",
        "file:backend/profile/models.py",
        # ``from email import …`` alone could be either one.
        "pkg:email",
        "pkg:http",
        "pkg:logging",
        "pkg:os",
    }
    assert "file:backend/test/helpers.py" in {
        str(target) for target in graph.successors("file:backend/app/check.py")
    }
    assert graph.has_edge(
        "sym:backend/app/orders.py#order", "sym:backend/email/sender.py#send"
    )


def test_from_package_import_submodule_binds_the_module(tmp_path: Path):
    index = _index(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "pkg/sub.py": "def fn():\n    return 1\n",
            "app.py": "from pkg import sub\n\n\ndef go():\n    return sub.fn()\n",
        },
    )
    graph = index.snapshot()
    assert graph.has_edge("sym:app.py#go", "sym:pkg/sub.py#fn")
    assert graph.has_edge("file:app.py", "file:pkg/sub.py")
    # The package's __init__ is imported too, but ``sub`` is not one of its names.
    assert "sub" not in graph.edges["file:app.py", "file:pkg/__init__.py"].get(
        "names", []
    )


def test_a_re_export_is_followed_to_the_definition(tmp_path: Path):
    index = _index(
        tmp_path,
        {
            "pkg/__init__.py": "from .core import helper\n",
            "pkg/core.py": "def helper():\n    return 1\n",
            "app.py": "from pkg import helper\n\n\ndef go():\n    return helper()\n",
            "web/util.ts": "export function add(a: number) { return a; }\n",
            "web/index.ts": 'export { add } from "./util";\n',
            "web/main.ts": (
                'import { add } from "./index";\n\n'
                "export function run() { return add(1); }\n"
            ),
        },
    )
    graph = index.snapshot()
    assert graph.has_edge("sym:app.py#go", "sym:pkg/core.py#helper")
    assert graph.has_edge("sym:web/main.ts#run", "sym:web/util.ts#add")


def test_typescript_path_aliases_resolve_to_files(tmp_path: Path):
    index = _index(
        tmp_path,
        {
            "web/tsconfig.base.json": (
                '{\n  // shared\n  "compilerOptions": {\n    "baseUrl": ".",\n'
                '    "paths": { "@/*": ["src/*"], },\n  },\n}\n'
            ),
            "web/tsconfig.json": '{ "extends": "./tsconfig.base.json" }\n',
            "web/src/lib/x.ts": "export function helper() { return 1; }\n",
            "web/src/app.ts": (
                'import { helper } from "@/lib/x";\n\nexport const value = helper();\n'
            ),
            "web/src/esm.ts": 'import { helper } from "./lib/x.js";\n',
        },
    )
    graph = index.snapshot()
    assert graph.has_edge("file:web/src/app.ts", "file:web/src/lib/x.ts")
    assert not graph.has_node("pkg:@/lib")
    assert graph.has_edge("file:web/src/app.ts", "sym:web/src/lib/x.ts#helper")
    # An ES-module import names the emitted .js file of a .ts source.
    assert graph.has_edge("file:web/src/esm.ts", "file:web/src/lib/x.ts")


def test_a_changed_tsconfig_relinks_the_workspace(tmp_path: Path):
    index = _index(
        tmp_path,
        {
            "src/lib/x.ts": "export const X = 1;\n",
            "src/app.ts": 'import { X } from "@/lib/x";\n',
        },
    )
    assert index.snapshot().has_edge("file:src/app.ts", "pkg:@/lib")
    config = tmp_path / "ws" / "tsconfig.json"
    config.write_text(
        '{"compilerOptions": {"paths": {"@/*": ["./src/*"]}}}', encoding="utf-8"
    )
    assert index.update_files([config]) == {"tsconfig.json"}
    assert index.snapshot().has_edge("file:src/app.ts", "file:src/lib/x.ts")


def test_go_imports_resolve_through_go_mod(tmp_path: Path):
    index = _index(
        tmp_path,
        {
            "go.mod": "module example.com/app\n\ngo 1.22\n",
            "pkg/z/z.go": "package z\n\nfunc Run() {}\n",
            "internal/fmt/fmt.go": "package fmt\n\nfunc Local() {}\n",
            "main.go": (
                'package main\n\nimport (\n  "fmt"\n  "example.com/app/pkg/z"\n)\n\n'
                "func main() {\n  z.Run()\n  fmt.Println()\n}\n"
            ),
        },
    )
    graph = index.snapshot()
    assert graph.has_edge("file:main.go", "dir:pkg/z")
    assert graph.has_edge("sym:main.go#main", "sym:pkg/z/z.go#Run")
    # The standard library is not the workspace's own internal/fmt.
    assert graph.has_edge("file:main.go", "pkg:fmt")
    assert not graph.has_edge("file:main.go", "dir:internal/fmt")


def test_rust_super_and_java_static_imports_resolve(tmp_path: Path):
    index = _index(
        tmp_path,
        {
            "src/a/mod.rs": "pub fn h() {}\n",
            "src/a/b.rs": "use super::h;\n\nfn x() { h(); }\n",
            "com/x/D.java": "package com.x;\npublic class D { static void m() {} }\n",
            "com/x/X.java": (
                "package com.x;\nimport static com.x.D.m;\n"
                "public class X { void f() { m(); } }\n"
            ),
        },
    )
    graph = index.snapshot()
    assert graph.has_edge("sym:src/a/b.rs#x", "sym:src/a/mod.rs#h")
    assert graph.has_edge("sym:com/x/X.java#X.f", "sym:com/x/D.java#D.m")


def test_call_edges_keep_every_line(tmp_path: Path):
    index = _index(
        tmp_path,
        {
            "a.py": "def f():\n    return 1\n\n\ndef g():\n    f()\n    f()\n",
        },
    )
    assert index.snapshot().edges["sym:a.py#g", "sym:a.py#f"]["lines"] == [6, 7]


def test_a_new_module_imported_only_by_name_is_linked_when_it_appears(
    tmp_path: Path,
):
    index = _index(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "pkg/user.py": "from pkg.later import LIMIT\n",
        },
    )
    later = tmp_path / "ws" / "pkg" / "later.py"
    later.write_text("LIMIT = 3\n", encoding="utf-8")
    index.update_files([later])
    edge = index.snapshot().get_edge_data("file:pkg/user.py", "file:pkg/later.py")
    assert edge is not None and edge["names"] == ["LIMIT"]


# -- snapshots and caching ---------------------------------------------------------


def test_a_snapshot_is_shared_until_the_graph_changes_and_cannot_be_changed(
    tmp_path: Path,
):
    index = WorkspaceIndex(_workspace(tmp_path / "ws"), tmp_path / "data")
    index.build()
    first = index.snapshot()
    assert index.snapshot() is first
    assert nx.is_frozen(first)
    with pytest.raises(nx.NetworkXError):
        first.add_node("x")
    # Whole-graph analyses are computed once per snapshot.
    assert services.pagerank(first) is services.pagerank(first)
    assert services.communities(first) is services.communities(first)

    core = tmp_path / "ws" / "pkg" / "core.py"
    core.write_text(core.read_text(encoding="utf-8") + "\n\ndef more():\n    pass\n")
    index.update_files([core])
    assert index.snapshot() is not first
    assert index.snapshot().has_node("sym:pkg/core.py#more")


# -- details ----------------------------------------------------------------------


@pytest.fixture
def graph(tmp_path: Path):
    index = WorkspaceIndex(_workspace(tmp_path / "ws"), tmp_path / "data")
    index.build()
    return index.snapshot()


def test_details_name_what_is_imported_and_who_imports_a_symbol(graph):
    app = services.details(graph, "file:pkg/app.py")
    core_import = next(
        item for item in app["imports"] if item["id"] == "file:pkg/core.py"
    )
    assert core_import["names"] == ["Base", "helper"]
    helper = services.details(graph, "sym:pkg/core.py#helper")
    importers = {item["id"]: item["names"] for item in helper["imported_by"]}
    assert importers["file:pkg/app.py"] == ["helper"]
    assert importers["file:tests/test_core.py"] == ["helper"]


def test_a_files_details_have_a_nested_outline_and_metrics(graph):
    core = services.details(graph, "file:pkg/core.py")
    outline = {item["label"]: item for item in core["outline"]}
    assert [child["label"] for child in outline["Base"]["children"]] == ["run"]
    assert outline["helper"]["signature"].startswith("def helper(")
    assert core["metrics"]["fan_in"] >= 1 and core["metrics"]["loc"] > 0
    directory = services.details(graph, "dir:pkg")
    assert directory["metrics"] is None and directory["outline"] == []


def test_a_test_files_imports_are_listed(graph):
    # Its import edges are ``tests`` edges; they were missing from Imports.
    details = services.details(graph, "file:tests/test_core.py")
    assert [item["id"] for item in details["imports"]] == ["file:pkg/core.py"]


# -- connection details ---------------------------------------------------------------


def test_edge_details_between_files_list_names_calls_and_lines(graph):
    found = services.edge_details(graph, "file:pkg/app.py", "file:pkg/core.py")
    assert found["names"] == ["Base", "helper"]
    assert {"imports", "calls", "extends"} <= set(found["kinds"])
    pairs = {(p["source"]["id"], p["target"]["id"], p["kind"]) for p in found["pairs"]}
    assert ("sym:pkg/app.py#App", "sym:pkg/core.py#Base", "extends") in pairs
    assert (
        "sym:pkg/app.py#App.start",
        "sym:pkg/core.py#helper",
        "calls",
    ) in pairs
    lines = {(item["path"], item["line"]) for item in found["occurrences"]}
    assert ("pkg/app.py", 1) in lines


def test_edge_details_between_folders_and_areas_list_file_pairs(graph):
    folders = services.edge_details(graph, "dir:tests", "dir:pkg")
    assert {"source": "tests/test_core.py", "target": "pkg/core.py"} in [
        {"source": pair["source"], "target": pair["target"]}
        for pair in folders["files"]
    ]
    # Two groups joined by one import: this workspace always has the link.
    pairs = [(a, b) for a in "xyz" for b in "xyz" if a < b]
    two = _areas_graph(
        [*(f"web/{n}.py" for n in "xyz"), *(f"db/{n}.py" for n in "xyz")],
        [
            *((f"web/{a}.py", f"web/{b}.py") for a, b in pairs),
            *((f"db/{a}.py", f"db/{b}.py") for a, b in pairs),
            ("web/x.py", "db/x.py"),
        ],
    )
    areas = services.view(two, level="clusters")
    assert len(areas["nodes"]) == 2
    [link] = areas["edges"]
    found = services.edge_details(two, link["source"], link["target"])
    assert [(pair["source"], pair["target"]) for pair in found["files"]] == [
        ("web/x.py", "db/x.py")
    ]
    with pytest.raises(KeyError):
        services.edge_details(graph, "file:nope.py", "file:pkg/core.py")


# -- the folders view ------------------------------------------------------------------


def test_folders_view_shows_top_level_folders_and_their_dependencies(graph):
    root = services.view(graph, level="folders")
    ids = {node["id"] for node in root["nodes"]}
    assert {"dir:pkg", "dir:tests", "dir:web"} <= ids
    assert root["level"] == "folders"
    edges = {(edge["source"], edge["target"]) for edge in root["edges"]}
    assert ("dir:tests", "dir:pkg") in edges
    pkg = next(node for node in root["nodes"] if node["id"] == "dir:pkg")
    assert pkg["size"] >= 4 and pkg["kind"] == "directory"

    opened = services.view(graph, level="folders", focus="dir:pkg")
    inside = {node["id"]: node for node in opened["nodes"]}
    assert "file:pkg/app.py" in inside and not inside["file:pkg/app.py"]["context"]
    # A folder elsewhere that the opened one connects to is shown as context.
    assert inside["dir:tests"]["context"] is True

    hidden = services.view(graph, level="folders", hide=["tests"])
    assert "dir:tests" not in {node["id"] for node in hidden["nodes"]}

    # Each folder has a colour of its own; context folders stay neutral.
    colours = [
        node["community"] for node in root["nodes"] if node["kind"] == "directory"
    ]
    assert len(set(colours)) == len(colours) and None not in colours
    assert inside["dir:tests"]["community"] is None


# -- impact, hotspots, repo map --------------------------------------------------------


def test_impact_of_several_files_lists_dependents_not_the_files(graph):
    found = services.impact_of_files(graph, ["pkg/core.py", "missing.py"])
    assert found["changed"] == ["pkg/core.py"]
    assert "pkg/app.py" in found["files"]
    assert "pkg/core.py" not in found["files"]
    assert "tests/test_core.py" in found["tests"]
    assert services.impact_of_files(graph, ["missing.py"])["count"] == 0


def test_hotspots_rank_files_by_churn_and_size(tmp_path: Path):
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    root = _write(
        tmp_path / "ws",
        {"busy.py": "def a():\n    pass\n", "quiet.py": "def b():\n    pass\n"},
    )

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "Test")
    git("config", "commit.gpgsign", "false")
    git("add", ".")
    git("commit", "-q", "-m", "one")
    for number in range(3):
        (root / "busy.py").write_text(
            f"def a():\n    return {number}\n", encoding="utf-8"
        )
        git("commit", "-q", "-am", f"change {number}")
    index = WorkspaceIndex(root, tmp_path / "data")
    index.build()
    found = services.hotspots(index.snapshot())
    assert found[0]["path"] == "busy.py" and found[0]["churn"] == 4
    assert services.insights(index.snapshot())["hotspots"] == found


def test_hotspots_are_empty_without_git(graph):
    assert services.hotspots(graph) == []


def test_the_repo_map_lists_connected_files_within_its_budget(graph):
    text = services.repo_map(graph)
    assert text.startswith("Repository map")
    assert "pkg/core.py" in text and "def helper(" in text
    assert "tests/test_core.py" not in text
    small = services.repo_map(graph, budget=300)
    assert len(small) <= 300 and small.count("\n") >= 1
    assert services.repo_map(nx.DiGraph()) == ""


# -- source lines ----------------------------------------------------------------------


def test_source_lines_are_read_inside_the_workspace_only(tmp_path: Path):
    root = _write(tmp_path / "ws", {"a.py": "first\n  second  \n"})
    outside = _write(tmp_path / "outside", {"secret.py": "token\n"})
    directory_link(outside, root / "link")
    found = read_lines(
        root,
        [
            ("a.py", 2),
            ("a.py", 9),
            ("link/secret.py", 1),
            ("../outside/secret.py", 1),
            ("missing.py", 1),
        ],
    )
    assert found == {("a.py", 2): "second"}


# -- project configuration -------------------------------------------------------------


def test_jsonc_comments_and_trailing_commas_are_accepted():
    text = '{\n // a "comment"\n "a": "http://x", /* block */ "b": [1, 2,],\n}'
    assert json.loads(strip_jsonc(text)) == {
        "a": "http://x",
        "b": [1, 2],
    }


def test_paths_prefer_the_longest_pattern_and_stay_in_the_workspace(tmp_path: Path):
    root = _write(
        tmp_path / "ws",
        {
            "tsconfig.json": (
                '{"compilerOptions": {"baseUrl": "src", "paths": {'
                '"@/*": ["*"], "@/ui/*": ["components/ui/*"], "evil/*": ["../../*"]'
                "}}}"
            ),
        },
    )
    config = ProjectConfig.load(root, [root / "tsconfig.json"])
    assert config.ts_candidates("src/a.ts", "@/ui/button")[0] == (
        "src/components/ui/button"
    )
    assert "src/lib/x" in config.ts_candidates("src/a.ts", "@/lib/x")
    assert config.ts_candidates("src/a.ts", "evil/x") == ["src/evil/x"]


def test_names_are_not_guessed_across_files_without_an_import(tmp_path: Path):
    index = _index(
        tmp_path,
        {
            "store.py": "class Store:\n    def save(self):\n        return 1\n",
            "helpers.py": "def tidy():\n    return 2\n",
            "app.py": (
                "def run(observer):\n    observer.save()\n    tidy()\n    set()\n"
            ),
            "web/theme.ts": "export function setTheme() {}\n",
            "web/view.ts": (
                "export function draw(setTheme: () => void) {\n  setTheme();\n}\n"
            ),
        },
    )
    graph = index.snapshot()
    calls = {(u, v) for u, v, d in graph.edges(data=True) if d.get("kind") == "calls"}
    assert ("sym:app.py#run", "sym:store.py#Store.save") not in calls
    assert ("sym:app.py#run", "sym:helpers.py#tidy") not in calls
    assert ("sym:web/view.ts#draw", "sym:web/theme.ts#setTheme") not in calls


def test_go_sees_its_package_and_c_its_declarations(tmp_path: Path):
    index = _index(
        tmp_path,
        {
            "pkg/a.go": "package pkg\n\nfunc Helper() {}\n",
            "pkg/b.go": "package pkg\n\nfunc Use() {\n  Helper()\n}\n",
            "other/c.go": "package other\n\nfunc Elsewhere() {}\n",
            "other/d.go": "package other\n\nfunc Try() {\n  Helper()\n}\n",
            "src/util.c": "int util(void) { return 1; }\n",
            "src/main.c": "int util(void);\nint main(void) { return util(); }\n",
            "tests/fake.c": "int only_in_tests(void) { return 0; }\n",
            "src/uses.c": "int f(void) { return only_in_tests(); }\n",
        },
    )
    graph = index.snapshot()
    assert graph.has_edge("sym:pkg/b.go#Use", "sym:pkg/a.go#Helper")
    # Another package needs an import to reach it.
    assert not graph.has_edge("sym:other/d.go#Try", "sym:pkg/a.go#Helper")
    assert graph.has_edge("sym:src/main.c#main", "sym:src/util.c#util")
    # Production code does not call into tests.
    assert not graph.has_edge("sym:src/uses.c#f", "sym:tests/fake.c#only_in_tests")
