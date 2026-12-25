"""Parity of the mode factories (Flow 3.0, Phase 2, step P2.0).

Before the factories move onto agent profiles (a Code and a Work profile built
from tool groups), these record what each factory builds today, for a matrix
of its arguments: the system prompt, the tool schemas exactly as a request
sends them, the tool names and classes in order, and what the tools' context
and the loop were given. The move must leave every record identical; a record
changes only by a decision recorded in the plan, and is then rewritten on
purpose:

    FLOW_UPDATE_GOLDEN=1 python -m pytest tests/test_profiles_parity.py

The fixtures hold each distinct prompt and schema once, keyed by a short
hash, so the files stay small; a case names the ones it uses. Nothing here
runs a model or a command: the sandbox is a fixed stand-in, so the prompt's
environment line is the same on every machine.
"""

from __future__ import annotations

import dataclasses
import hashlib
import itertools
import json
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

import pytest

from app.agent.budget import Budget
from app.agent.events import ChatMessage
from app.agent.factory import apply_reading_mode, build_coding_loop, build_general_loop
from app.agent.flags import BARE_LOOP, HarnessFlags
from app.agent.loop import AgentLoop
from app.llm.mock_client import MockLLMClient
from app.sandbox.base import ExecResult, OutputChunk, Sandbox
from app.tools.base import ApprovalDecision, ApprovalMode, ApprovalRequest, _deny_all

GOLDEN = Path(__file__).parent / "golden" / "profiles"
UPDATE = os.environ.get("FLOW_UPDATE_GOLDEN") == "1"

#: The context fields the factories (and AgentLoop) set. A fixed list rather
#: than every field, so a new ToolContext field elsewhere does not break parity.
_CONTEXT_FIELDS = (
    "workspace_dir",
    "sandbox",
    "approval_mode",
    "approve",
    "confirm_writes",
    "permission_policy",
    "tool_permissions",
    "search_provider",
    "notes",
    "page_fetcher",
    "plan",
    "persist_source",
    "persist_note",
    "exact_edits_only",
    "observation_chars",
    "max_sources",
    "fetch_timeout_seconds",
    "search_hints",
    "web_budget",
    "web_search",
    "library",
    "recall_memory",
    "session_id",
)


# ---- stand-ins -----------------------------------------------------------------


class _FixedSandbox(Sandbox):
    """A sandbox that states a fixed shell and platform and never runs anything."""

    name = "fixed"

    def __init__(
        self,
        workspace: Path,
        *,
        shell: str = "bash",
        platform: str = "Linux",
        can_execute: bool = True,
    ) -> None:
        self._workspace = workspace
        self.shell = shell
        self.platform = platform
        self._can_execute = can_execute

    @property
    def can_execute(self) -> bool:
        return self._can_execute

    def stream(
        self, command: str, *, timeout_s: int = 60, network: bool = False
    ) -> AsyncIterator[OutputChunk]:
        raise AssertionError("a parity case never runs a command")

    async def run(
        self, command: str, *, timeout_s: int = 60, network: bool = False
    ) -> ExecResult:
        raise AssertionError("a parity case never runs a command")


class _StubLibrary:
    async def search(self, query: str, *, limit: int = 5) -> list[object]:
        return []


class _StubMemory:
    async def recall(
        self,
        query: str,
        limit: int = 3,
        *,
        session_id: str | None = None,
        source_type: str | None = None,
    ) -> list[object]:
        return []


class _StubSearch:
    name = "stub"


async def _approve(request: ApprovalRequest) -> ApprovalDecision:
    return ApprovalDecision.approve()


_SANDBOXES: dict[str, dict[str, Any]] = {
    "bash": {},
    "powershell": {"shell": "powershell", "platform": "Windows"},
    "git_bash": {"shell": "bash", "platform": "Windows"},
    "no_exec": {"can_execute": False},
}
_FLAGS: dict[str, HarnessFlags | None] = {
    # What was the default when the fixtures were recorded.
    "default": HarnessFlags(multi_edit=False),
    # The app's way of asking for what ships: no flags at all.
    "multi_edit": None,
    "bare": BARE_LOOP,
}
#: Every reading mode apply_reading_mode acts on, and one it leaves alone.
_READING_MODES = (None, "ask_only", "strict", "auto_edit")


@dataclass
class World:
    """The objects a case hands its factory, so the record can name them."""

    tmp: Path
    plain: Path
    repo: Path
    llm: MockLLMClient
    library: _StubLibrary
    memory: _StubMemory
    search: _StubSearch
    budget: Budget

    def labels(self) -> dict[int, str]:
        return {
            id(self.llm): "llm",
            id(self.library): "library",
            id(self.memory): "memory",
            id(self.search): "search_provider",
            id(self.budget): "budget",
            id(_approve): "approve",
            id(_deny_all): "deny_all",
        }


@pytest.fixture
def world(tmp_path: Path) -> World:
    plain = tmp_path / "plain"
    plain.mkdir()
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "AGENTS.md").write_text(
        "Run the tests with make check.\n", encoding="utf-8", newline="\n"
    )
    return World(
        tmp=tmp_path,
        plain=plain,
        repo=repo,
        llm=MockLLMClient(),
        library=_StubLibrary(),
        memory=_StubMemory(),
        search=_StubSearch(),
        budget=Budget(max_turns=7, max_tokens=24_000),
    )


# ---- the matrix ----------------------------------------------------------------


@dataclass(frozen=True)
class CodeCase:
    workspace: str = "given"  # or "from_sandbox": the sandbox's own folder
    graph: bool = False
    search: bool = False
    flags: str = "default"
    reading: str | None = None
    sandbox: str = "bash"
    repo: bool = False
    extras: bool = False

    @property
    def name(self) -> str:
        parts = [
            f"workspace={self.workspace}",
            f"graph={'on' if self.graph else 'off'}",
            f"search={'on' if self.search else 'off'}",
            f"flags={self.flags}",
            f"reading={self.reading or 'none'}",
            f"sandbox={self.sandbox}",
        ]
        if self.repo:
            parts.append("repo=git+guidance")
        if self.extras:
            parts.append("extras=on")
        return " ".join(parts)


@dataclass(frozen=True)
class WorkCase:
    library: bool = False
    memory: bool = False
    search: bool = False
    extras: bool = False

    @property
    def name(self) -> str:
        parts = [
            f"library={'on' if self.library else 'off'}",
            f"memory={'on' if self.memory else 'off'}",
            f"search={'on' if self.search else 'off'}",
        ]
        if self.extras:
            parts.append("extras=on")
        return " ".join(parts)


CODE_CASES: list[CodeCase] = [
    CodeCase(workspace=w, graph=g, search=s, flags=f, reading=r)
    for w, g, s, f, r in itertools.product(
        ("given", "from_sandbox"),
        (False, True),
        (False, True),
        ("default", "multi_edit"),
        _READING_MODES,
    )
] + [
    CodeCase(sandbox="powershell"),
    CodeCase(sandbox="git_bash", graph=True),
    CodeCase(sandbox="no_exec", reading="ask_only"),
    CodeCase(repo=True, graph=True, search=True),
    CodeCase(repo=True, workspace="from_sandbox", reading="strict"),
    CodeCase(flags="bare", search=True),
    CodeCase(extras=True, graph=True, search=True),
]

WORK_CASES: list[WorkCase] = [
    WorkCase(library=lib, memory=mem, search=web)
    for lib, mem, web in itertools.product((False, True), repeat=3)
] + [
    WorkCase(extras=True),
    WorkCase(library=True, memory=True, search=True, extras=True),
]

_EXTRA_HISTORY = [
    ChatMessage(role="system", content="an old system prompt, dropped"),
    ChatMessage(role="user", content="earlier question"),
    ChatMessage(role="assistant", content="earlier answer"),
]


# ---- building ------------------------------------------------------------------


def _build_code(case: CodeCase, world: World) -> tuple[AgentLoop, dict[int, str]]:
    folder = world.repo if case.repo else world.plain
    box = _FixedSandbox(folder, **_SANDBOXES[case.sandbox])
    kwargs: dict[str, Any] = {
        "llm": world.llm,
        "sandbox": box,
        "graph_available": case.graph,
        "flags": _FLAGS[case.flags],
        "search_provider": world.search if case.search else None,
    }
    if case.workspace == "given":
        kwargs["workspace_dir"] = folder
    if case.extras:
        kwargs.update(
            approval_mode=ApprovalMode.FULL,
            approve=_approve,
            confirm_writes=True,
            permission_policy={"filesystem_write": "ask", "shell_commands": "deny"},
            budget=world.budget,
            temperature=0.25,
            max_tokens=777,
            initial_history=list(_EXTRA_HISTORY),
        )
    loop = build_coding_loop(**kwargs)
    if case.reading is not None:
        apply_reading_mode(loop, case.reading)
    return loop, {**world.labels(), id(box): "sandbox"}


def _build_work(case: WorkCase, world: World) -> tuple[AgentLoop, dict[int, str]]:
    kwargs: dict[str, Any] = {
        "llm": world.llm,
        "library": world.library if case.library else None,
        "memory": world.memory if case.memory else None,
        "search_provider": world.search if case.search else None,
    }
    if case.extras:
        kwargs.update(
            session_id="s1",
            permission_policy={"external_apis": "ask"},
            approve=_approve,
            budget=world.budget,
            temperature=0.5,
            max_tokens=333,
            initial_history=list(_EXTRA_HISTORY),
        )
    return build_general_loop(**kwargs), world.labels()


# ---- recording -----------------------------------------------------------------


def _fact(value: Any, labels: dict[int, str], tmp: str) -> Any:
    """``value`` as JSON the fixtures can hold, with known objects named."""

    if id(value) in labels:
        return labels[id(value)]
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, Enum):
        return f"{type(value).__name__}.{value.name}"
    if isinstance(value, str):
        return value.replace(tmp, "<tmp>").replace("\\", "/")
    if isinstance(value, dict):
        return {str(k): _fact(v, labels, tmp) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_fact(v, labels, tmp) for v in value]
    if isinstance(value, set | frozenset):
        return sorted(str(_fact(v, labels, tmp)) for v in value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            "type": type(value).__name__,
            **{
                f.name: _fact(getattr(value, f.name), labels, tmp)
                for f in dataclasses.fields(value)
            },
        }
    if callable(value):
        return f"callable:{getattr(value, '__qualname__', type(value).__name__)}"
    facts: dict[str, Any] = {"type": type(value).__qualname__}
    if hasattr(value, "__len__"):
        facts["len"] = len(value)
    return facts


def _record(loop: AgentLoop, labels: dict[int, str], tmp: Path) -> dict[str, Any]:
    """What the loop was built with, as the fixtures keep it."""

    plan = loop._plan
    names = {**labels, **({id(plan): "plan"} if plan is not None else {})}
    root = str(tmp)
    registry = loop._tools
    ctx = registry.context
    system = loop.history[0]
    return {
        "prompt": system.content,
        "tools": [schema["name"] for schema in registry.schemas()],
        "classes": [type(tool).__qualname__ for tool in registry._tools.values()],
        "schemas": registry.schemas(),
        "aliases": dict(registry._aliases),
        "context": {
            field: _fact(getattr(ctx, field), names, root) for field in _CONTEXT_FIELDS
        },
        "loop": {
            "llm": _fact(loop._llm, names, root),
            "temperature": loop._temperature,
            "max_tokens": loop._max_tokens,
            "budget": {
                "max_turns": loop._budget.max_turns,
                "max_tokens": loop._budget.max_tokens,
                "given": loop._budget is labels_object(labels, "budget", loop._budget),
            },
            "flags": dataclasses.asdict(loop._flags),
            "plan": _fact(plan, names, root),
            "call_purpose": loop._call_purpose,
            "max_consecutive_tool_errors": loop._max_consecutive_tool_errors,
            "history": [
                {"role": message.role, "content": _fact(message.content, names, root)}
                for message in loop.history[1:]
            ],
            "system_messages": sum(m.role == "system" for m in loop.history),
        },
    }


def labels_object(labels: dict[int, str], label: str, candidate: object) -> object:
    """``candidate`` when it is the object labelled ``label``, else a sentinel."""

    return candidate if labels.get(id(candidate)) == label else object()


def _short(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _schema_json(schema: dict[str, Any]) -> str:
    # Key order kept: the request sends the schema in this order.
    return json.dumps(schema, ensure_ascii=False)


def _document(records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The fixture: each distinct prompt and schema once, and the cases."""

    prompts: dict[str, str] = {}
    schemas: dict[str, Any] = {}
    cases: dict[str, Any] = {}
    for name, record in records.items():
        prompt_key = _short(record["prompt"])
        prompts.setdefault(prompt_key, record["prompt"])
        schema_keys = []
        for schema in record["schemas"]:
            key = _short(_schema_json(schema))
            schemas.setdefault(key, schema)
            schema_keys.append(key)
        cases[name] = {**record, "prompt": prompt_key, "schemas": schema_keys}
    return {"prompts": prompts, "schemas": schemas, "cases": cases}


def _expected(document: dict[str, Any], name: str) -> dict[str, Any]:
    """One case of a fixture with its prompt and schemas written out again."""

    case = document["cases"][name]
    return {
        **case,
        "prompt": document["prompts"][case["prompt"]],
        "schemas": [document["schemas"][key] for key in case["schemas"]],
    }


def _write(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, indent=1, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def _load(path: Path) -> dict[str, Any]:
    if not path.exists():
        pytest.fail(f"no fixture {path.name}; record it with FLOW_UPDATE_GOLDEN=1")
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def _assert_same(record: dict[str, Any], expected: dict[str, Any]) -> None:
    assert record == expected
    # Equal dicts can still differ in key order, which the request would send.
    assert json.dumps(record, ensure_ascii=False) == json.dumps(
        expected, ensure_ascii=False
    )


# ---- the tests -----------------------------------------------------------------


def _code_records(world: World) -> dict[str, dict[str, Any]]:
    return {
        case.name: _record(*_build_code(case, world), world.tmp) for case in CODE_CASES
    }


def _work_records(world: World) -> dict[str, dict[str, Any]]:
    return {
        case.name: _record(*_build_work(case, world), world.tmp) for case in WORK_CASES
    }


@pytest.mark.skipif(not UPDATE, reason="records the fixtures with FLOW_UPDATE_GOLDEN=1")
def test_record_the_fixtures(world: World) -> None:
    _write(GOLDEN / "code.json", _document(_code_records(world)))
    _write(GOLDEN / "work.json", _document(_work_records(world)))


def test_the_fixtures_cover_exactly_the_matrix() -> None:
    assert list(_load(GOLDEN / "code.json")["cases"]) == [c.name for c in CODE_CASES]
    assert list(_load(GOLDEN / "work.json")["cases"]) == [c.name for c in WORK_CASES]


@pytest.mark.parametrize("case", CODE_CASES, ids=lambda case: case.name)
def test_the_coding_factory_builds_what_it_did(case: CodeCase, world: World) -> None:
    document = _load(GOLDEN / "code.json")
    record = _record(*_build_code(case, world), world.tmp)
    _assert_same(record, _expected(document, case.name))


@pytest.mark.parametrize("case", WORK_CASES, ids=lambda case: case.name)
def test_the_general_factory_builds_what_it_did(case: WorkCase, world: World) -> None:
    document = _load(GOLDEN / "work.json")
    record = _record(*_build_work(case, world), world.tmp)
    _assert_same(record, _expected(document, case.name))
