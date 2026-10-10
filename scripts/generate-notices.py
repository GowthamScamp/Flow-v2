"""Write THIRD_PARTY_NOTICES.txt: the licence of everything the app ships.

Covers what reaches a user's machine, not development tooling:

* npm packages bundled into the renderer (frontend production dependencies)
  and loaded by the Electron shell (desktop production dependencies);
* Python distributions frozen into the backend, read from the release
  environment (``backend/.release-venv``) that the desktop build uses;
* files vendored outright: ripgrep and the o200k tokenizer.

Electron's own and Chromium's notices ship with Electron (LICENSE,
LICENSES.chromium.html) and are not repeated. Run after dependency changes:

    backend/.release-venv/Scripts/python.exe scripts/generate-notices.py
"""

from __future__ import annotations

import json
import os
import subprocess
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "THIRD_PARTY_NOTICES.txt"
LICENSE_NAMES = ("license", "licence", "copying", "notice", "unlicense")
RULE = "=" * 78
#: Packages whose metadata names no licence, read from their bundled licence
#: file by hand. Re-check when either is upgraded.
REVIEWED = {"khroma": "MIT", "py_rust_stemmers": "MIT"}


def _license_texts(folder: Path) -> list[str]:
    texts = []
    for path in sorted(folder.iterdir()) if folder.is_dir() else []:
        if path.is_file() and path.name.lower().startswith(LICENSE_NAMES):
            texts.append(path.read_text(encoding="utf-8", errors="replace").strip())
    return texts


def _npm_production(package_dir: Path) -> list[tuple[str, str, str, list[str]]]:
    npm = "npm.cmd" if os.name == "nt" else "npm"
    listing = subprocess.run(
        [npm, "ls", "--omit=dev", "--all", "--json"],
        cwd=package_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    tree = json.loads(listing.stdout or "{}")
    found: dict[str, tuple[str, str, str, list[str]]] = {}

    def walk(dependencies: dict[str, dict[str, object]]) -> None:
        for name, info in dependencies.items():
            version = str(info.get("version") or "")
            key = f"{name}@{version}"
            if key in found or not version:
                continue
            folder = package_dir / "node_modules" / name
            manifest = folder / "package.json"
            license_name = "UNKNOWN"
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
            found[key] = (name, version, license_name, _license_texts(folder))
            nested = info.get("dependencies")
            if isinstance(nested, dict):
                walk(nested)

    top = tree.get("dependencies")
    if isinstance(top, dict):
        walk(top)
    return sorted(found.values())


def _python_runtime() -> list[tuple[str, str, str, list[str]]]:
    lock = ROOT / "backend" / "requirements.lock"
    wanted = {
        line.split("==", 1)[0].strip().lower().replace("_", "-")
        for line in lock.read_text(encoding="utf-8").splitlines()
        if "==" in line and not line.lstrip().startswith("#")
    }
    found = []
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        if not name or name.lower().replace("_", "-") not in wanted:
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
        found.append((name, dist.version, str(declared or "UNKNOWN"), texts))
    return sorted(found, key=lambda item: item[0].lower())


def _vendored() -> list[tuple[str, str, str, list[str]]]:
    tokenizer = ROOT / "backend" / "app" / "assets" / "tokenizer" / "LICENSE.tiktoken"
    ripgrep = ROOT / "backend" / "dist-server" / "open-friday-server" / "bin"
    ripgrep_texts = [
        (ripgrep / name).read_text(encoding="utf-8").strip()
        for name in ("ripgrep-LICENSE-MIT", "ripgrep-UNLICENSE")
        if (ripgrep / name).is_file()
    ]
    return [
        ("ripgrep (bundled executable)", "15.2.0", "MIT OR Unlicense", ripgrep_texts),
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


def main() -> None:
    sections = [
        ("Renderer (bundled npm packages)", _npm_production(ROOT / "frontend")),
        ("Desktop shell (npm packages)", _npm_production(ROOT / "desktop")),
        ("Backend (Python distributions)", _python_runtime()),
        ("Vendored files", _vendored()),
    ]
    lines = [
        "open Friday -- third-party notices",
        "",
        "open Friday includes the software listed below. Each is distributed under",
        "its own licence, reproduced here as found in the package. Electron's and",
        "Chromium's notices ship with Electron (LICENSE, LICENSES.chromium.html).",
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
                    texts,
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
    OUT.write_text(text.rstrip() + "\n", encoding="utf-8", newline="\n")
    counts = ", ".join(
        f"{title.split(' (')[0]}: {len(entries)}" for title, entries in sections
    )
    print(f"[notices] wrote {OUT.name} ({OUT.stat().st_size // 1024} KiB; {counts})")
    if unknown:
        print("[notices] no declared licence (review by hand): " + ", ".join(unknown))


if __name__ == "__main__":
    main()
