"""
Standalone server entry point — what the desktop app launches.

Running ``uvicorn app.main:app`` works fine from a checkout, but a packaged
binary needs a single callable entry that owns its own port selection and prints
where it landed. This module is that entry, and it is the PyInstaller target.

Contract with the Electron shell (``desktop/electron/main.cjs``):

* ``--port 0`` (the default) binds an OS-assigned free port, so two instances
  never collide and we never guess at what's already taken.
* Once listening, exactly one line is written to stdout:
      ``OPEN_FRIDAY_READY {"port": 51234}``
  The shell waits for that line rather than polling a guessed port — no race, no
  fixed-port assumption, and a clean failure if the backend dies at startup.
* Everything else goes to stderr, so that handshake line is never polluted.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import secrets
import socket
import sys

READY_PREFIX = "OPEN_FRIDAY_READY"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="open-friday-server")
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="port to bind; 0 (default) picks a free one and reports it on stdout",
    )
    parser.add_argument("--host", default="127.0.0.1", help="bind address (loopback by default)")
    args = parser.parse_args(argv)

    try:
        loopback = args.host == "localhost" or ipaddress.ip_address(args.host).is_loopback
    except ValueError:
        loopback = False
    if not loopback:
        parser.error("open Friday is a single-user local application and only binds to loopback")

    generated_token: str | None = None
    if not os.getenv("OPEN_FRIDAY_AUTH_TOKEN") and os.getenv("OPEN_FRIDAY_ALLOW_NO_AUTH") != "1":
        generated_token = secrets.token_urlsafe(32)
        os.environ["OPEN_FRIDAY_AUTH_TOKEN"] = generated_token

    # Imported here, not at module scope: it pulls in the whole app (and its
    # config/.env read), which we don't want to pay for on `--help`.
    import uvicorn

    from .desktop_control import attach_runtime_server, detach_runtime_server
    from .main import app

    # Bind before announcing readiness. Passing the bound socket into Uvicorn
    # removes both the free-port race and the false READY message on bind failure.
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind((args.host, args.port))
    listener.listen(2048)
    port = int(listener.getsockname()[1])

    # Announce before serving. uvicorn blocks, so a post-run print would never
    # arrive; binding is effectively immediate after this line.
    ready = {"port": port, "host": args.host}
    if generated_token is not None:
        # Standalone operators need the generated bearer token. The Electron
        # launcher always supplies its own token, so packaged logs never contain it.
        ready["token"] = generated_token
    print(f"{READY_PREFIX} {json.dumps(ready)}", flush=True)

    config = uvicorn.Config(
        app,
        host=args.host,
        port=port,
        log_level="warning",
        access_log=False,
        ws_max_size=8 * 1024 * 1024,
    )
    server = uvicorn.Server(config)
    attach_runtime_server(app, server)
    try:
        server.run(sockets=[listener])
    finally:
        detach_runtime_server(app, server)
        listener.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
