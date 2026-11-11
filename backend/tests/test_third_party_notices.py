"""THIRD_PARTY_NOTICES.txt names what really ships, each with its licence text.

The file is generated (scripts/generate-notices.py) and read here as committed,
so a generator bug or a stale file fails the gate rather than a release. The
final review (B-193) found shipped packages missing, others carrying a nested
copy's licence, and no notice at all for the Python runtime around them.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RULE = "=" * 78
DIVIDER = "-" * 78


@dataclass(frozen=True)
class Entry:
    section: str
    name: str
    version: str
    license: str
    text: str


def _entries() -> list[Entry]:
    lines = (ROOT / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8").split("\n")
    found: list[Entry] = []
    section = ""
    index = 0
    while index < len(lines):
        if lines[index] == RULE and index + 2 < len(lines) and lines[index + 2] == RULE:
            section = lines[index + 1]
            index += 3
            continue
        if index + 1 < len(lines) and lines[index + 1].startswith("License: "):
            name, _, version = lines[index].rpartition(" ")
            if not version[:1].isdigit():
                name, version = lines[index], ""
            end = index + 2
            while end < len(lines) and lines[end] not in (DIVIDER, RULE):
                end += 1
            found.append(
                Entry(
                    section,
                    name,
                    version,
                    lines[index + 1].removeprefix("License: "),
                    "\n".join(lines[index + 2 : end]).strip(),
                )
            )
            index = end
            continue
        index += 1
    return found


ENTRIES = _entries()


def _one(section: str, name: str, version: str | None = None) -> Entry:
    matches = [
        entry
        for entry in ENTRIES
        if entry.section.startswith(section)
        and entry.name == name
        and version in (None, entry.version)
    ]
    assert len(matches) == 1, f"{name} {version or ''} in {section}: {len(matches)}"
    return matches[0]


def test_every_entry_declares_a_real_licence():
    unclear = [
        f"{entry.name} {entry.version}: {entry.license}"
        for entry in ENTRIES
        if entry.license in ("UNKNOWN", "") or "Proprietary" in entry.license
    ]
    assert unclear == []


def test_every_entry_reproduces_its_licence_text():
    """MIT, BSD and Apache all require the text to travel with the software."""

    assert [f"{e.name} {e.version}" for e in ENTRIES if not e.text] == []


def test_a_requirement_with_extras_is_still_listed():
    """`uvicorn[standard]==x` in the lock is uvicorn, which serves the whole app."""

    assert "BSD" in _one("Backend", "uvicorn").license


def test_packages_frozen_without_being_in_the_lock_are_listed():
    _one("Backend", "Pygments")
    _one("Backend", "setuptools")


def test_a_package_at_two_versions_keeps_each_versions_own_licence():
    assert _one("Renderer", "d3-array", "2.12.1").license == "BSD-3-Clause"
    assert _one("Renderer", "d3-array", "3.2.4").license == "ISC"
    assert _one("Renderer", "d3-shape", "1.3.7").license == "BSD-3-Clause"


@pytest.mark.parametrize(
    ("name", "expected", "phrase"),
    [
        ("Python (CPython runtime)", "PSF-2.0", "PYTHON SOFTWARE FOUNDATION LICENSE"),
        ("OpenSSL", "Apache-2.0", "Apache License"),
        ("zlib-ng", "Zlib", "Jean-loup Gailly"),
        ("SQLite", "Public domain", "public domain"),
        ("PyInstaller bootloader", "GPL-2.0", "Bootloader Exception"),
        ("Microsoft C and C++ runtime", "Microsoft", "Microsoft Corporation"),
        ("Elevate (elevate.exe)", "MIT", "Johannes Passing"),
    ],
)
def test_the_runtime_around_the_packages_is_listed(name, expected, phrase):
    entry = _one("Runtime", name)
    assert expected in entry.license
    assert phrase.lower() in entry.text.lower()


def test_mpl_packages_say_where_their_source_is():
    """MPL-2.0 section 3.2: a compiled copy says where its source is."""

    for name in ("certifi", "pathspec", "tqdm", "tld"):
        assert "Source code: https://" in _one("Backend", name).text, name
    assert "Source code: https://" in _one("Renderer", "dompurify").text


def test_nothing_is_listed_that_never_reaches_a_user():
    names = {entry.name for entry in ENTRIES}
    # vite.config.ts stubs mermaid's ELK layout, so elkjs is not in the bundle.
    assert "elkjs" not in names
    # Pydantic's mypy plugin used to drag the type checker into the backend.
    assert not {"mypy", "mypy_extensions", "librt", "ast_serialize"} & names


def test_fastembed_is_not_described_as_proprietary():
    entry = _one("Backend", "fastembed")
    assert entry.license == "Apache-2.0" and "Apache License" in entry.text


def test_the_type_checker_stays_out_of_the_backend_build():
    spec = (ROOT / "backend" / "flow-server.spec").read_text(encoding="utf-8")
    for module in (
        "mypy",
        "mypy_extensions",
        "librt",
        "ast_serialize",
        "pydantic.mypy",
    ):
        assert f'"{module}"' in spec, module


def test_the_header_names_the_files_electron_really_installs():
    head = (ROOT / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8")[:400]
    assert "LICENSE.electron.txt" in head and "LICENSES.chromium.html" in head
