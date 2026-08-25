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

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

reportlab_data = collect_data_files("reportlab")
fastembed_data = collect_data_files("fastembed")
linux_keyring_hiddenimports = []
for optional_package in ("keyring.backends", "secretstorage", "jeepney"):
    linux_keyring_hiddenimports.extend(collect_submodules(optional_package))

a = Analysis(
    # run_server.py, not app/server.py — see that file for why the indirection
    # matters (a direct entry runs as __main__ and breaks package imports).
    ["run_server.py"],
    pathex=["."],
    binaries=[],
    datas=reportlab_data + fastembed_data,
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
    ] + linux_keyring_hiddenimports,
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
    name="open-friday-server",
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
    name="open-friday-server",
)
