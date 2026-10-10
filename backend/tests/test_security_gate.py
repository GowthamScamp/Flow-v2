"""Security grep gate for the backend (Phase 8.3).

The backend handles model output, web pages and uploaded files. None of that
may reach a code-evaluating or unsafe-deserializing call, and no subprocess may
go through a shell, where an argument becomes shell syntax. The patterns are
assembled from pieces so this file never matches itself.
"""

from __future__ import annotations

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"


def _pattern(*parts: str) -> re.Pattern[str]:
    return re.compile("".join(parts))


RULES: list[tuple[str, re.Pattern[str]]] = [
    ("eval", _pattern(r"(^|[^.\w])", r"eval\s*\(")),
    ("exec", _pattern(r"(^|[^.\w])", r"exec\s*\(")),
    ("pickle", _pattern(r"\bpickle", r"\.loads?\b")),
    ("marshal", _pattern(r"\bmarshal", r"\.loads?\b")),
    ("shell=True", _pattern(r"shell\s*=\s*", r"True")),
    ("os.system", _pattern(r"\bos\.", r"(system|popen)\s*\(")),
    ("unsafe yaml.load", _pattern(r"\byaml\.", r"load\s*\((?![^)]*SafeLoader)")),
    ("dynamic import", _pattern(r"__import", r"__\s*\(")),
]


def _violations(files: list[Path]) -> list[str]:
    found: list[str] = []
    for path in files:
        where = path.relative_to(APP.parent)
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#", 1)[0]
            for name, pattern in RULES:
                if pattern.search(code):
                    found.append(f"{where}:{number} {name}: {line.strip()}")
    return found


def test_scans_the_application_package() -> None:
    assert len(list(APP.rglob("*.py"))) > 100


def test_each_rule_recognises_what_it_forbids() -> None:
    samples = {
        "eval": "value = " + "eval(text)",
        "exec": "exec" + "(code)",
        "pickle": "pickle" + ".loads(blob)",
        "marshal": "marshal" + ".load(handle)",
        "shell=True": "subprocess.run(cmd, shell" + "=True)",
        "os.system": "os." + "system(cmd)",
        "unsafe yaml.load": "yaml." + "load(text)",
        "dynamic import": "__import" + "__(name)",
    }
    for name, sample in samples.items():
        pattern = dict(RULES)[name]
        assert pattern.search(sample), name
    for harmless in (
        "loop.run_in_executor(None, work)",
        "medieval = 1",
        "yaml.safe_load(text)",
        "asyncio.create_subprocess_exec(*argv)",
        "shell = False",
    ):
        assert not any(pattern.search(harmless) for _, pattern in RULES), harmless


def test_no_code_evaluation_unsafe_deserialization_or_shell() -> None:
    assert _violations(sorted(APP.rglob("*.py"))) == []
