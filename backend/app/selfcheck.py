"""Packaging self-check: prove the frozen backend can use what it ships.

PyInstaller follows static imports. Package data files, grammars loaded by
name and native extensions are found only when first used -- which, for a
packaged app, is on a user's machine. The desktop build runs
``open-friday-server --self-check`` on the frozen binary so those failures
surface at build time instead. Each check runs the real code path on a tiny
input and touches neither the network nor user data.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable

_PAGE = (
    "<html><head><title>Example Domain</title>"
    '<meta property="article:published_time" content="2024-03-03T10:00:00Z">'
    '<meta name="author" content="Jane Doe"></head><body>'
    "<nav><a href='/'>Home</a> | <a href='/about'>About</a></nav>"
    "<article><h1>Example Domain</h1>"
    + "<p>This domain is for use in documentation examples without needing "
    "permission. Avoid use in operations.</p>"
    * 3
    + "<table><tr><th>Key</th><th>Value</th></tr><tr><td>a</td><td>1</td></tr>"
    "</table></article><footer>Footer links</footer></body></html>"
)
_REPORT = "## Findings\n\n- One [1]\n\n| Claim | Source |\n|---|---|\n| One | [1] |\n"


def _page_extraction() -> str:
    from .tools.research.extract import extract_readable

    readable = extract_readable(_PAGE, "https://example.com/")
    if "documentation examples" not in readable.text:
        raise AssertionError("main content was not extracted")
    return f"{len(readable.text)} characters"


def _page_metadata() -> str:
    """Publication date and author: trafilatura's metadata pass and htmldate."""

    from .tools.research.extract import extract_readable

    readable = extract_readable(_PAGE, "https://example.com/")
    if readable.published_at != "2024-03-03" or readable.author != "Jane Doe":
        raise AssertionError(
            f"metadata not extracted: {readable.published_at!r}, {readable.author!r}"
        )
    return f"{readable.published_at} by {readable.author}"


def _docx() -> str:
    from .reports import render_docx

    return f"{len(render_docx('Self-check', _REPORT))} bytes"


def _pdf() -> str:
    from .reports import render_pdf

    return f"{len(render_pdf('Self-check', _REPORT))} bytes"


def _tokenizer() -> str:
    from .agent.tokens import encoding

    return f"{len(encoding().encode('open Friday self-check'))} tokens"


def _grammars() -> str:
    from .codegraph.extract import extract

    samples = {
        "a.py": b"def f():\n    return 1\n",
        "a.js": b"export function f() { return 1; }\n",
        "a.ts": b"export function f(): number { return 1; }\n",
        "a.tsx": b"export const A = () => <div />;\n",
        "a.rs": b"pub fn f() -> i32 { 1 }\n",
        "a.go": b"package a\nfunc F() int { return 1 }\n",
        "A.java": b"class A { int f() { return 1; } }\n",
        "a.c": b"int f(void) { return 1; }\n",
        "a.cpp": b"int f() { return 1; }\n",
    }
    for path, source in samples.items():
        if not extract(path, source).symbols:
            raise AssertionError(f"no symbols parsed from {path}")
    return f"{len(samples)} languages"


CHECKS: dict[str, Callable[[], str]] = {
    "page_extraction": _page_extraction,
    "page_metadata": _page_metadata,
    "docx_export": _docx,
    "pdf_export": _pdf,
    "tokenizer": _tokenizer,
    "code_grammars": _grammars,
}


def run() -> int:
    """Run every check, print one JSON line of results, return the exit code."""

    results: dict[str, dict[str, object]] = {}
    for name, check in CHECKS.items():
        try:
            results[name] = {"ok": True, "detail": check()}
        except Exception as error:
            # Reported, not raised: one run should name every broken check.
            results[name] = {"ok": False, "detail": f"{type(error).__name__}: {error}"}
    print(json.dumps(results), flush=True)
    failed = [name for name, result in results.items() if not result["ok"]]
    if failed:
        print(f"self-check failed: {', '.join(failed)}", file=sys.stderr)
        return 1
    return 0
