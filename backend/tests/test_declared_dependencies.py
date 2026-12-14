"""Every third-party package the app imports is declared in pyproject.toml.

A package that arrives only because another one happens to need it can vanish
when that one changes. pywin32 came only through qdrant-client and portalocker
until B-212, and without it the PDF reader runs without its memory cap. The
scan reads every import in ``app/``, including those inside functions.
"""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from importlib.metadata import PackageNotFoundError, packages_distributions, requires
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]

#: Modules whose package cannot be found from the module name: pywin32 adds
#: ``win32con`` through a .pth file, and neither package is installed off Windows.
PACKAGE_OF = {
    "pythoncom": "pywin32",
    "pywintypes": "pywin32",
    "win32api": "pywin32",
    "win32con": "pywin32",
    "win32job": "pywin32",
    "winpty": "pywinpty",
}

#: Imported directly but installed by a declared package that requires it.
#: Each pair is checked against that package's own metadata below.
PROVIDED_BY = {
    "starlette": ("fastapi", None),
    "watchfiles": ("uvicorn", "standard"),
    "websockets": ("uvicorn", "standard"),
}


def _name(requirement: str) -> str:
    """The normalized package name at the start of a requirement string."""
    head = re.split(r"[\s;<>=!~\[]", requirement, maxsplit=1)[0]
    return re.sub(r"[-_.]+", "-", head).lower()


def _requirements() -> list[str]:
    """Runtime requirements: the dependencies and every extra but ``dev``."""
    project = tomllib.loads((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]
    found = list(project["dependencies"])
    for group, extra in project.get("optional-dependencies", {}).items():
        if group != "dev":
            found += extra
    return found


def _declared() -> set[str]:
    return {_name(r) for r in _requirements()}


def _imported() -> dict[str, set[str]]:
    """Top-level third-party module names, each with the files importing it."""
    found: dict[str, set[str]] = {}
    for path in sorted((BACKEND / "app").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules = [node.module]
            else:
                continue
            for module in modules:
                top = module.split(".")[0]
                if top != "app" and top not in sys.stdlib_module_names:
                    found.setdefault(top, set()).add(
                        path.relative_to(BACKEND).as_posix()
                    )
    return found


def test_every_imported_package_is_declared() -> None:
    declared = _declared()
    installed = packages_distributions()
    missing = []
    for module, files in sorted(_imported().items()):
        if module in PROVIDED_BY:
            continue
        packages = installed.get(module) or [PACKAGE_OF.get(module, module)]
        if not any(_name(package) in declared for package in packages):
            missing.append(f"{module} ({', '.join(packages)}) in {sorted(files)}")
    assert not missing, "Imported but not declared in pyproject.toml:\n" + "\n".join(
        missing
    )


def test_packages_imported_through_another_are_required_by_it() -> None:
    ours = _requirements()
    for module, (parent, extra) in PROVIDED_BY.items():
        wanted = f"{parent}[{extra}]" if extra else parent
        assert any(
            _name(r) == parent and (extra is None or f"[{extra}" in r.replace(" ", ""))
            for r in ours
        ), f"{module} comes with {wanted}, which pyproject.toml does not declare"
        try:
            theirs = requires(parent) or []
        except PackageNotFoundError:
            raise AssertionError(f"{parent} is declared but not installed") from None
        marker = re.compile(r"extra\s*==\s*['\"]" + re.escape(extra or "") + r"['\"]")
        assert any(
            _name(r) == module
            and (marker.search(r) if extra else "extra" not in r.partition(";")[2])
            for r in theirs
        ), f"{wanted} no longer requires {module}"


def test_the_scan_finds_imports_inside_functions() -> None:
    # fetch_page.py imports pywin32 only inside the function that caps the PDF
    # reader's memory; a scan of top-level imports alone would miss B-212.
    assert "app/tools/research/fetch_page.py" in _imported()["win32job"]
