"""A scripted run through the real socket, for the event contract.

``ws.py`` builds many of its frames itself, so only a run through it says what they
look like. The model, the sandbox and Git are stand-ins; the connection, the storage
and the settings are the app's own. What differs from one run or computer to the next
(ids, times, paths, sizes, advice in words) is replaced, so the samples change only
when a frame changes its shape.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import re
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import config as config_module
from app import run_registry, services
from app import ws as ws_module
from app.agent.content import content_text
from app.agent.events import ChatMessage, ToolCall
from app.agent.loop import AgentLoop
from app.checkpoints import FileChange, TurnCheckpoints
from app.codegraph.runtime import CodeGraphRuntime
from app.llm.base import CompletionRequest, CompletionResult, StreamDone
from app.llm.ollama_client import OllamaClient
from app.main import app
from app.sandbox.base import ExecResult, OutputChunk, Sandbox
from app.settings import MemorySecretStore
from app.tools.base import ApprovalRequest, Tool, ToolContext, ToolResult
from app.tools.code.diff import content_hash
from app.tools.registry import ToolRegistry

WAIT_S = 20.0
Frame = dict[str, Any]


# ---- the stand-ins -----------------------------------------------------------


class _Change(Tool):
    """Writes a file the way the real tools do: asked about, kept, reported."""

    name = "change"
    description = "Change a file."
    parameters = {"type": "object", "properties": {}}  # noqa: RUF012

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        del args
        await ctx.approve(
            ApprovalRequest(
                kind="write_file",
                summary="Edit a.txt",
                detail="-one\n+two",
                proposed_content="two\n",
                original_content="one\n",
                tool_call_id=ctx.current_tool_call_id,
            )
        )
        assert ctx.before_change is not None and ctx.record_file_change is not None
        await ctx.before_change("a.txt")
        await ctx.record_file_change(
            {
                "path": "a.txt",
                "before_exists": True,
                "before_content": "one\n",
                "before_sha256": content_hash("one\n"),
                "after_sha256": content_hash("two\n"),
                "diff": "-one\n+two",
                "tool_call_id": ctx.current_tool_call_id,
            }
        )
        return ToolResult.success("Changed a.txt")


class _Expire(Tool):
    """Asks for an app, and nobody answers."""

    name = "expire"
    description = "Ask."
    parameters = {"type": "object", "properties": {}}  # noqa: RUF012

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        del args
        ctx.approval_timeout_seconds = 0.05
        await ctx.approve(
            ApprovalRequest(
                kind="computer",
                summary="Let Flow use Notepad",
                risk_tags=("type",),
                target_app="Notepad",
                source="computer",
                offers=("look_task", "act_task"),
            )
        )
        return ToolResult.failure("nobody answered")


class _Cite(Tool):
    name = "cite"
    description = "Cite."
    parameters = {"type": "object", "properties": {}}  # noqa: RUF012

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        del args
        assert ctx.cite_document is not None
        await ctx.cite_document("document-1", "Handbook")
        return ToolResult.success("Handbook: ask first")


class _Model(OllamaClient):
    """Calls the tool a prompt names; ``hold`` waits until it is let go."""

    def __init__(self) -> None:
        self.released = False

    async def aclose(self) -> None:
        return None

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamDone]:
        newest = request.messages[-1]
        said = content_text(newest.content)
        if newest.role == "user" and said in ("change", "expire", "cite"):
            call = ToolCall(id="call-1", name=said, arguments="{}")
            yield StreamDone(
                CompletionResult(
                    ChatMessage(role="assistant", content=None, tool_calls=[call]),
                    stop_reason="tool_calls",
                )
            )
            return
        if newest.role == "user" and said == "hold":
            while not self.released:  # noqa: ASYNC110
                await asyncio.sleep(0.01)
        yield StreamDone(
            CompletionResult(
                ChatMessage(role="assistant", content="Done."), stop_reason="end_turn"
            )
        )


class _Runtime:
    """Stands in for the process that keeps a local model loaded."""

    async def ensure_model(
        self, profile: object, *, reason: str, on_status: Any = None
    ) -> bool:
        del profile, reason
        if on_status is not None:
            await on_status("loading", "Loading the model")
            await on_status("ready", "The model is loaded")
        return True


class _Checks(Sandbox):
    """The project's checks fail once, then pass."""

    name = "local"

    def __init__(self) -> None:
        self._failed = False

    async def stream(
        self, command: str, *, timeout_s: int = 0, network: bool = False
    ) -> AsyncIterator[OutputChunk]:
        del command, timeout_s, network
        yield OutputChunk("stdout", "")

    async def run(
        self, command: str, *, timeout_s: int = 0, network: bool = False
    ) -> ExecResult:
        del command, timeout_s, network
        failing, self._failed = not self._failed, True
        return ExecResult(1 if failing else 0, "1 failed" if failing else "ok", "")


class _Snapshots(TurnCheckpoints):
    async def snapshot(self, workspace: str | Path, label: str) -> str:
        del workspace, label
        self.skipped_large = ["video.mp4"]
        return "c" * 40

    async def changes(
        self, workspace: str | Path, old: str, new: str
    ) -> list[FileChange]:
        del workspace, old, new
        return [FileChange("a.txt", 1, 1), FileChange("logo.png", None, None)]


# ---- the run -------------------------------------------------------------------


class _Window:
    def __init__(self, socket: Any, frames: list[Frame]) -> None:
        self._socket = socket
        self._frames = frames

    def send(self, **message: Any) -> None:
        self._socket.send_json(message)

    def next(self) -> Frame:
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        try:
            frame: Frame = pool.submit(self._socket.receive_json).result(WAIT_S)
        finally:
            pool.shutdown(wait=False)
        self._frames.append(frame)
        return frame

    def until(self, *kinds: str) -> Frame:
        while True:
            frame = self.next()
            asked = frame["type"] == "approval_required"
            if asked and not frame["payload"]["target_app"]:
                self.send(type="approval", id=frame["payload"]["id"], approved=True)
            if frame["type"] in kinds:
                return frame

    def ask(self, text: str) -> None:
        self.send(type="prompt", text=text)
        self.until("run_completed")


@contextmanager
def _client(root: Path, patch: pytest.MonkeyPatch, model: _Model) -> Iterator[Any]:
    data = root / "data"
    data.mkdir()
    patch.setattr(
        config_module,
        "config",
        config_module.config.model_copy(
            update={"data_dir": data, "manage_local_models": True}
        ),
    )
    patch.setattr(services, "build_secret_store", lambda: MemorySecretStore())
    patch.setenv("FLOW_AUTH_TOKEN", "contract-token")
    patch.setenv("FLOW_ENABLE_DEMOS", "1")
    services.reset_services()

    async def no_apps(*_args: object, **_kwargs: object) -> None:
        return None

    build = ws_module._build_for_mode

    def scripted(
        mode: str,
        workspace: str | None,
        approval: str,
        approve: Any,
        demo: bool = False,
        history: list[ChatMessage] | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> AgentLoop:
        if demo:
            return build(
                mode, workspace, approval, approve, demo, history, *args, **kwargs
            )
        tools = ToolRegistry(ToolContext(approve=approve))
        for tool in (_Change(), _Expire(), _Cite()):
            tools.register(tool)
        return AgentLoop(
            llm=model, tools=tools, system_prompt="You.", initial_history=history
        )

    patch.setattr(ws_module, "_work_apps", no_apps)
    patch.setattr(ws_module, "_build_for_mode", scripted)
    patch.setattr(ws_module, "build_provider_client", lambda *_a, **_k: model)
    patch.setattr(ws_module, "get_provider_runtime", _Runtime)
    # A task announces the documents it cites only where there is a library.
    patch.setattr(ws_module, "get_library_service", lambda _store: object())
    patch.setattr(ws_module, "active_sandbox_name", lambda: "local")
    patch.setattr(ws_module, "workspace_sandbox", lambda *_a: (_Checks(), "local"))
    patch.setattr(ws_module, "TurnCheckpoints", _Snapshots)
    patch.setattr(ws_module, "git_available", lambda: True)
    patch.setattr("app.main.get_provider_runtime", _Preload)
    headers = {"Authorization": "Bearer contract-token"}
    with TestClient(app, headers=headers) as client:
        yield client
    services.reset_services()


class _Preload:
    async def preload_selected(self) -> None:
        return None


def _set_up(client: TestClient, project: Path) -> None:
    def post(path: str, body: dict[str, Any]) -> None:
        made = client.post(path, json=body)
        assert made.status_code == 201, made.text

    post(
        "/api/v1/providers",
        {
            "id": "local",
            "name": "Ollama",
            "kind": "ollama",
            "model": "scripted",
            "capabilities": {"tool_calling": True},
        },
    )
    post(
        "/api/v1/workspaces",
        {
            "id": "project",
            "name": "Project",
            "path": str(project),
            "permission_mode": "supervised",
        },
    )
    settings = client.get("/api/v1/settings").json()
    settings.update(
        selected_provider_id="local",
        selected_workspace_id="project",
        onboarding_completed=True,
    )
    settings["chat"]["auto_titles"] = False
    settings["code_graph"]["enabled"] = False
    settings["local_models"]["prepare_conversations"] = False
    settings["permissions"]["verify_commands"] = {"project": ["run the checks"]}
    saved = client.put("/api/v1/settings", json=settings)
    assert saved.status_code == 200, saved.text


@contextmanager
def _window(client: TestClient, session_id: str, frames: list[Frame], query: str = ""):
    path = f"/api/v2/ws?session_id={session_id}{query}"
    with client.websocket_connect(path) as socket:
        window = _Window(socket, frames)
        assert window.next()["type"] == "ready"
        yield window


def _session(client: TestClient, mode: str) -> str:
    made = client.post("/api/v1/sessions", json={"mode": mode})
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


def record(root: Path, patch: pytest.MonkeyPatch) -> list[Frame]:
    """Every frame the window gets in one Code, one Work and one research task."""

    frames: list[Frame] = []
    model = _Model()
    project = root / "project"
    project.mkdir()
    with _client(root, patch, model) as client:
        _set_up(client, project)

        code = _session(client, "coding")
        with _window(client, code, frames) as window:
            window.send(type="nothing")
            window.until("error")
            window.send(type="prompt", text="  ")
            window.until("error")
            window.ask("change")
            window.ask("expire")
            window.send(type="compact")
            window.until("notification")
            window.send(
                type="rewind", seq=0, restore_code=False, restore_conversation=True
            )
            window.until("rewound")
            window.until("notification")

        work = _session(client, "chat")
        with _window(client, work, frames) as window:
            window.ask("cite")
            window.send(type="prompt", text="hold")
            window.until("model_status")
            window.until("run_state")
            run_registry.set_using_app("Notepad", work)
            window.until("using_app")
            run_registry.set_using_app(None)
            window.until("using_app")
            window.send(type="prompt", text="and in metric")
            window.until("steer_accepted")
            model.released = True
            window.until("run_completed")
            model.released = False
            window.send(type="prompt", text="hold")
            window.until("run_state")
            window.send(type="stop")
            window.until("run_completed")
        with _window(client, work, frames):
            pass

        research = _session(client, "research")
        with _window(client, research, frames, "&demo=1") as window:
            window.ask("Who painted the Mona Lisa?")
    return frames


async def record_code_graph(root: Path) -> list[Frame]:
    """The code graph's own events, which ``ws.py`` passes on as they are."""

    project = root / "graph"
    project.mkdir()
    source = project / "a.py"
    source.write_text("def first():\n    return 1\n", encoding="utf-8")
    runtime = CodeGraphRuntime(root / "graph-data", watch_enabled=lambda: False)
    events: list[dict[str, Any]] = []

    async def listen(event: dict[str, Any]) -> None:
        events.append(event)

    runtime.subscribe(project, listen)
    entry = await runtime.ensure(project)
    assert entry.build is not None
    await entry.build
    source.write_text("def second():\n    return 2\n", encoding="utf-8")
    await runtime.touch(project, [source])
    await asyncio.sleep(0)
    await runtime.shutdown()
    return [
        {
            "type": event["type"],
            "payload": {key: value for key, value in event.items() if key != "type"},
        }
        for event in events
        # What comes between depends on how fast this computer is.
        if event["type"] != "graph_progress" or event["phase"] == "ready"
    ]


# ---- the same samples from every run ---------------------------------------------

_ID = re.compile(r"\b[0-9a-f]{32}\b")
_SHA256 = re.compile(r"\b[0-9a-f]{64}\b")
#: Advice in words may be reworded without the event changing its shape.
_WORDS = {
    "message": "What happened.",
    "hint": "What to do.",
    "warning": "A warning.",
    # Text on its way comes in pieces cut by a timer: how long one is says nothing.
    "delta": "Text.",
}
_COUNTS = ("token", "calls", "duration", "elapsed", "_ms")
#: Fields whose few values each mean another event to the window.
_KINDS = frozenset({"state", "status", "level", "kind", "basis", "mode"})
_LONG_TEXT = 120


def steady(value: Any, root: Path, key: str = "") -> Any:
    """``value`` without what differs between two runs or two computers."""

    if isinstance(value, dict):
        if key == "snapshot":
            # A copy of the task's settings, which the window does not read.
            return {"mode": value["mode"]}
        if key == "adapters":
            return dict.fromkeys(value, "name")
        return {name: steady(item, root, str(name)) for name, item in value.items()}
    if isinstance(value, list):
        return [steady(item, root, key) for item in value]
    if isinstance(value, str):
        if key in _WORDS and value:
            return _WORDS[key]
        for path in (str(root), str(root.resolve())):
            # Windows compares folders in lower case, and so keeps some that way.
            value = value.replace(path, "/flow").replace(path.lower(), "/flow")
        value = value.replace("\\", "/") if value.startswith("/flow") else value
        if len(value) > _LONG_TEXT:
            return "Some long text."
        return _SHA256.sub("0" * 64, _ID.sub("id-1", value))
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, float):
        return 1_700_000_000.0 if value > 1_000_000_000 else 1.0
    if isinstance(value, int) and any(part in key for part in _COUNTS):
        return 1
    return value


def _shape(value: Any, key: str = "") -> Any:
    if isinstance(value, dict):
        return {name: _shape(item, str(name)) for name, item in value.items()}
    if isinstance(value, list):
        return sorted({json.dumps(_shape(item, key), sort_keys=True) for item in value})
    return value if key in _KINDS else type(value).__name__


def samples(frames: list[Frame], names: set[str], root: Path) -> list[Frame]:
    """One of each shape, and in an order, that no timing can change."""

    kept: dict[str, tuple[str, Frame]] = {}
    for frame in frames:
        if frame["type"] not in names:
            continue
        sample = {"type": frame["type"], "payload": steady(frame["payload"], root)}
        shape = json.dumps([frame["type"], _shape(sample["payload"])], sort_keys=True)
        text = json.dumps(sample, sort_keys=True)
        if shape not in kept or text < kept[shape][0]:
            kept[shape] = (text, sample)
    return [sample for _text, sample in sorted(kept.values(), key=lambda item: item[0])]
