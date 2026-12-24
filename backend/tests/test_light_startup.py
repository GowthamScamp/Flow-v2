"""Flow starts light: what only Work's apps need loads when they are used.

Computer use, the browser, MCP connections and the permission layer's window
calls are imported on first use, never by starting the server (3.0 plan,
"Light and fast"). The check runs in a fresh interpreter, since other tests
import these modules.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]

#: Modules that must not be loaded by ``import app.main``.
LAZY = (
    "app.access.apps",
    "app.access.risk",
    "app.harness.images",
    "app.media.screens",
    "app.computer",
    "app.browser",
    "app.mcp",
)


def test_every_module_named_here_exists() -> None:
    """Renamed, one would never be loaded, and the check below never fail."""

    assert [name for name in LAZY if importlib.util.find_spec(name) is None] == []


def test_starting_the_server_loads_none_of_works_app_modules() -> None:
    script = (
        "import json, sys\n"
        "import app.main\n"
        f"print(json.dumps([m for m in {list(LAZY)!r} if m in sys.modules]))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )

    assert json.loads(result.stdout.strip().splitlines()[-1]) == []
