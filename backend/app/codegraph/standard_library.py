"""Which dotted names are Python's own: ``http.client`` is, ``email.sender`` is not.

A list, not a question to the Python that runs this. The installed app is frozen
with only the modules Flow itself uses (flow-server.spec), so it would not know
``tkinter.ttk`` or ``unittest.mock``, and a project's file of that name would be
taken for them there and nowhere else.
"""

from __future__ import annotations

import sys

#: The public modules inside the library's packages, in Python 3.12 to 3.14
#: together: the project looked at need not use the version Flow runs on.
#: ``tests/test_standard_library.py`` fails when the running Python has one more.
#: Left out are Python's own tests, programs and codecs (``test``, ``idlelib``,
#: ``lib2to3``, ``turtledemo``, ``pydoc_data``, ``encodings``): projects hardly ever
#: import from them, and many call a folder of their own ``test``.
_INSIDE: dict[str, frozenset[str]] = {
    top: frozenset(names.split())
    for top, names in {
        "asyncio": (
            "base_events base_futures base_subprocess base_tasks constants coroutines "
            "events exceptions format_helpers futures graph locks log mixins "
            "proactor_events protocols queues runners selector_events sslproto "
            "staggered streams subprocess taskgroups tasks threads timeouts tools "
            "transports trsock unix_events windows_events windows_utils"
        ),
        "collections": "abc",
        "compression": "bz2 gzip lzma zlib zstd",
        "concurrent": (
            "futures futures.interpreter futures.process futures.thread interpreters"
        ),
        "ctypes": (
            "macholib macholib.dyld macholib.dylib macholib.framework util wintypes"
        ),
        "curses": "ascii has_key panel textpad",
        "dbm": "dumb gnu ndbm sqlite3",
        "email": (
            "base64mime charset contentmanager encoders errors feedparser generator "
            "header headerregistry iterators message mime mime.application mime.audio "
            "mime.base mime.image mime.message mime.multipart mime.nonmultipart "
            "mime.text parser policy quoprimime utils"
        ),
        "html": "entities parser",
        "http": "client cookiejar cookies server",
        "importlib": (
            "abc machinery metadata metadata.diagnose readers resources resources.abc "
            "resources.readers resources.simple simple util"
        ),
        "json": "decoder encoder scanner tool",
        "logging": "config handlers",
        "msilib": "schema sequence text",
        "multiprocessing": (
            "connection context dummy dummy.connection forkserver heap managers pool "
            "popen_fork popen_forkserver popen_spawn_posix popen_spawn_win32 process "
            "queues reduction resource_sharer resource_tracker shared_memory "
            "sharedctypes spawn synchronize util"
        ),
        "os": "path",
        "pathlib": "types",
        "sqlite3": "dbapi2 dump",
        "string": "templatelib",
        "tkinter": (
            "colorchooser commondialog constants dialog dnd filedialog font messagebox "
            "scrolledtext simpledialog tix ttk"
        ),
        "unittest": "async_case case loader main mock result runner signals suite util",
        "urllib": "error parse request response robotparser",
        "wsgiref": "handlers headers simple_server types util validate",
        "xml": (
            "dom dom.NodeFilter dom.domreg dom.expatbuilder dom.minicompat dom.minidom "
            "dom.pulldom dom.xmlbuilder etree etree.ElementInclude etree.ElementPath "
            "etree.ElementTree etree.cElementTree parsers parsers.expat "
            "parsers.expat.errors parsers.expat.model sax sax.expatreader sax.handler "
            "sax.saxutils sax.xmlreader"
        ),
        "xmlrpc": "client server",
    }.items()
}


def is_standard_module(name: str) -> bool:
    """Whether Python's own library has the module ``name``, dotted or not."""

    top, dot, inside = name.partition(".")
    if not dot:
        return top in sys.stdlib_module_names
    return inside in _INSIDE.get(top, ())
