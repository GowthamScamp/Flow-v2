"""Write THIRD_PARTY_NOTICES.txt: the licence of everything the app ships.

Covers what reaches a user's machine, not development tooling:

* npm packages bundled into the renderer (frontend production dependencies)
  and loaded by the Electron shell (desktop production dependencies);
* Python distributions frozen into the backend: those in the lock file, and
  any other whose code the built ``flow-server`` really contains;
* the runtime around them: CPython, OpenSSL, SQLite, zlib-ng, the PyInstaller
  bootloader, Microsoft's C runtime and electron-builder's elevate.exe;
* files vendored outright: ripgrep and the o200k tokenizer.

Electron's own and Chromium's notices ship with Electron
(LICENSE.electron.txt, LICENSES.chromium.html) and are not repeated. After a
dependency changes, rebuild the backend and run:

    backend/.release-venv/Scripts/python.exe scripts/generate-notices.py

``--check`` writes nothing and fails if the committed file is out of date; the
Windows release build runs it. ``scripts/notices/`` holds the licence texts a
published package leaves out, copied from its project's repository.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import ssl
import subprocess
import sys
import zlib
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "THIRD_PARTY_NOTICES.txt"
LICENSE_NAMES = ("license", "licence", "copying", "notice", "unlicense")
RULE = "=" * 78
#: Packages whose metadata names no licence, read from their bundled licence
#: file by hand. Re-check when either is upgraded.
REVIEWED = {"khroma": "MIT", "py_rust_stemmers": "MIT"}
SERVER = ROOT / "backend" / "dist-server" / "flow-server" / "flow-server.exe"
UPSTREAM = ROOT / "scripts" / "notices"
#: Licence texts a published package leaves out, kept in scripts/notices/.
FROM_UPSTREAM = {
    "@uiw/codemirror-extensions-basic-setup": "uiw.txt",
    "@uiw/react-codemirror": "uiw.txt",
    "react-remove-scroll-bar": "react-remove-scroll-bar.txt",
    "rehype-katex": "remark-math.txt",
    "remark-math": "remark-math.txt",
    "lazy-val": "lazy-val.txt",
    "flatbuffers": "flatbuffers.txt",
    "loguru": "loguru.txt",
    "tokenizers": "tokenizers.txt",
}
#: A classifier that contradicts the licence file beside it. Re-check on upgrade.
#: None at present: FastEmbed 0.9.1 declares Apache-2.0 itself, which 0.8 did not.
CORRECTED: dict[str, str] = {}
#: In the dependency tree, never in the app: vite.config.ts stubs mermaid's ELK.
NOT_SHIPPED = {"elkjs"}
_REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9._-]+)(?:\[[^\]]*\])?\s*==")


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _source_line(url: object) -> list[str]:
    """MPL-2.0 section 3.2: say where the source of a compiled copy is."""

    if not isinstance(url, str) or not url:
        return []
    url = re.sub(r"^(git\+)?(git|ssh)://(git@)?", "https://", url)
    url = re.sub(r"^git\+", "", url).removesuffix(".git")
    return [f"Source code: {url}"]


def _is_mpl(licence: object) -> bool:
    return "MPL" in str(licence) or "Mozilla" in str(licence)


def _license_texts(folder: Path) -> list[str]:
    texts = []
    for path in sorted(folder.iterdir()) if folder.is_dir() else []:
        if path.is_file() and path.name.lower().startswith(LICENSE_NAMES):
            texts.append(path.read_text(encoding="utf-8", errors="replace").strip())
    return texts


def _npm_production(package_dir: Path) -> list[tuple[str, str, str, list[str]]]:
    npm = "npm.cmd" if os.name == "nt" else "npm"
    listing = subprocess.run(
        [npm, "ls", "--omit=dev", "--all", "--json", "--long"],
        cwd=package_dir,
        capture_output=True,
        # npm writes UTF-8. Read as the computer's own code page, one unusual
        # character in a package's description lost the whole list.
        encoding="utf-8",
        check=False,
    )
    tree = json.loads(listing.stdout or "{}")
    found: dict[str, tuple[str, str, str, list[str]]] = {}

    def walk(dependencies: dict[str, dict[str, object]]) -> None:
        for name, info in dependencies.items():
            version = str(info.get("version") or "")
            key = f"{name}@{version}"
            if key in found or not version or name in NOT_SHIPPED:
                continue
            # Its own folder: a nested copy can be a different licence (B-193).
            folder = Path(str(info.get("path") or package_dir / "node_modules" / name))
            manifest = folder / "package.json"
            license_name = "UNKNOWN"
            repository: object = None
            if manifest.is_file():
                data = json.loads(manifest.read_text(encoding="utf-8"))
                declared = data.get("license") or data.get("licenses")
                if isinstance(declared, list):
                    declared = " OR ".join(
                        str(item.get("type", item))
                        if isinstance(item, dict)
                        else str(item)
                        for item in declared
                    )
                elif isinstance(declared, dict):
                    declared = declared.get("type")
                license_name = str(declared or "UNKNOWN")
                repository = data.get("repository")
                if isinstance(repository, dict):
                    repository = repository.get("url")
            texts = _license_texts(folder)
            if _is_mpl(license_name):
                texts = [*_source_line(repository), *texts]
            found[key] = (name, version, license_name, texts)
            nested = info.get("dependencies")
            if isinstance(nested, dict):
                walk(nested)

    top = tree.get("dependencies")
    if isinstance(top, dict):
        walk(top)
    return sorted(found.values())


def _frozen_distributions() -> set[str]:
    """Distributions whose code is in the built backend, which the lock cannot
    show: PyInstaller follows imports, so a tool in the build environment can
    arrive without being a dependency (B-193)."""

    if not SERVER.is_file():
        print(f"[notices] {SERVER.name} is not built; using the lock file only")
        return set()
    from PyInstaller.archive.readers import CArchiveReader

    archive = CArchiveReader(str(SERVER))
    bundle = next(name for name in archive.toc if name.upper().startswith("PYZ"))
    tops = {
        module.split(".")[0] for module in archive.open_embedded_archive(bundle).toc
    }
    frozen: set[str] = set()
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        owned = {
            Path(str(file)).parts[0].removesuffix(".py") for file in dist.files or []
        }
        if (
            name
            and name != "flow-backend"
            and owned & (tops - set(sys.stdlib_module_names))
        ):
            frozen.add(_normal(name))
    return frozen


def _python_runtime() -> list[tuple[str, str, str, list[str]]]:
    lock = ROOT / "backend" / "requirements.lock"
    wanted = {
        _normal(match.group(1))
        for line in lock.read_text(encoding="utf-8").splitlines()
        if (match := _REQUIREMENT.match(line))
    } | _frozen_distributions()
    found = []
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        if not name or _normal(name) not in wanted:
            continue
        declared = (
            dist.metadata.get("License-Expression")
            or next(
                (
                    value.split("::")[-1].strip()
                    for value in dist.metadata.get_all("Classifier") or []
                    if value.startswith("License ::")
                ),
                None,
            )
            or (dist.metadata.get("License") or "").splitlines()[0:1]
        )
        if isinstance(declared, list):
            declared = declared[0] if declared else "UNKNOWN"
        texts = []
        for file in dist.files or []:
            if Path(str(file)).name.lower().startswith(LICENSE_NAMES):
                located = Path(str(dist.locate_file(file)))
                if located.is_file():
                    texts.append(
                        located.read_text(encoding="utf-8", errors="replace").strip()
                    )
        if _is_mpl(declared):
            urls = {
                key.strip().lower(): value.strip()
                for key, _, value in (
                    item.partition(",")
                    for item in dist.metadata.get_all("Project-URL") or []
                )
            }
            home = next(
                (
                    url
                    for word in ("source", "repo", "home")
                    for key, url in urls.items()
                    if word in key
                ),
                dist.metadata.get("Home-page"),
            )
            texts = [*_source_line(home), *texts]
        found.append(
            (name, dist.version, CORRECTED.get(name, str(declared or "UNKNOWN")), texts)
        )
    return sorted(found, key=lambda item: item[0].lower())


def _text(name: str) -> str:
    return (UPSTREAM / name).read_text(encoding="utf-8").strip()


def _runtime() -> list[tuple[str, str, str, list[str]]]:
    """What surrounds the packages in the frozen backend and the install folder."""

    base = Path(sys.base_prefix)
    version = sys.version.split()[0]
    cpython = next(
        (
            path
            for path in (
                base / "LICENSE.txt",
                base / "lib" / f"python{version.rsplit('.', 1)[0]}" / "LICENSE.txt",
            )
            if path.is_file()
        ),
        None,
    )
    bootloader = metadata.distribution("pyinstaller")
    copying = next(
        file for file in bootloader.files or [] if Path(str(file)).name == "COPYING.txt"
    )
    return [
        (
            "Python (CPython runtime)",
            version,
            "PSF-2.0",
            [cpython.read_text(encoding="utf-8").strip()] if cpython else [],
        ),
        (
            "OpenSSL",
            ssl.OPENSSL_VERSION.split()[1],
            "Apache-2.0",
            [_text("openssl.txt")],
        ),
        ("zlib-ng", zlib.ZLIB_VERSION, "Zlib", [_text("zlib-ng.txt")]),
        (
            "SQLite",
            sqlite3.sqlite_version,
            "Public domain",
            ["SQLite is in the public domain: https://www.sqlite.org/copyright.html"],
        ),
        (
            "PyInstaller bootloader",
            bootloader.version,
            "GPL-2.0-or-later WITH Bootloader-exception",
            [
                Path(str(bootloader.locate_file(copying)))
                .read_text(encoding="utf-8")
                .strip()
            ],
        ),
        (
            "Microsoft C and C++ runtime",
            "",
            "Microsoft Distributable Code",
            [
                (
                    "vcruntime140.dll, msvcp140.dll, ucrtbase.dll and the "
                    "api-ms-win-*.dll files, Copyright (c)\nMicrosoft Corporation, "
                    "redistributed with the Python runtime above under Microsoft's\n"
                    "terms for its developer tools."
                )
            ],
        ),
        ("Elevate (elevate.exe)", "1.0.0.2894", "MIT", [_text("elevate.txt")]),
    ]


def _vendored() -> list[tuple[str, str, str, list[str]]]:
    tokenizer = ROOT / "backend" / "app" / "assets" / "tokenizer" / "LICENSE.tiktoken"
    ripgrep = ROOT / "backend" / "dist-server" / "flow-server" / "bin"
    ripgrep_texts = [
        (ripgrep / name).read_text(encoding="utf-8").strip()
        for name in ("ripgrep-LICENSE-MIT", "ripgrep-UNLICENSE")
        if (ripgrep / name).is_file()
    ]
    # desktop/scripts/bundle-cua-driver.mjs puts these beside cua-driver.exe.
    cua_texts = [
        (ripgrep / name).read_text(encoding="utf-8").strip()
        for name in ("cua-driver-LICENSE.md", "cua-driver-THIRD_PARTY_NOTICES.md")
        if (ripgrep / name).is_file()
    ]
    return [
        ("ripgrep (bundled executable)", "15.2.0", "MIT OR Unlicense", ripgrep_texts),
        ("Cua Driver (bundled executable)", "0.68.1", "MIT", cua_texts),
        (
            "tiktoken o200k_base encoding (vendored data)",
            "0.14.0",
            "MIT",
            [tokenizer.read_text(encoding="utf-8").strip()]
            if tokenizer.is_file()
            else [],
        ),
    ]


def _section(title: str, entries: list[tuple[str, str, str, list[str]]]) -> list[str]:
    lines = [RULE, title, RULE, ""]
    for name, version, license_name, texts in entries:
        lines.append(f"{name} {version}".rstrip())
        lines.append(f"License: {license_name}")
        lines.append("")
        for text in texts:
            lines.extend([text, ""])
        lines.append("-" * 78)
    lines.append("")
    return lines


def main(*, check: bool = False) -> None:
    sections = [
        ("Renderer (bundled npm packages)", _npm_production(ROOT / "frontend")),
        ("Desktop shell (npm packages)", _npm_production(ROOT / "desktop")),
        ("Backend (Python distributions)", _python_runtime()),
        ("Runtime and native components", _runtime()),
        ("Vendored files", _vendored()),
    ]
    lines = [
        "Flow -- third-party notices",
        "",
        "Flow includes the software listed below. Each is distributed under",
        "its own licence, reproduced here as found in the package. Electron's and",
        "Chromium's notices are in the install folder (LICENSE.electron.txt and",
        "LICENSES.chromium.html).",
        "",
    ]
    unknown = []
    sections = [
        (
            title,
            [
                (
                    name,
                    version,
                    REVIEWED.get(name, lic) if lic == "UNKNOWN" else lic,
                    texts
                    or (
                        [_text(FROM_UPSTREAM[name])] if name in FROM_UPSTREAM else texts
                    ),
                )
                for name, version, lic, texts in entries
            ],
        )
        for title, entries in sections
    ]
    for title, entries in sections:
        lines.extend(_section(title, entries))
        unknown.extend(
            f"{name} {version}" for name, version, lic, _ in entries if lic == "UNKNOWN"
        )
    # Licence files arrive with CRLF and trailing spaces; the repo keeps LF and
    # no trailing whitespace.
    text = "\n".join(line.rstrip() for line in "\n".join(lines).splitlines())
    text = text.rstrip() + "\n"
    if check:
        if not OUT.is_file() or OUT.read_text(encoding="utf-8") != text:
            raise SystemExit(
                f"{OUT.name} does not match what ships. Run scripts/generate-notices.py"
            )
        print(f"[notices] {OUT.name} matches what ships")
        return
    OUT.write_text(text, encoding="utf-8", newline="\n")
    counts = ", ".join(
        f"{title.split(' (')[0]}: {len(entries)}" for title, entries in sections
    )
    print(f"[notices] wrote {OUT.name} ({OUT.stat().st_size // 1024} KiB; {counts})")
    if unknown:
        print("[notices] no declared licence (review by hand): " + ", ".join(unknown))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if out of date")
    main(check=parser.parse_args().check)
