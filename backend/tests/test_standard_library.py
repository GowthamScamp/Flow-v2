"""The list of Python's own modules (codegraph/standard_library.py), against Python."""

from __future__ import annotations

import pkgutil
import sys
from collections.abc import Iterator, Sequence
from importlib.util import find_spec

import pytest

from app.codegraph import standard_library
from app.codegraph.standard_library import is_standard_module

#: What the list leaves out, with the reason there.
LEFT_OUT = {"encodings", "idlelib", "lib2to3", "pydoc_data", "test", "turtledemo"}
#: On the list, and not a file in every Python from 3.12 to 3.14: came later, went
#: since, or made by importing something else.
NOT_IN_EVERY_ONE = {
    "asyncio.graph",
    "asyncio.tools",
    "collections.abc",
    "compression.bz2",
    "compression.gzip",
    "compression.lzma",
    "compression.zlib",
    "compression.zstd",
    "concurrent.futures.interpreter",
    "concurrent.interpreters",
    "dbm.sqlite3",
    "importlib.metadata.diagnose",
    "msilib.schema",
    "msilib.sequence",
    "msilib.text",
    "os.path",
    "pathlib.types",
    "string.templatelib",
    "tkinter.tix",
    "xml.parsers.expat.errors",
    "xml.parsers.expat.model",
}


def _inside(package: str, places: Sequence[str]) -> Iterator[str]:
    """The public modules in a package's folders; nothing is imported."""
    for item in pkgutil.iter_modules(places):
        if item.name.startswith("_"):
            continue
        name = f"{package}.{item.name}"
        yield name
        if item.ispkg:
            yield from _inside(name, [f"{place}/{item.name}" for place in places])


def test_the_list_is_what_this_python_has() -> None:
    found: set[str] = set()
    for top in sys.stdlib_module_names - LEFT_OUT:
        spec = None if top.startswith("_") else find_spec(top)
        if spec is not None and spec.submodule_search_locations:
            found.update(_inside(top, list(spec.submodule_search_locations)))
    listed = {
        f"{top}.{name}"
        for top, names in standard_library._INSIDE.items()
        for name in names
    }

    new = sorted(found - listed)
    assert new == [], "this Python has more: add them to codegraph/standard_library.py"
    # A Python without Tk, say, has none of a package; that says nothing.
    here = {name.split(".")[0] for name in found}
    unknown = {name for name in listed - found if name.split(".")[0] in here}
    assert sorted(unknown - NOT_IN_EVERY_ONE) == []


def test_the_answer_does_not_depend_on_what_the_app_is_frozen_with(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The installed app has no Tk and few of the others. Here none can be found.
    monkeypatch.setattr(sys, "meta_path", [])
    for name in (
        "logging",
        "tkinter",
        "tkinter.ttk",
        "unittest.mock",
        "logging.config",
        "collections.abc",
        "os.path",
        "http.client",
        "email.mime.text",
        "xml.sax.handler",
        "xml.etree.ElementTree",
        "concurrent.futures.thread",
    ):
        assert is_standard_module(name), name
    for name in ("email.sender", "test.helpers", "profile.models", "numpy", "a", ""):
        assert not is_standard_module(name), name
