"""Run the same sequential verification gate locally and in both CI platforms."""

from __future__ import annotations

import argparse
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGETS = [
    "backend/app",
    "backend/evals",
    "backend/scripts",
    "backend/tests",
    "backend/live_tests",
    "scripts",
]


def verify(*, release: bool, coverage: bool, browser: bool) -> None:
    environment = ROOT / "backend" / (".release-venv" if release else ".venv")
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        raise SystemExit(f"Missing verification environment: {python}")
    frontend = ROOT / "frontend"
    node_environment = {**os.environ, "PYTHONIOENCODING": "utf-8"}

    def run(name: str, command: list[str], cwd: Path = ROOT) -> None:
        print(f"[verify] {name}", flush=True)
        subprocess.run(command, cwd=cwd, env=node_environment, check=True)

    def node(name: str, arguments: list[str], cwd: Path = ROOT) -> None:
        run(name, ["node", *arguments], cwd)

    def py(name: str, arguments: list[str]) -> None:
        run(name, [str(python), *arguments])

    node("Node runtime", ["desktop/scripts/require-node.mjs"])
    py("Python lint", ["-m", "ruff", "check", *TARGETS])
    py("Python format", ["-m", "ruff", "format", "--check", *TARGETS])
    py(
        "Strict Python types",
        ["-m", "mypy", "--config-file", "backend/pyproject.toml", "backend/app"],
    )
    py("Python compilation", ["-m", "compileall", "-q", *TARGETS])
    py("Python dependency consistency", ["-m", "pip", "check"])
    py("Secrets", ["backend/scripts/check-secrets.py"])
    py("Whitespace and LF", ["scripts/check-worktree.py"])
    node("JavaScript lint", ["scripts/run-js-check.mjs", "lint"])
    node("JavaScript format", ["scripts/run-js-check.mjs", "format:check"])
    node("Lint compatibility", ["frontend/scripts/check-lint-toolchain.mjs"])
    node(
        "Desktop helper regressions",
        [
            "--test",
            *[
                str(path.relative_to(ROOT))
                for path in sorted((ROOT / "desktop/scripts").glob("*.test.mjs"))
            ],
        ],
    )
    typescript = "node_modules/typescript/bin/tsc"
    node("Frontend types", [typescript, "-b", "--noEmit"], frontend)
    node("Frontend config types", [typescript, "-p", "tsconfig.node.json"], frontend)
    node(
        "End-to-end types",
        ["frontend/node_modules/typescript/bin/tsc", "-p", "e2e/tsconfig.json"],
    )
    node(
        "Frontend tests",
        [
            "node_modules/vitest/vitest.mjs",
            "run",
            *(["--coverage"] if coverage else []),
        ],
        frontend,
    )
    node("Build types", [typescript, "-b"], frontend)
    node("Production frontend", ["node_modules/vite/bin/vite.js", "build"], frontend)
    node("Bundle sizes", ["frontend/scripts/check-bundle-size.mjs"])
    node("Generated API", ["frontend/scripts/generate-api.mjs"])
    run(
        "API freshness",
        [
            "git",
            "diff",
            "--exit-code",
            "--",
            "frontend/src/api/openapi.generated.json",
            "frontend/src/api/generated.ts",
        ],
    )
    # Tests read the completed renderer and its CSP hashes. Never rebuild in parallel.
    pytest = [
        "-m",
        "pytest",
        "backend/tests",
        "-q",
        "-p",
        "no:cacheprovider",
        "-W",
        "error",
    ]
    if coverage:
        pytest.extend(
            [
                "--cov=app",
                "--cov-config=backend/pyproject.toml",
                "--cov-report=html:qa-artifacts/coverage/backend-html",
                "--cov-report=json:qa-artifacts/coverage/backend.json",
                "--cov-report=term:skip-covered",
            ]
        )
    py("Backend tests", pytest)
    if browser:
        node_environment["E2E_BACKEND_PYTHON"] = str(python)
        node(
            "Browser acceptance",
            [
                "e2e/node_modules/@playwright/test/cli.js",
                "test",
                "--config",
                "e2e/playwright.config.ts",
                "--project=browser",
                "smoke.spec.ts",
                "streaming-reliability.spec.ts",
                "console-clean.spec.ts",
            ],
        )
        # React reports missing keys, invalid panel layouts and leaked effects
        # only in a development build; the same flows run against one too.
        node("Browser console (development build)", ["e2e/scripts/test-dev.mjs"])
    print("[verify] All requested checks passed.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", action="store_true")
    parser.add_argument("--coverage", action="store_true")
    parser.add_argument("--browser", action="store_true")
    options = parser.parse_args()
    try:
        verify(
            release=options.release, coverage=options.coverage, browser=options.browser
        )
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode) from error
