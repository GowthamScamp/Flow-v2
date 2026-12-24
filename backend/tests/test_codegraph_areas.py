"""Areas that describe the code: named for it, few enough to read, and filterable.

On a real repository of 660 files the map's top level was 103 dots, 96 of them
sharing a colour, with application code labelled as tests and two areas both
called "backend/tests (base)". The Tests filter did nothing at that level.
"""

from __future__ import annotations

import random
from pathlib import Path, PurePosixPath
from typing import Any

import networkx as nx
import pytest

from app.codegraph import services
from app.codegraph.index import CodeGraph, WorkspaceIndex, is_test_path


def _graph(paths: list[str], links: list[tuple[str, str]]) -> CodeGraph:
    graph: CodeGraph = nx.DiGraph()
    for path in paths:
        directory = str(PurePosixPath(path).parent)
        graph.add_node(
            f"file:{path}",
            kind="file",
            path=path,
            label=PurePosixPath(path).name,
            directory="" if directory == "." else directory,
            test=is_test_path(path),
            loc=10,
        )
    for source, target in links:
        graph.add_edge(f"file:{source}", f"file:{target}", kind="imports", weight=1)
    return graph


def _area_of(areas: list[dict[str, Any]], path: str) -> dict[str, Any]:
    return next(area for area in areas if path in area["files"])


def test_an_area_is_named_for_its_code_however_many_tests_it_has() -> None:
    code = ["app/a.py", "app/b.py"]
    tests = [f"tests/test_{index}.py" for index in range(5)]
    graph = _graph(
        [*code, *tests],
        [("app/a.py", "app/b.py"), *((test, "app/a.py") for test in tests)],
    )

    areas = services.communities(graph)

    assert [area["name"] for area in areas] == ["app"]
    assert areas[0]["size"] == 7


def test_a_test_joins_the_area_it_uses_most_and_does_not_merge_them() -> None:
    graph = _graph(
        [
            "web/a.py",
            "web/b.py",
            "db/c.py",
            "db/d.py",
            "tests/test_all.py",
        ],
        [
            ("web/a.py", "web/b.py"),
            ("db/c.py", "db/d.py"),
            ("tests/test_all.py", "web/a.py"),
            ("tests/test_all.py", "web/b.py"),
            ("tests/test_all.py", "db/c.py"),
        ],
    )

    areas = services.communities(graph)

    assert {area["name"] for area in areas} == {"web", "db"}
    assert "tests/test_all.py" in _area_of(areas, "web/a.py")["files"]
    assert "tests/test_all.py" not in _area_of(areas, "db/c.py")["files"]


def test_tests_that_use_no_code_stay_together_by_folder() -> None:
    graph = _graph(
        ["app/a.py", "app/b.py", "e2e/specs/one.ts", "e2e/specs/two.ts"],
        [("app/a.py", "app/b.py")],
    )

    areas = services.communities(graph)

    assert sorted(_area_of(areas, "e2e/specs/one.ts")["files"]) == [
        "e2e/specs/one.ts",
        "e2e/specs/two.ts",
    ]


def test_a_repository_of_nothing_but_tests_still_has_areas() -> None:
    graph = _graph(["tests/test_a.py", "tests/test_b.py"], [])
    assert sum(area["size"] for area in services.communities(graph)) == 2


def test_the_tests_filter_works_at_the_areas_level() -> None:
    graph = _graph(
        [
            "app/a.py",
            "app/b.py",
            "lib/c.py",
            "tests/test_a.py",
            "e2e/one.ts",
        ],
        [
            ("app/a.py", "app/b.py"),
            ("tests/test_a.py", "app/a.py"),
            ("tests/test_a.py", "lib/c.py"),
        ],
    )

    everything = services.view(graph, level="clusters")
    shown = services.view(graph, level="clusters", hide=["tests"])

    assert sum(node["size"] for node in everything["nodes"]) == 5
    assert sum(node["size"] for node in shown["nodes"]) == 3
    # An area holding only tests goes with them.
    assert not any(node["label"] == "e2e" for node in shown["nodes"])
    # A link that only existed through a test goes too.
    assert shown["edges"] == []


def test_small_groups_fold_into_one_area_on_a_large_repository() -> None:
    big = [f"core/m{index}.py" for index in range(4)]
    lone = [f"misc{index}/only.py" for index in range(30)]
    every_pair = [(a, b) for a in big for b in big if a < b]
    graph = _graph([*big, *lone], every_pair)

    areas = services.communities(graph)

    assert [area["name"] for area in areas] == ["core", services.FOLDED_AREA_NAME]
    assert areas[-1]["size"] == 30
    # Every file still belongs to exactly one area, so opening one finds it.
    assert sum(area["size"] for area in areas) == 34
    assert areas[-1]["id"] == "community:1"


def test_a_repository_of_only_tiny_groups_is_not_one_big_fold() -> None:
    graph = _graph([f"misc{index}/only.py" for index in range(40)], [])

    areas = services.communities(graph)

    assert len(areas) == services._MAX_AREAS + 1
    assert areas[-1]["name"] == services.FOLDED_AREA_NAME


def test_a_small_repository_keeps_every_group() -> None:
    graph = _graph([f"misc{index}/only.py" for index in range(5)], [])

    areas = services.communities(graph)

    assert len(areas) == 5
    assert services.FOLDED_AREA_NAME not in {area["name"] for area in areas}


def _tangled(seed: int) -> tuple[list[str], list[tuple[str, str]]]:
    """Files whose areas are a close call, as in a real repository."""
    pick = random.Random(seed)
    paths = [f"p{part}/m{index}.py" for part in range(8) for index in range(6)]
    links = [(pick.choice(paths), pick.choice(paths)) for _ in range(110)]
    return paths, sorted({(a, b) for a, b in links if a != b})


def test_areas_do_not_depend_on_the_order_files_were_read() -> None:
    for seed in range(5):
        paths, links = _tangled(seed)
        expected = services.communities(_graph(paths, links))
        random.Random(seed).shuffle(paths)
        random.Random(seed).shuffle(links)
        assert services.communities(_graph(paths, links)) == expected


def test_an_area_stays_the_same_when_a_file_is_saved(tmp_path: Path) -> None:
    """An open area is known by its number: a save must not hand it to another."""
    paths, links = _tangled(1)
    for path in paths:
        imported = [target for source, target in links if source == path]
        lines = [
            f"import {target[:-3].replace('/', '.')} as m{index}"
            for index, target in enumerate(imported)
        ]
        (tmp_path / path).parent.mkdir(exist_ok=True)
        (tmp_path / path).write_text("\n".join([*lines, "X = 1", ""]), "utf-8")
    index = WorkspaceIndex(tmp_path, tmp_path.parent / f"{tmp_path.name}-index")
    index.build()
    before = services.communities(index.snapshot())
    assert len(before) > 3

    for name in ("p7/m3.py", "p0/m0.py", "p4/m5.py"):
        saved = tmp_path / name
        saved.write_text(saved.read_text("utf-8") + "# saved\n", "utf-8")
        assert index.update_files([saved])
        assert services.communities(index.snapshot()) == before


def test_no_two_areas_share_a_name() -> None:
    # Three groups in one folder whose central files are all called base.py:
    # this was two areas both called "backend/tests (base)".
    paths: list[str] = []
    links: list[tuple[str, str]] = []
    for part in ("llm", "tools", "search"):
        members = [f"src/{part}_{index}.py" for index in range(3)]
        centre = f"src/{part}/base.py"
        paths += [*members, centre]
        links += [(member, centre) for member in members]
    graph = _graph(paths, links)

    names = [area["name"] for area in services.communities(graph)]

    assert len(names) == len(set(names))
    assert len(names) == 3


def test_the_most_used_files_are_not_tests() -> None:
    graph = _graph(
        ["app/a.py", "app/b.py", "tests/conftest.py", "tests/test_a.py"],
        [
            ("app/a.py", "tests/conftest.py"),
            ("app/b.py", "tests/conftest.py"),
            ("tests/test_a.py", "tests/conftest.py"),
            ("tests/test_a.py", "app/a.py"),
        ],
    )

    hubs = [hub["path"] for hub in services.insights(graph)["hubs"]]

    assert hubs
    assert not [path for path in hubs if is_test_path(path)]


@pytest.mark.parametrize(
    "path",
    [
        "tests/test_a.py",
        "backend/live_tests/run.py",
        "integration-tests/a.py",
        "e2e/specs/smoke.spec.ts",
        "e2e/support/app.ts",
        "desktop/scripts/dev.test.mjs",
        "src/thing.spec.tsx",
        "backend/evals/coding/run.py",
        "src/__fixtures__/data.ts",
        "pkg/testdata/a.go",
    ],
)
def test_what_counts_as_a_test(path: str) -> None:
    assert is_test_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "src/contest.py",
        "src/latest/a.py",
        "src/fixture_loader.py",
        "backend/app/evaluate.py",
        "src/eval/parser.py",
        "attests/a.py",
    ],
)
def test_what_does_not(path: str) -> None:
    assert not is_test_path(path)
