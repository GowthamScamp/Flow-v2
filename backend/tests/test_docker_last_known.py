"""Opening a Work task does not wait for Docker (2026-12-25)."""

from __future__ import annotations

import threading
import time

import pytest

from app.config import load_config
from app.sandbox import docker_sandbox, select


@pytest.fixture(autouse=True)
def fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(docker_sandbox, "_probe_cache", None)
    monkeypatch.setattr(docker_sandbox, "_refreshing", threading.Lock())


def _wait_for_the_refresh() -> None:
    assert docker_sandbox._refreshing.acquire(timeout=5)
    docker_sandbox._refreshing.release()


def test_the_last_answer_is_given_at_once_and_asked_for_again_behind_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[float] = []
    answer = threading.Event()

    def slow() -> bool:
        asked.append(time.monotonic())
        assert answer.wait(5)
        return True

    monkeypatch.setattr(docker_sandbox, "_probe_docker", slow)

    started = time.monotonic()
    # Never asked yet: said to be off, not waited for.
    assert [docker_sandbox.docker_last_known() for _ in range(5)] == [False] * 5
    assert time.monotonic() - started < 1
    answer.set()
    _wait_for_the_refresh()

    assert docker_sandbox.docker_last_known() is True
    assert len(asked) == 1, "one question at a time, and a fresh answer asks none"


def test_an_old_answer_stands_until_the_new_one_is_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = time.monotonic() - docker_sandbox._PROBE_TTL_S - 1
    monkeypatch.setattr(docker_sandbox, "_probe_cache", (old, True))
    monkeypatch.setattr(docker_sandbox, "_probe_docker", lambda: False)

    assert docker_sandbox.docker_last_known() is True
    _wait_for_the_refresh()
    assert docker_sandbox.docker_last_known() is False


def test_the_name_shown_follows_what_is_forced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(select, "docker_last_known", lambda: True)
    for forced, shown in (("local", "local"), ("docker", "docker"), ("auto", "docker")):
        config = load_config().model_copy(update={"sandbox": forced})
        monkeypatch.setattr(select, "load_config", lambda config=config: config)
        assert select.known_sandbox_name() == shown
