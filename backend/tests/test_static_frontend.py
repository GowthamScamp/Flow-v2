"""
Serving the built frontend from the API server — what makes the desktop app
work, and the one change that could silently break every API route.

The SPA catch-all (`/{full_path:path}`) matches *everything*. FastAPI resolves
routes in registration order, so it only works because it's mounted last. If it
ever moves above the API routes, `/health` and `/api/v1/*` start returning HTML
and the whole app fails in a confusing way — these tests fail loudly instead.
"""

from __future__ import annotations

import warnings

import pytest

warnings.filterwarnings("ignore", category=DeprecationWarning)

from starlette.testclient import TestClient  # noqa: E402

from app.main import app, frontend_is_bundled  # noqa: E402

# The frontend only exists after `npm run build`; skip rather than fail on a
# checkout that hasn't built it.
needs_frontend = pytest.mark.skipif(
    not frontend_is_bundled(),
    reason="frontend not built (run: npm --prefix frontend run build)",
)


@needs_frontend
def test_api_routes_win_over_the_spa_catch_all():
    """The regression that matters: API routes must not be shadowed."""
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok", (
        "/health must return JSON, not the SPA shell"
    )

    sessions = client.get("/api/v1/sessions")
    assert sessions.status_code == 200
    assert "sessions" in sessions.json()

    audit = client.get("/api/v1/audit")
    assert audit.status_code == 200
    assert "entries" in audit.json()


@needs_frontend
def test_root_serves_the_app_shell():
    res = TestClient(app).get("/")
    assert res.status_code == 200
    assert "<!doctype html>" in res.text.lower()
    assert '<div id="root">' in res.text


@needs_frontend
def test_unknown_path_falls_back_to_the_shell():
    """A single-page app has no server-side routes: anything unmatched is the
    shell, and React decides what to render."""
    res = TestClient(app).get("/some/client/route")
    assert res.status_code == 200
    assert "<!doctype html>" in res.text.lower()


@needs_frontend
def test_unknown_api_path_is_a_json_404_not_the_shell():
    """A path under an API prefix that matched no route does not exist.

    Serving the shell there answers 200 with HTML. The frontend's `api()` helper
    then parses the body as JSON, gets nothing, sees a 2xx, and returns `null`
    to its caller instead of raising — so a mistyped or removed endpoint fails
    silently at the call site rather than loudly here.
    """
    client = TestClient(app)

    for path in ("/api/v1/does-not-exist", "/api/nope", "/health/sub", "/ws/nope"):
        res = client.get(path)
        assert res.status_code == 404, path
        assert res.json()["detail"]["code"] == "not_found", path
        assert "<!doctype html>" not in res.text.lower(), path


@needs_frontend
@pytest.mark.parametrize(
    "path",
    [
        # Encoded, or the client folds the dots away and never sends them.
        "/..%2Fpackage.json",
        "/%2e%2e%2Fpackage.json",
        "/assets%2F..%2F..%2Fpackage.json",
        "/..%5Cpackage.json",
        "/assets/..%2F..%2Fpackage.json",
    ],
)
def test_path_traversal_cannot_escape_the_bundle(path):
    """The catch-all takes a user-controlled path; walking out of the frontend
    directory must be impossible."""
    from app.main import _FRONTEND

    outside = _FRONTEND.parent / "package.json"
    if not outside.is_file():
        pytest.skip("the served page has no package.json beside it here")

    res = TestClient(app).get(path)

    # The shell, or no such asset: never the file one level up.
    assert '"dependencies"' not in res.text
    if res.status_code != 404:
        assert res.status_code == 200
        assert "<!doctype html>" in res.text.lower()


@needs_frontend
@pytest.mark.parametrize(
    "path",
    [
        "/%5C%5Chost%5Cshare%5Cx",
        "/%2F%2Fhost%2Fshare%2Fx",
        "/%5C%5C%3F%5CUNC%5Chost%5Cshare%5Cx",
        "/%5Cwindows%5Cwin.ini",
        "/C:%5Cwindows%5Cwin.ini",
        "/c:win.ini",
        "/index.html::$DATA",
    ],
)
def test_a_path_to_another_place_never_reaches_the_file_system(path, monkeypatch):
    r"""Asking Windows about `\\host\share` signs the user in to that host, and any
    web page can make a browser ask for this address."""
    from pathlib import Path

    from app import main

    asked: list[str] = []
    resolve = Path.resolve

    def watched(self: Path, strict: bool = False) -> Path:
        asked.append(str(self))
        return resolve(self, strict)

    monkeypatch.setattr(Path, "resolve", watched)
    response = TestClient(app).get(path)

    assert asked == []
    assert main._FRONTEND is not None
    assert response.status_code == 200
    assert "<!doctype html>" in response.text.lower()


@needs_frontend
def test_a_file_of_the_bundle_is_still_served():
    from app.main import _FRONTEND

    name = next(
        (
            item.name
            for item in _FRONTEND.iterdir()
            if item.is_file() and item.suffix in {".svg", ".png", ".ico", ".js"}
        ),
        None,
    )
    if name is None:
        pytest.skip("this bundle has no file beside its page")
    response = TestClient(app).get(f"/{name}")
    assert response.content == (_FRONTEND / name).read_bytes()


@needs_frontend
def test_app_shell_carries_a_restrictive_csp():
    """The shell renders model-authored Markdown, so it ships a policy that
    denies the page any egress route even if injection ever became possible."""
    res = TestClient(app).get("/")
    policy = res.headers["content-security-policy"]

    assert "default-src 'self'" in policy
    # Script must never gain the inline/eval escape hatch that style has.
    assert "script-src 'self'" in policy
    assert "'unsafe-inline'" not in policy.split("script-src")[1].split(";")[0]
    assert "'unsafe-eval'" not in policy
    # No exfiltration target, no framing, no form post off-origin.
    assert "connect-src 'self'" in policy
    assert "frame-ancestors 'none'" in policy
    assert "form-action 'none'" in policy
    assert res.headers["x-content-type-options"] == "nosniff"


@needs_frontend
def test_inline_theme_script_is_allowed_by_hash_not_by_unsafe_inline():
    """The shell has one inline script (the pre-paint theme setter). It is
    admitted by sha256 hash, computed from the file at startup, so `script-src`
    never gains the 'unsafe-inline' escape hatch and a stale hardcoded hash can
    never break boot."""
    import base64
    import hashlib
    import re

    from app.main import _FRONTEND

    html = (_FRONTEND / "index.html").read_text(encoding="utf-8")
    inline = [
        match.group(2)
        for match in re.finditer(
            r"<script\b([^>]*)>(.*?)</script\s*>", html, re.DOTALL | re.IGNORECASE
        )
        if not re.search(r"\bsrc\s*=", match.group(1), re.IGNORECASE)
        and match.group(2).strip()
    ]
    assert inline, "expected the pre-paint theme script to still be inline"

    policy = TestClient(app).get("/").headers["content-security-policy"]
    for body in inline:
        digest = base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode(
            "ascii"
        )
        assert f"'sha256-{digest}'" in policy


@needs_frontend
def test_shell_csp_permits_the_same_origin_websocket():
    """`connect-src 'self'` must be the only connect source: per CSP3 scheme
    matching, an http(s) origin's 'self' also authorises ws(s) to that same
    origin, which is how the chat socket connects. A stray `ws:` or wildcard
    here would widen egress to arbitrary hosts."""
    policy = TestClient(app).get("/").headers["content-security-policy"]
    connect = policy.split("connect-src")[1].split(";")[0].strip()

    assert connect == "'self'"
    assert "*" not in connect


def test_health_reports_adapters_regardless_of_frontend():
    """The API is fully usable with no frontend built (the CLI/server-only case)."""
    body = TestClient(app).get("/health").json()
    assert body["status"] == "ok"
    assert body["version"] == app.version
    assert set(body["adapters"]) == {"llm", "search", "memory"}
