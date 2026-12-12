# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for the backend binary the desktop app launches.

Two things this file exists to get right:

**Hidden imports.** uvicorn/FastAPI resolve their protocol, loop, and lifespan
implementations by *string* at runtime, so PyInstaller's static analysis can't see
them and the frozen binary dies at startup with "Unknown module". They're listed
explicitly below. The same applies to our own `app.main`, which is only ever
reached via the `app.server` entry.

**Vector memory.** Qdrant is the only supported vector service and FastEmbed
performs local embeddings. Their runtime modules and package data are included;
unrelated heavyweight ML stacks remain excluded.
"""

block_cipher = None

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

reportlab_data = collect_data_files("reportlab")
fastembed_data = collect_data_files("fastembed")

# ONNX Runtime is where embedding actually happens, and PyInstaller ships no
# hook for it. Its Python package is a thin wrapper over
# `capi/onnxruntime_pybind11_state.pyd`, which in turn loads `onnxruntime.dll`
# and `onnxruntime_providers_shared.dll` from that same directory at import
# time. Static analysis sees the wrapper and none of the native files, so
# without these the frozen binary imports cleanly and then dies the first time
# a document is indexed -- the one path that only runs on a user's machine.
onnxruntime_data = collect_data_files("onnxruntime")
onnxruntime_binaries = collect_dynamic_libs("onnxruntime")
tokenizer_data = [("app/assets/tokenizer", "app/assets/tokenizer")]
# Research page extraction (ADR-030) reads package data at import or first
# use -- trafilatura its settings.cfg, jusText its stoplists, tld its suffix
# list -- and none of the three ships a PyInstaller hook. (babel, dateparser,
# python-docx, pytz and tzdata have hooks that collect theirs.)
research_data = (
    collect_data_files("trafilatura")
    + collect_data_files("justext")
    + collect_data_files("tld")
)
tiktoken_binaries = collect_dynamic_libs("tiktoken")
# `tokenizers` is a compiled Rust extension, same reasoning.
tokenizers_binaries = collect_dynamic_libs("tokenizers")
# FastEmbed selects a model implementation from a registry, so its submodules
# are reachable by name rather than by a visible import.
fastembed_hiddenimports = collect_submodules("fastembed")

linux_keyring_hiddenimports = []
for optional_package in ("keyring.backends", "secretstorage", "jeepney"):
    linux_keyring_hiddenimports.extend(collect_submodules(optional_package))

# The code graph loads its tree-sitter grammars by name (ADR-029), which
# PyInstaller cannot follow; each grammar is one compiled `_binding` module.
codegraph_hiddenimports = ["networkx.algorithms.community"]
for grammar in (
    "tree_sitter_c",
    "tree_sitter_cpp",
    "tree_sitter_go",
    "tree_sitter_java",
    "tree_sitter_javascript",
    "tree_sitter_python",
    "tree_sitter_rust",
    "tree_sitter_typescript",
):
    codegraph_hiddenimports.extend(collect_submodules(grammar))

a = Analysis(
    # run_server.py, not app/server.py — see that file for why the indirection
    # matters (a direct entry runs as __main__ and breaks package imports).
    ["run_server.py"],
    pathex=["."],
    binaries=onnxruntime_binaries + tokenizers_binaries + tiktoken_binaries,
    datas=reportlab_data
    + fastembed_data
    + onnxruntime_data
    + tokenizer_data
    + research_data,
    hiddenimports=[
        # Reached only through our own entry point.
        "app.main",
        "app.ws",
        # uvicorn resolves these by name at runtime.
        "uvicorn.logging",
        "uvicorn.loops",
        "uvicorn.loops.auto",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols",
        "uvicorn.protocols.http",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.protocols.websockets",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.protocols.websockets.websockets_impl",
        "uvicorn.lifespan",
        "uvicorn.lifespan.on",
        "uvicorn.lifespan.off",
        # The WebSocket implementation uvicorn[standard] selects.
        "websockets",
        "websockets.legacy",
        "websockets.legacy.server",
        # Stdlib bits pulled in dynamically by our storage layer.
        "sqlite3",
        "encodings.idna",
        # Runtime-selected credential and document backends.
        "pypdf",
        # Work's Office tools import these by name on first use
        # (app/tools/office/formats.py), out of PyInstaller's sight. Named
        # here, their contrib hooks collect the rest (python-pptx's templates).
        "openpyxl",
        "pptx",
        # Semantic memory. `qdrant_client` and the ONNX stack are imported
        # inside functions so the app starts without them, which also keeps
        # them out of PyInstaller's reach unless named here.
        "qdrant_client",
        # The embedded store: `QdrantClient(path=...)` resolves to this, and it
        # is the default backend, so a miss here breaks the common case.
        "qdrant_client.local",
        "qdrant_client.local.qdrant_local",
        "onnxruntime",
        "onnxruntime.capi",
        "onnxruntime.capi._pybind_state",
        "onnxruntime.capi.onnxruntime_validation",
        "tokenizers",
        "tiktoken",
        "tiktoken._tiktoken",
    ]
    + fastembed_hiddenimports
    + linux_keyring_hiddenimports
    + codegraph_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # FastEmbed uses ONNX directly; unrelated ML stacks stay excluded.
        "torch",
        "transformers",
        # Dev-only.
        "pytest",
        "_pytest",
        "PyInstaller",
        # Pydantic's mypy plugin would otherwise freeze the type checker from
        # the build environment into the app (B-193).
        "pydantic.mypy",
        "mypy",
        "mypy_extensions",
        "librt",
        "ast_serialize",
        # Never used; PyInstaller otherwise drags in all of Tk.
        "tkinter",
        "matplotlib",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="flow-server",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    # console=True: this is a child process whose stdout carries the readiness
    # handshake. The Electron shell spawns it without a visible window.
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

# onedir, not onefile: a onefile build unpacks the whole app to a temp dir on
# every launch (slow start, and antivirus scans it each time). The directory
# ships inside the Electron app's resources, where the user never sees it.
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="flow-server",
)
