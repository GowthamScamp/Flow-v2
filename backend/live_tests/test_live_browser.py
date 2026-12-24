"""A live check of Flow's browser against the real Edge (PLAN §9).

Opt in with ``CODECHAT_RUN_LIVE_BROWSER=1``. It starts Edge with a profile in
a new temporary folder (never the user's profile, never Flow's own data
folder), opens a page served from this computer on 127.0.0.1, reads it, types
into it and clicks it, and then closes only the Edge it started. A second test
downloads a file, in a window nobody sees. No network beyond the loopback, no
other window touched.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import tempfile
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

pytestmark = pytest.mark.live

_PAGE = b"""<!doctype html>
<html><head><title>Flow live page</title></head>
<body>
<h1>Flow's browser, live</h1>
<p id="out">Nobody yet.</p>
<form onsubmit="return false">
  <label>Name <input id="name" type="text"></label>
  <label>Key <input id="key" type="password"></label>
  <button type="button" onclick="document.getElementById('out').textContent =
    'Hello, ' + document.getElementById('name').value + '!'">Say hello</button>
</form>
</body></html>
"""


_DOWNLOAD_PAGE = b'<!doctype html><title>Files</title><a href="/file">Budget</a>'


class _Page(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = {"/file": b"from the page", "/files": _DOWNLOAD_PAGE}.get(
            self.path, _PAGE
        )
        self.send_response(200)
        if self.path == "/file":
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header(
                "Content-Disposition", 'attachment; filename="Budget.xlsx"'
            )
        else:
            self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture
def local_page() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Page)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def temp_profile() -> Iterator[Path]:
    folder = Path(tempfile.mkdtemp(prefix="flow-live-browser-"))
    try:
        yield folder / "profile"
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@pytest.mark.asyncio
async def test_live_edge_reads_types_and_clicks_a_local_page(
    local_page: str, temp_profile: Path
) -> None:
    if os.environ.get("CODECHAT_RUN_LIVE_BROWSER") != "1":
        pytest.skip("set CODECHAT_RUN_LIVE_BROWSER=1 to start a real Edge")
    from app.browser.edge import EdgeBrowser
    from app.browser.errors import BrowserNotFoundError, PasswordFieldError
    from app.browser.launcher import find_browser

    try:
        find_browser()
    except BrowserNotFoundError as exc:
        pytest.skip(str(exc))

    browser = EdgeBrowser(profile_dir=temp_profile, allowed_origins=(local_page,))
    try:
        snap = await browser.open(local_page + "/")
        pid = browser.pid
        assert pid is not None and browser.running
        assert snap.title == "Flow live page"
        by_name = {node.name: node for node in snap.nodes}
        assert by_name["Name"].role == "textbox"
        assert by_name["Key"].is_password
        assert "Nobody yet." in snap.text_excerpt

        with pytest.raises(PasswordFieldError):
            await browser.act(by_name["Key"].ref, "type", text="secret")
        await browser.act(by_name["Name"].ref, "type", text="Flow")
        clicked = await browser.act(by_name["Say hello"].ref, "click")
        assert clicked.ok
        after = await browser.snapshot(screenshot=True)
        assert "Hello, Flow!" in after.text_excerpt
        assert after.screenshot_png is not None
        assert after.screenshot_png[:8] == b"\x89PNG\r\n\x1a\n"
    finally:
        await browser.aclose()

    assert not browser.running


@pytest.mark.asyncio
async def test_live_edge_never_replaces_a_file_with_a_download(
    local_page: str, temp_profile: Path
) -> None:
    if os.environ.get("CODECHAT_RUN_LIVE_BROWSER") != "1":
        pytest.skip("set CODECHAT_RUN_LIVE_BROWSER=1 to start a real Edge")
    from app.browser.edge import EdgeBrowser
    from app.browser.launcher import launch

    folder = temp_profile.parent / "granted"
    folder.mkdir()
    (folder / "Budget.xlsx").write_bytes(b"the user's own")
    browser = EdgeBrowser(
        profile_dir=temp_profile,
        start=lambda: launch(temp_profile, extra_args=("--headless=new",)),
        allowed_origins=(local_page,),
    )
    try:
        snap = await browser.open(local_page + "/files", downloads_to=str(folder))
        link = next(node.ref for node in snap.nodes if node.role == "link")
        for number in (1, 2):
            await browser.act(link, "click", downloads_to=str(folder))
            saved = folder / f"Budget ({number}).xlsx"
            for _ in range(100):
                if saved.exists() and saved.stat().st_size:
                    break
                await asyncio.sleep(0.1)
            assert saved.read_bytes() == b"from the page"
    finally:
        await browser.aclose()

    assert (folder / "Budget.xlsx").read_bytes() == b"the user's own"
    assert len(os.listdir(folder)) == 3
    assert not browser.running
