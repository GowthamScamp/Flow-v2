"""Opening a coding session must not build the code graph on the event loop.

The first index of a large repository parses every file. The session start
only asks the runtime to *ensure* a build; the build itself runs on a worker
thread, so the ``ready`` frame arrives at once and other connections stay live.
Graph events are forwarded only after ``ready``: the client treats the first
frame as the handshake.
"""

from __future__ import annotations

import asyncio
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning)

from starlette.testclient import TestClient  # noqa: E402

import app.codegraph.index as index_module  # noqa: E402
from tests.test_ws import _coding_session  # noqa: E402


def test_coding_session_start_builds_the_graph_off_the_event_loop(
    tmp_path, monkeypatch
):
    import app.codegraph.runtime as runtime_module
    import app.config as config_module
    from app import services
    from app.main import app

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    monkeypatch.setattr(runtime_module, "_runtime", None)
    services.reset_services()

    built_on_loop: list[bool] = []
    original = index_module.WorkspaceIndex.build

    def recording_build(self, progress=None):
        try:
            asyncio.get_running_loop()
            built_on_loop.append(True)
        except RuntimeError:
            built_on_loop.append(False)
        return original(self, progress)

    monkeypatch.setattr(index_module.WorkspaceIndex, "build", recording_build)
    try:
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        (workspace / "main.py").write_text("def main():\n    pass\n", "utf-8")
        session_id = _coding_session(workspace)

        client = TestClient(app)
        url = f"/api/v2/ws?session_id={session_id}&workspace={workspace.as_posix()}"
        with client.websocket_connect(url) as socket:
            ready = socket.receive_json()
            assert ready["type"] == "ready", ready.get("payload")
            capabilities = socket.receive_json()
            assert capabilities["type"] == "capabilities_updated"
            assert capabilities["payload"]["code_graph"] in {"building", "ready"}

        assert built_on_loop, "the session never asked for a graph"
        assert built_on_loop == [False] * len(built_on_loop)
        assert not (workspace / "graphify-out").exists()
    finally:
        services.reset_services()
