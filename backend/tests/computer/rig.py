"""A CuaDesktop driving the fake Cua Driver (fake_cua.py), and its log."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from app.computer.driver import CuaDesktop

FAKE = Path(__file__).with_name("fake_cua.py")


class DriverRig:
    """The fake's scenario and log in ``folder``, and a desktop over it."""

    def __init__(self, folder: Path, **options: Any) -> None:
        self.folder = folder
        self.scenario_path = folder / "scenario.json"
        self.log_path = folder / "calls.jsonl"
        self.scenario: dict[str, Any] = {"windows": [], "elements": {}}
        self.save()
        settings: dict[str, Any] = {
            "command": [sys.executable, "-I", str(FAKE)],
            "home": folder / "cua-home",
            "environ": {},
            "extra_env": {
                "FAKE_CUA_SCENARIO": str(self.scenario_path),
                "FAKE_CUA_LOG": str(self.log_path),
            },
            "call_timeout_s": 10.0,
            **options,
        }
        self.desktop = CuaDesktop(**settings)

    def save(self) -> None:
        self.scenario_path.write_text(json.dumps(self.scenario), encoding="utf-8")

    def entries(self) -> list[dict[str, Any]]:
        if not self.log_path.exists():
            return []
        lines = self.log_path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]

    def calls(self) -> list[tuple[str, dict[str, Any]]]:
        return [(e["call"], e["args"]) for e in self.entries() if "call" in e]

    def starts(self) -> list[dict[str, Any]]:
        return [entry for entry in self.entries() if "started" in entry]


def window(
    window_id: int, pid: int, app_name: str, title: str, **more: Any
) -> dict[str, Any]:
    return {
        "window_id": window_id,
        "pid": pid,
        "app_name": app_name,
        "title": title,
        "is_on_screen": True,
        "minimized": False,
        **more,
    }


def element(index: int, role: str, label: str, **more: Any) -> dict[str, Any]:
    return {
        "element_index": index,
        "element_token": f"s00000000:{index}",
        "role": role,
        "label": label,
        "value": more.pop("value", ""),
        "enabled": more.pop("enabled", True),
        "is_password": more.pop("is_password", False),
        "actions": more.pop("actions", ["invoke"]),
        "depth": 1,
        **more,
    }


__all__ = ["FAKE", "DriverRig", "element", "window"]
