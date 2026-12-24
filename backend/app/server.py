"""
Standalone server entry point — what the desktop app launches.

Running ``uvicorn app.main:app`` works fine from a checkout, but a packaged
binary needs a single callable entry that owns its own port selection and prints
where it landed. This module is that entry, and it is the PyInstaller target.

Contract with the Electron shell (``desktop/electron/main.cjs``):

* ``--port 0`` (the default) binds an OS-assigned free port, so two instances
  never collide and we never guess at what's already taken.
* Once listening, exactly one line is written to stdout:
      ``FLOW_READY {"port": 51234}``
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
import time

READY_PREFIX = "FLOW_READY"
#: What uvicorn's own command line exits with when start-up fails.
STARTUP_FAILURE = 3
#: How long a chosen port may stay held by the connections of a server that was
#: just killed. Windows releases them a moment after the process is gone.
_REBIND_SECONDS = 2.0


def _loopback_socket_family(host: str) -> socket.AddressFamily:
    """Validate a loopback host and return the matching socket family."""

    if host == "localhost":
        return socket.AF_INET
    address = ipaddress.ip_address(host)
    if not address.is_loopback:
        raise ValueError("host is not loopback")
    return socket.AF_INET6 if address.version == 6 else socket.AF_INET


def _claim_address(listener: socket.socket) -> None:
    """Have the port to ourselves, and be able to take it again after a restart.

    The option that does this differs by system. On POSIX, SO_REUSEADDR only
    skips the wait for closed connections. On Windows it lets a second program
    listen on the same port at the same time, and either of them may then get
    the window's requests, launch token included; SO_EXCLUSIVEADDRUSE refuses
    that, and needs no wait of its own.
    """

    exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
    if exclusive is not None:
        listener.setsockopt(socket.SOL_SOCKET, exclusive, 1)
    else:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)


def _bind_loopback_listener(host: str, port: int) -> socket.socket:
    """Listen on ``port``, waiting briefly for one a killed server still holds."""

    deadline = time.monotonic() + _REBIND_SECONDS
    while True:
        try:
            return _listen(host, port)
        except OSError:
            if port == 0 or time.monotonic() >= deadline:
                raise
            time.sleep(0.05)


def _listen(host: str, port: int) -> socket.socket:
    family = _loopback_socket_family(host)
    listener = socket.socket(family, socket.SOCK_STREAM)
    try:
        _claim_address(listener)
        listener.bind((host, port))
        listener.listen(2048)
    except BaseException:
        listener.close()
        raise
    return listener


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="flow-server")
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="port to bind; 0 (default) picks a free one and reports it on stdout",
    )
    parser.add_argument(
        "--host", default="127.0.0.1", help="bind address (loopback by default)"
    )
    parser.add_argument(
        "--self-check",
        action="store_true",
        help="exercise bundled packages and data, print the results, and exit",
    )
    args = parser.parse_args(argv)

    if args.self_check:
        from .selfcheck import run

        return run()

    try:
        _loopback_socket_family(args.host)
    except ValueError:
        parser.error(
            "Flow is a single-user local application and only binds to loopback"
        )

    # Validate before binding, READY, or importing services that open user data.
    try:
        from .config import load_config

        runtime_config = load_config()
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2

    generated_token: str | None = None
    if not runtime_config.auth_token and not runtime_config.allow_no_auth:
        generated_token = secrets.token_urlsafe(32)
        os.environ["FLOW_AUTH_TOKEN"] = generated_token

    # Imported here, not at module scope: it pulls in the whole app (and its
    # config/.env read), which we don't want to pay for on `--help`.
    import uvicorn

    from .desktop_control import attach_runtime_server, detach_runtime_server
    from .main import app

    # Bind before announcing readiness. Passing the bound socket into Uvicorn
    # removes both the free-port race and the false READY message on bind failure.
    listener = _bind_loopback_listener(args.host, args.port)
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
        log_config=None,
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
    # uvicorn returns normally when start-up fails (a database it cannot open):
    # exit code 0 would then report a server that never ran as a clean stop.
    return 0 if server.started else STARTUP_FAILURE


if __name__ == "__main__":
    sys.exit(main())
