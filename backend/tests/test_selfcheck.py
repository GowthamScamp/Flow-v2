"""The packaging self-check passes from source and reports failures by name."""

from __future__ import annotations

import json

import pytest

from app import selfcheck
from app.server import main


def test_every_check_passes_from_source(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--self-check"]) == 0
    results = json.loads(capsys.readouterr().out)
    assert set(results) == set(selfcheck.CHECKS)
    assert all(result["ok"] for result in results.values()), results


def test_a_broken_check_fails_the_run_and_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken() -> str:
        raise ModuleNotFoundError("No module named 'trafilatura'")

    monkeypatch.setitem(selfcheck.CHECKS, "page_extraction", broken)
    assert selfcheck.run() == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out)["page_extraction"]["ok"] is False
    assert "page_extraction" in captured.err
