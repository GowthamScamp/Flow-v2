"""search_code — via ripgrep if present, else the pure-Python fallback."""

from __future__ import annotations

from typing import ClassVar

import pytest

from app.tools.base import ToolContext
from app.tools.code.search_code import SearchCodeTool


@pytest.mark.asyncio
async def test_finds_matches(tmp_path):
    (tmp_path / "a.py").write_text("def foo():\n    return 42\n")
    (tmp_path / "b.py").write_text("x = 1\n")
    ctx = ToolContext(workspace_dir=str(tmp_path))
    r = await SearchCodeTool().execute({"pattern": r"def \w+"}, ctx)
    assert r.ok and "a.py" in r.output and "foo" in r.output


@pytest.mark.asyncio
async def test_no_matches(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    ctx = ToolContext(workspace_dir=str(tmp_path))
    r = await SearchCodeTool().execute({"pattern": "zzzzz"}, ctx)
    assert r.ok and "no matches" in r.output.lower()


@pytest.mark.asyncio
async def test_glob_filter(tmp_path):
    (tmp_path / "a.py").write_text("target\n")
    (tmp_path / "a.txt").write_text("target\n")
    ctx = ToolContext(workspace_dir=str(tmp_path))
    r = await SearchCodeTool().execute({"pattern": "target", "glob": "*.py"}, ctx)
    assert r.ok and "a.py" in r.output and "a.txt" not in r.output


@pytest.mark.asyncio
async def test_python_fallback_rejects_catastrophic_regex(tmp_path, monkeypatch):
    import app.tools.code.search_code as module

    (tmp_path / "a.txt").write_text("a" * 10_000, encoding="utf-8")
    monkeypatch.setattr(module, "ripgrep_binary", lambda: None)

    result = await SearchCodeTool().execute(
        {"pattern": "(a+)+$"}, ToolContext(workspace_dir=str(tmp_path))
    )

    assert not result.ok
    assert "too complex" in result.error


@pytest.mark.asyncio
async def test_python_fallback_skips_oversized_files(tmp_path, monkeypatch):
    import app.tools.code.search_code as module

    # Real text holding the word, so only its size can keep it out; the same
    # line in a small file is found.
    line = "the target is here\n"
    (tmp_path / "large.txt").write_text(
        line * (2 * 1024 * 1024 // len(line) + 1), encoding="utf-8"
    )
    (tmp_path / "small.txt").write_text(line, encoding="utf-8")
    monkeypatch.setattr(module, "ripgrep_binary", lambda: None)

    result = await SearchCodeTool().execute(
        {"pattern": "target"}, ToolContext(workspace_dir=str(tmp_path))
    )

    assert result.ok
    assert "small.txt:1:the target is here" in result.output
    assert "large.txt" not in result.output


def test_ripgrep_subprocess_does_not_inherit_credentials(tmp_path, monkeypatch):
    import app.tools.code.search_code as module

    captured: dict[str, object] = {}

    class FakeProcess:
        stdout: ClassVar[list[str]] = []
        returncode = 1

        def wait(self, timeout):
            return self.returncode

        def poll(self):
            return self.returncode

        def kill(self):
            self.returncode = -1

    def fake_popen(_command, **kwargs):
        captured.update(kwargs)
        return FakeProcess()

    monkeypatch.setenv("OPENROUTER_API_KEY", "provider-secret")
    monkeypatch.setenv("HTTPS_PROXY", "http://user:proxy-secret@proxy.example")
    monkeypatch.setenv("FLOW_SAFE_SETTING", "kept")
    monkeypatch.setattr(module.subprocess, "Popen", fake_popen)

    result = module._ripgrep("rg", "target", tmp_path, tmp_path, None)

    assert result is not None and result.ok
    # Run from the workspace with nothing on stdin (B-070).
    assert captured["cwd"] == tmp_path
    assert captured["stdin"] == module.subprocess.DEVNULL
    environment = captured["env"]
    assert isinstance(environment, dict)
    assert "OPENROUTER_API_KEY" not in environment
    assert "HTTPS_PROXY" not in environment
    assert environment["FLOW_SAFE_SETTING"] == "kept"


def test_the_python_fallback_finds_no_line_after_the_last(tmp_path):
    from app.tools.code.search_code import _python_search

    (tmp_path / "a.txt").write_text("one\n\ntwo\n", encoding="utf-8")
    (tmp_path / "b.txt").write_text("", encoding="utf-8")

    found = _python_search("^$", tmp_path, tmp_path, None)

    assert found.output == "a.txt:2:"
