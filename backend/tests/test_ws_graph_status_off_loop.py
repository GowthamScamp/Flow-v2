"""Opening a coding session must not parse the code graph on the event loop.

`GraphifyRuntime.status()` counts nodes and edges by parsing `graph.json`,
which it allows up to 50 MB. Every REST caller ran it in a worker thread; the
WebSocket session start called it directly, so the first coding session after a
graph build froze every other connection -- every live stream, every approval --
for as long as that parse took.
"""

from __future__ import annotations

import asyncio
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning)

from starlette.testclient import TestClient  # noqa: E402

from app.graph.runtime import GraphStatus  # noqa: E402
from tests.test_ws import _coding_session  # noqa: E402


class _RecordingRuntime:
    def __init__(self) -> None:
        self.called_on_loop: list[bool] = []

    def status(self, workspace):
        try:
            asyncio.get_running_loop()
            on_loop = True
        except RuntimeError:
            on_loop = False
        self.called_on_loop.append(on_loop)
        return GraphStatus(
            available=False, binary=None, enabled=False, built=False, building=False
        )


def test_coding_session_start_reads_graph_status_off_the_event_loop(
    tmp_path, monkeypatch
):
    import app.config as config_module
    from app import services, ws
    from app.main import app

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    services.reset_services()
    runtime = _RecordingRuntime()
    monkeypatch.setattr(ws, "get_graphify_runtime", lambda: runtime)
    try:
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        session_id = _coding_session(workspace)

        client = TestClient(app)
        url = f"/api/v2/ws?session_id={session_id}&workspace={workspace.as_posix()}"
        with client.websocket_connect(url) as socket:
            ready = socket.receive_json()
            assert ready["type"] == "ready", ready.get("payload")

        assert runtime.called_on_loop, "the session never asked for graph status"
        assert runtime.called_on_loop == [False] * len(runtime.called_on_loop)
    finally:
        services.reset_services()
