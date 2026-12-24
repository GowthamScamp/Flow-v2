"""The stop key: one press stops every run, every driver, and the indicator.

Plan Phase 3 (E). The desktop shell watches the activity stream to hold the
key only while something runs, and calls /runtime/stop-all when it is pressed.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import run_registry
from app.desktop_control import activity_events, router
from app.run_registry import (
    ActivitySnapshot,
    activity_snapshot,
    cancel_all_session_runs,
    close_activity_subscriptions,
    register_session_run,
    set_using_app,
    subscribe_activity,
    unsubscribe_activity,
)
from app.stop_all import (
    indicator_visible,
    register_stop_hook,
    set_indicator_visible,
    stop_all,
)

HEADERS = {"Authorization": "Bearer launch-token"}


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    yield
    set_using_app(None)
    set_indicator_visible(False)
    run_registry._SESSION_RUNS.clear()


async def _parked() -> None:
    await asyncio.Event().wait()


# ---- cancelling every run ------------------------------------------------------


@pytest.mark.asyncio
async def test_every_active_run_is_asked_to_stop() -> None:
    stopped: list[str] = []
    cooperative = asyncio.create_task(_parked())
    plain = asyncio.create_task(_parked())
    register_session_run(
        "s1", cooperative, cancel=lambda: stopped.append("s1"), run_id="r1"
    )
    register_session_run("s2", plain, run_id="r2")

    assert activity_snapshot().runs == 2
    assert cancel_all_session_runs() == 2
    await asyncio.sleep(0)

    assert stopped == ["s1"]
    assert plain.cancelled()
    cooperative.cancel()
    await asyncio.gather(cooperative, plain, return_exceptions=True)


@pytest.mark.asyncio
async def test_a_broken_cooperative_stop_is_cancelled_outright() -> None:
    def broken() -> None:
        raise RuntimeError("no")

    task = asyncio.create_task(_parked())
    register_session_run("s1", task, cancel=broken, run_id="r1")

    assert cancel_all_session_runs() == 1
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()


# ---- stop_all -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_stop_all_runs_every_hook_and_clears_the_app_in_use() -> None:
    ran: list[str] = []

    async def slow() -> None:
        await asyncio.sleep(10)

    async def gentle() -> None:
        ran.append("async")

    def failing() -> None:
        raise RuntimeError("driver gone")

    unhooks = [
        register_stop_hook(lambda: ran.append("sync"), name="sync"),
        register_stop_hook(gentle, name="async"),
        register_stop_hook(failing, name="failing"),
        register_stop_hook(slow, name="slow"),
    ]
    set_using_app("Notepad")
    try:
        summary = await stop_all(hook_timeout_s=0.05)
    finally:
        for unhook in unhooks:
            unhook()

    assert sorted(ran) == ["async", "sync"]
    assert summary["hooks"] == 4
    assert summary["hooks_failed"] == ["failing"]
    assert summary["hooks_timed_out"] == ["slow"]
    assert summary["cleared_app"] == "Notepad"
    assert activity_snapshot().using_app is None


@pytest.mark.asyncio
async def test_an_unregistered_hook_is_not_run() -> None:
    ran: list[str] = []
    unhook = register_stop_hook(lambda: ran.append("x"))
    unhook()

    summary = await stop_all()

    assert ran == [] and summary["hooks"] == 0


def test_the_indicator_counts_as_hidden_until_the_shell_shows_it() -> None:
    assert indicator_visible() is False
    set_indicator_visible(True)
    assert indicator_visible() is True


# ---- the activity model --------------------------------------------------------


def test_the_app_in_use_is_one_clean_line() -> None:
    set_using_app("  Note\npad  ")
    assert activity_snapshot() == ActivitySnapshot(
        busy=True, runs=0, using_app="Note pad"
    )
    set_using_app("   ")
    assert activity_snapshot().using_app is None
    assert activity_snapshot().busy is False


@pytest.mark.asyncio
async def test_a_reader_sees_the_newest_state_and_skips_the_rest() -> None:
    subscription = subscribe_activity()
    try:
        assert subscription.take() == ActivitySnapshot(False, 0, None)
        assert subscription.take() is None
        set_using_app("Notepad")
        set_using_app("Calculator")
        assert await subscription.next(timeout_s=1) == ActivitySnapshot(
            True, 0, "Calculator"
        )
        assert await subscription.next(timeout_s=0.01) is None
    finally:
        unsubscribe_activity(subscription)
    assert subscription.closed


@pytest.mark.asyncio
async def test_the_event_stream_sends_each_change_and_ends_when_closed() -> None:
    subscription = subscribe_activity()
    events = activity_events(subscription, keepalive_s=0.01)
    try:
        assert await asyncio.wait_for(anext(events), 1) == ": flow activity\n\n"
        assert await asyncio.wait_for(anext(events), 1) == (
            'data: {"busy": false, "runs": 0, "using_app": null}\n\n'
        )
        assert await asyncio.wait_for(anext(events), 1) == ": keep-alive\n\n"
        set_using_app("Notepad")
        assert await asyncio.wait_for(anext(events), 1) == (
            'data: {"busy": true, "runs": 0, "using_app": "Notepad"}\n\n'
        )
        close_activity_subscriptions()
        with pytest.raises(StopAsyncIteration):
            for _ in range(5):
                await asyncio.wait_for(anext(events), 1)
    finally:
        await events.aclose()
        unsubscribe_activity(subscription)


# ---- the endpoints -------------------------------------------------------------


def _client(peer: str = "127.0.0.1") -> TestClient:
    application = FastAPI()
    application.include_router(router)
    return TestClient(application, client=(peer, 50123))


def test_stop_all_and_the_indicator_need_the_launch_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLOW_AUTH_TOKEN", "launch-token")
    monkeypatch.delenv("FLOW_ALLOW_NO_AUTH", raising=False)
    with _client() as client:
        assert client.post("/api/v1/runtime/stop-all").status_code == 401
        shown = client.post("/api/v1/runtime/indicator", json={"visible": True})
        assert shown.status_code == 401
        assert client.get("/api/v1/runtime/activity").status_code == 401
    assert indicator_visible() is False


def test_stop_all_answers_with_what_it_stopped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLOW_AUTH_TOKEN", "launch-token")
    set_using_app("Notepad")
    with _client() as client:
        response = client.post("/api/v1/runtime/stop-all", headers=HEADERS)

    assert response.status_code == 200
    assert response.json()["cleared_app"] == "Notepad"
    assert activity_snapshot().using_app is None


def test_the_shell_reports_the_indicator(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLOW_AUTH_TOKEN", "launch-token")
    with _client() as client:
        shown = client.post(
            "/api/v1/runtime/indicator", headers=HEADERS, json={"visible": True}
        )
        assert indicator_visible() is True
        hidden = client.post(
            "/api/v1/runtime/indicator", headers=HEADERS, json={"visible": False}
        )

    assert shown.json() == {"visible": True}
    assert hidden.json() == {"visible": False}
    assert indicator_visible() is False


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/api/v1/runtime/stop-all"),
        ("post", "/api/v1/runtime/indicator"),
        ("get", "/api/v1/runtime/activity"),
    ],
)
def test_desktop_control_is_loopback_only(
    monkeypatch: pytest.MonkeyPatch, method: str, path: str
) -> None:
    monkeypatch.setenv("FLOW_AUTH_TOKEN", "launch-token")
    with _client("203.0.113.10") as client:
        response = client.request(method, path, headers=HEADERS, json={"visible": True})

    assert response.status_code == 403
    assert indicator_visible() is False
