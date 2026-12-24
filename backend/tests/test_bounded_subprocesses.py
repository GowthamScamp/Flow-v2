from __future__ import annotations

import io
from pathlib import Path

from app import api_v1


class _FakeGitProcess:
    def __init__(self, lines: list[str]) -> None:
        self.stdout = io.StringIO("".join(lines))
        self.returncode: int | None = None
        self.killed = False

    def poll(self):
        return self.returncode

    def wait(self, timeout):
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9


def test_git_status_is_streamed_capped_and_secret_scrubbed(tmp_path, monkeypatch):
    process = _FakeGitProcess(
        ["## main\n"] + [f" M file-{index}.txt\n" for index in range(1_000)]
    )
    captured: dict[str, object] = {}

    def fake_popen(_command, **kwargs):
        captured.update(kwargs)
        return process

    monkeypatch.setenv("OPENROUTER_API_KEY", "provider-secret")
    monkeypatch.setenv("HTTPS_PROXY", "http://user:proxy-secret@proxy.example")
    monkeypatch.setattr(api_v1.subprocess, "Popen", fake_popen)
    # Questions of their own, asked with subprocess.run (which uses Popen).
    monkeypatch.setattr(api_v1, "_line_ending_option", lambda _root: [])
    monkeypatch.setattr(api_v1, "reading_environment", lambda _git, _root, env: env)

    result = api_v1._bounded_git_status(Path(tmp_path))

    assert result["available"] is True
    assert result["branch"] == "main"
    assert len(result["status"]) == 500
    assert result["status"][-1] == "!! [status truncated at 500 lines]"
    assert process.killed is True
    environment = captured["env"]
    assert isinstance(environment, dict)
    assert "OPENROUTER_API_KEY" not in environment
    assert "HTTPS_PROXY" not in environment


def test_git_status_returns_bounded_failure_text(tmp_path, monkeypatch):
    process = _FakeGitProcess(["failure " + ("x" * 10_000) + "\n"])

    def fake_popen(_command, **_kwargs):
        process.returncode = 2
        return process

    monkeypatch.setattr(api_v1.subprocess, "Popen", fake_popen)
    # Questions of their own, asked with subprocess.run (which uses Popen).
    monkeypatch.setattr(api_v1, "_line_ending_option", lambda _root: [])
    monkeypatch.setattr(api_v1, "reading_environment", lambda _git, _root, env: env)

    result = api_v1._bounded_git_status(Path(tmp_path))

    assert result["available"] is False
    assert len(result["error"]) <= 500
