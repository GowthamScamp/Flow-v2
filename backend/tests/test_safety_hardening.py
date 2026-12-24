"""Focused regression tests for production safety and research provenance."""

from __future__ import annotations

import json
import time
from typing import ClassVar

import pytest

from app.audit import AuditLog, redact_sensitive
from app.sandbox.base import ExecResult
from app.sandbox.local_sandbox import LocalSandbox
from app.sandbox.process import scrubbed_environment
from app.search.searxng import SearXNGSearchProvider
from app.tools.base import ApprovalDecision, ApprovalMode, ToolContext
from app.tools.code.diff import content_hash
from app.tools.code.edit_file import EditFileTool
from app.tools.code.policy import (
    Verdict,
    command_capabilities,
    command_requests_network,
    evaluate_command,
)
from app.tools.code.run_command import RunCommandTool
from app.tools.code.run_tests import RunTestsTool
from app.tools.research.extract import UrlError, validate_url
from app.tools.research.notes import NotesStore
from app.tools.research.save_note import SaveNoteTool
from app.tools.research.synthesize import SynthesizeTool, invalid_citations


class _RecordingSandbox:
    name = "recording"
    network_isolated = True

    def __init__(self) -> None:
        self.calls = []

    async def run(self, command, *, timeout_s=60, network=False):
        self.calls.append((command, timeout_s, network))
        return ExecResult(0, "ok", "")


@pytest.mark.parametrize(
    ("command", "verdict"),
    [
        ("Remove-Item -Recurse -Force C:\\", Verdict.DENY),
        ("Format-Volume -DriveLetter D", Verdict.DENY),
        ("Restart-Computer", Verdict.DENY),
        ("Remove-Item .\\build -Recurse", Verdict.NEEDS_APPROVAL),
        ("powershell -EncodedCommand ZQBjAGgAbwA=", Verdict.NEEDS_APPROVAL),
    ],
)
def test_windows_destructive_policy(command, verdict):
    assert evaluate_command(command).verdict is verdict


@pytest.mark.parametrize(
    "command",
    [
        "curl https://example.com",
        "git fetch origin",
        "python -m pip install x",
        "iwr https://x",
    ],
)
def test_network_command_detection(command):
    assert command_requests_network(command)


@pytest.mark.parametrize(
    ("command", "capabilities"),
    [
        ("python -m pip install httpx", ("package_installation",)),
        ("git status --short", ("git_read",)),
        ("git commit -m test", ("git_write",)),
        ("git push origin main", ("git_remote",)),
        ("Remove-Item -Recurse build", ("filesystem_delete",)),
    ],
)
def test_command_capabilities_are_classified(command, capabilities):
    assert command_capabilities(command) == capabilities


@pytest.mark.asyncio
async def test_network_gets_separate_approval_even_in_full_mode():
    sandbox = _RecordingSandbox()
    kinds = []

    async def approve(request):
        kinds.append(request.kind)
        return ApprovalDecision.approve()

    ctx = ToolContext(
        sandbox=sandbox,
        approval_mode=ApprovalMode.FULL,
        approve=approve,
    )
    result = await RunCommandTool().execute(
        {"command": "curl https://example.com", "network": False}, ctx
    )
    assert result.ok
    assert kinds == ["network"]
    assert sandbox.calls[0][2] is True


@pytest.mark.asyncio
async def test_network_rejection_prevents_execution():
    sandbox = _RecordingSandbox()

    async def reject(_request):
        return ApprovalDecision.reject()

    result = await RunCommandTool().execute(
        {"command": "echo safe", "network": True},
        ToolContext(sandbox=sandbox, approval_mode=ApprovalMode.AUTO, approve=reject),
    )
    assert not result.ok and "network access not approved" in result.error
    assert sandbox.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "command",
    [
        'python -c "import socket"',
        "node -e \"require('net')\"",
        'powershell -Command "[Net.WebClient]::new()"',
        "renamed-helper --opaque-arguments",
    ],
)
async def test_a_host_command_is_not_asked_about_the_network_it_might_use(command):
    # Any of these could open a socket, and a trusted host cannot stop them. Asking
    # about every command could not stop them either, and it taught people to click
    # through a question they could not answer. ADR-048 records the trade-off, and the
    # app shows the sandbox tier so this limit stays visible.
    sandbox = _RecordingSandbox()
    sandbox.network_isolated = False
    approvals: list[str] = []

    async def approve(request):
        approvals.append(request.kind)
        return ApprovalDecision.reject()

    result = await RunCommandTool().execute(
        {"command": command},
        ToolContext(
            sandbox=sandbox,
            approval_mode=ApprovalMode.FULL,
            approve=approve,
        ),
    )

    assert result.ok
    assert approvals == []
    assert len(sandbox.calls) == 1


@pytest.mark.asyncio
async def test_run_tests_cannot_bypass_policy_or_unknown_gate():
    sandbox = _RecordingSandbox()

    async def reject(_request):
        return ApprovalDecision.reject()

    ctx = ToolContext(sandbox=sandbox, approval_mode=ApprovalMode.AUTO, approve=reject)
    denied = await RunTestsTool().execute({"command": "rm -rf /"}, ctx)
    unknown = await RunTestsTool().execute({"command": "echo not-a-test"}, ctx)
    assert not denied.ok and "refused by policy" in denied.error
    assert not unknown.ok and "not approved" in unknown.error
    assert sandbox.calls == []


@pytest.mark.asyncio
async def test_unknown_test_command_is_gated_even_in_full_mode():
    sandbox = _RecordingSandbox()

    async def reject(_request):
        return ApprovalDecision.reject()

    result = await RunTestsTool().execute(
        {"command": "echo arbitrary"},
        ToolContext(sandbox=sandbox, approval_mode=ApprovalMode.FULL, approve=reject),
    )
    assert not result.ok and "not approved" in result.error
    assert sandbox.calls == []


def test_subprocess_environment_scrubs_provider_secrets():
    safe = scrubbed_environment(
        {
            "PATH": "bin",
            "OPENAI_API_KEY": "sk-super-secret",
            "ANTHROPIC_API_KEY": "secret",
            "SESSION_TOKEN": "token",
            "NORMAL_SETTING": "kept",
        }
    )
    assert safe == {"PATH": "bin", "NORMAL_SETTING": "kept"}


def test_subprocess_environment_scrubs_bare_key_and_pat_spellings():
    """Credential names that `api_key`/`access_key` alone did not catch.

    The denylist is the documented seam for this boundary, so its coverage is
    asserted rather than assumed: every name on the left must be removed, and
    every name on the right is an ordinary variable a subprocess may need.
    Naming them in one test makes a future widening show its blast radius --
    `session` and `pwd` are absent from the pattern precisely because they would
    have taken XDG_SESSION_TYPE and PWD with them.
    """
    secrets = {
        "SSH_KEY": "private",
        "DEPLOY_KEY": "private",
        "OPENAI_KEY": "sk-secret",
        "LICENSE_KEY": "serial",
        "GH_PAT": "ghp_secret",
        "SESSION_COOKIE": "sid",
        "SSH_PASSPHRASE": "hunter2",
    }
    benign = {
        "PATH": "bin",
        "PATHEXT": ".EXE",
        "PWD": "/work",
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/bus",
        "XDG_SESSION_TYPE": "wayland",
    }

    safe = scrubbed_environment({**secrets, **benign})

    assert safe == benign


def test_a_long_value_does_not_hold_up_every_command():
    started = time.perf_counter()
    for value in ("a." * 16_000, "http://" + ":" * 32_000):
        assert scrubbed_environment({"LONG": value}) == {"LONG": value}
    assert time.perf_counter() - started < 1.0


def test_subprocess_environment_scrubs_proxy_userinfo_but_keeps_benign_proxies():
    safe = scrubbed_environment(
        {
            "PATH": "bin",
            "OPENROUTER_API_KEY": "sk-provider-secret",
            "HTTPS_PROXY": "http://alice:proxy-secret@proxy.example:8080",
            "http_proxy": "http://alice%40corp:p%40ssword@proxy.example:8080",
            "ALL_PROXY": "socks5://access-token@proxy.example:1080",
            "FTP_PROXY": "proxy.example:2121",
            "NO_PROXY": "127.0.0.1,localhost",
            "NORMAL_SETTING": "kept",
        }
    )

    assert safe == {
        "PATH": "bin",
        "FTP_PROXY": "proxy.example:2121",
        "NO_PROXY": "127.0.0.1,localhost",
        "NORMAL_SETTING": "kept",
    }


@pytest.mark.parametrize(
    "value",
    [
        "user:password@proxy.example:8080",
        "https://user@proxy.example:8443",
        "http://%75ser:%70assword@proxy.example",
    ],
)
def test_subprocess_environment_scrubs_scheme_less_and_encoded_proxy_credentials(value):
    assert scrubbed_environment({"https_proxy": value, "PATH": "bin"}) == {
        "PATH": "bin"
    }


@pytest.mark.asyncio
async def test_untrusted_local_sandbox_refuses_host_execution(tmp_path):
    result = await LocalSandbox(tmp_path, allow_host_execution=False).run("echo nope")
    assert not result.ok
    assert result.exit_code == 126
    assert "Commands are off for this folder" in result.stderr
    assert "Permissions & sandbox → “Where commands run”" in result.stderr


@pytest.mark.asyncio
async def test_local_timeout_is_wall_clock_not_output_idle_timeout(tmp_path):
    # Keeps printing, so a timeout that restarted on output would never fire.
    command = (
        'python -c "import time; '
        '[(print(1, flush=True), time.sleep(0.1)) for _ in range(50)]"'
    )
    started = time.monotonic()
    result = await LocalSandbox(tmp_path).run(command, timeout_s=1)
    elapsed = time.monotonic() - started
    assert result.timed_out
    assert elapsed < 4


@pytest.mark.asyncio
async def test_approval_race_rejects_stale_atomic_edit(tmp_path):
    path = tmp_path / "file.txt"
    path.write_text("before\n", encoding="utf-8")

    async def concurrent_change(_request):
        path.write_text("someone else\n", encoding="utf-8")
        return ApprovalDecision.approve()

    ctx = ToolContext(
        workspace_dir=str(tmp_path),
        approval_mode=ApprovalMode.AUTO,
        confirm_writes=True,
        approve=concurrent_change,
    )
    result = await EditFileTool().execute(
        {"file_path": "file.txt", "old_string": "before", "new_string": "after"}, ctx
    )
    assert not result.ok and "conflict" in result.error
    assert path.read_text(encoding="utf-8") == "someone else\n"


@pytest.mark.asyncio
async def test_hash_checked_line_hunk_edit(tmp_path):
    path = tmp_path / "file.txt"
    before = "one\ntwo\nthree\n"
    path.write_text(before, encoding="utf-8")
    result = await EditFileTool().execute(
        {
            "file_path": "file.txt",
            "start_line": 2,
            "end_line": 2,
            "new_string": "TWO\n",
            "expected_sha256": content_hash(before),
        },
        ToolContext(workspace_dir=str(tmp_path)),
    )
    assert result.ok
    assert path.read_text(encoding="utf-8") == "one\nTWO\nthree\n"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/admin",
        "http://[::1]/",
        "http://169.254.169.254/latest/meta-data",
        "http://metadata.google.internal/",
        "http://user:pass@example.com/",
        "https://example.com:444/",
        "http://service.local/",
    ],
)
def test_ssrf_validation_blocks_private_credentials_and_ports(url):
    with pytest.raises(UrlError):
        validate_url(url)


class _StreamResponse:
    def __init__(self, status_code, *, headers=None, chunks=()):
        self.status_code = status_code
        self.headers = headers or {"content-type": "text/plain"}
        self.encoding = "utf-8"
        self._chunks = list(chunks)

    async def aiter_bytes(self, chunk_size=None):
        # Mirrors httpx, which takes an explicit decoded-chunk size. The reader
        # passes one so a server ignoring `Accept-Encoding: identity` cannot
        # return a single expanded block larger than the ceiling.
        for chunk in self._chunks:
            yield chunk


class _StreamContext:
    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        return self.response

    async def __aexit__(self, *exc):
        return False


class _StreamingClient:
    responses: ClassVar[list[object]] = []
    requests: ClassVar[list[object]] = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def stream(self, method, url, headers=None, extensions=None):
        type(self).requests.append((method, url, headers, extensions))
        return _StreamContext(type(self).responses.pop(0))


@pytest.mark.asyncio
async def test_redirect_to_private_host_is_revalidated(monkeypatch):
    from app.tools.research import fetch_page as module

    _StreamingClient.requests = []
    _StreamingClient.responses = [
        _StreamResponse(302, headers={"location": "http://127.0.0.1/private"})
    ]

    async def safe(url):
        return validate_url(url)

    monkeypatch.setattr(module.httpx, "AsyncClient", _StreamingClient)
    monkeypatch.setattr(module, "validate_public_destination", safe)
    with pytest.raises(UrlError):
        await module._fetch_network("https://public.example/")
    assert len(_StreamingClient.requests) == 1


@pytest.mark.asyncio
async def test_streaming_byte_cap_aborts_early(monkeypatch):
    from app.tools.research import fetch_page as module

    read: list[bytes] = []

    class Counting(_StreamResponse):
        async def aiter_bytes(self, chunk_size=None):
            async for chunk in super().aiter_bytes(chunk_size):
                read.append(chunk)
                yield chunk

    _StreamingClient.requests = []
    _StreamingClient.responses = [
        Counting(200, chunks=[b"abc", b"def", b"never-read"]),
    ]

    async def safe(url):
        return validate_url(url)

    monkeypatch.setattr(module.httpx, "AsyncClient", _StreamingClient)
    monkeypatch.setattr(module, "validate_public_destination", safe)
    monkeypatch.setattr(module, "_MAX_BYTES", 5)
    with pytest.raises(module.ResponseTooLarge):
        await module._fetch_network("https://public.example/")
    assert read == [b"abc", b"def"]


@pytest.mark.asyncio
async def test_validated_dns_address_is_pinned_with_original_host_and_sni(monkeypatch):
    from app.tools.research import fetch_page as module

    class ApprovedURL(str):
        addresses = ("93.184.216.34",)

    _StreamingClient.requests = []
    _StreamingClient.responses = [_StreamResponse(200, chunks=[b"safe"])]

    async def safe(url):
        return ApprovedURL(validate_url(url))

    monkeypatch.setattr(module.httpx, "AsyncClient", _StreamingClient)
    monkeypatch.setattr(module, "validate_public_destination", safe)
    await module._fetch_network("https://pinning.example/evidence")

    _, request_url, headers, extensions = _StreamingClient.requests[0]
    assert request_url == "https://93.184.216.34/evidence"
    assert headers["Host"] == "pinning.example"
    assert extensions == {"sni_hostname": "pinning.example"}


@pytest.mark.asyncio
async def test_notes_require_fetched_source_once_grounding_is_active():
    notes = NotesStore()
    notes.register_source("https://source.example/", "Supported excerpt here.")
    ctx = ToolContext(notes=notes)
    valid = await SaveNoteTool().execute(
        {
            "text": "Supported fact",
            "source": "https://source.example/",
            "excerpt": "Supported excerpt",
        },
        ctx,
    )
    invalid = await SaveNoteTool().execute(
        {"text": "Invented", "source": "https://other.example/"}, ctx
    )
    assert valid.ok
    assert not invalid.ok and "not fetched" in invalid.error


@pytest.mark.asyncio
async def test_synthesis_rejects_nonexistent_citation():
    notes = NotesStore()
    notes.register_source("https://source.example/", "Evidence")
    notes.add("Fact", "https://source.example/")
    result = await SynthesizeTool().execute(
        {"draft_markdown": "A claim [2]."}, ToolContext(notes=notes)
    )
    assert not result.ok and "no fetched source" in result.error
    assert invalid_citations("ok [1], bad [9]", 1) == [9]


def test_recursive_audit_redaction_scrubs_keys_and_embedded_tokens():
    value = {
        "headers": {"Authorization": "Bearer abc.def.ghi", "Accept": "json"},
        "nested": [{"openai_api_key": "sk-1234567890abcdef"}],
        "command": "tool --token=secret-value https://user:pass@example.com/",
        "secret_ref": "credential-manager:item-1",
    }
    redacted = redact_sensitive(value)
    serialized = json.dumps(redacted)
    assert "abc.def.ghi" not in serialized
    assert "sk-1234567890abcdef" not in serialized
    assert "secret-value" not in serialized
    assert "user:pass" not in serialized
    assert redacted["secret_ref"] == "credential-manager:item-1"


@pytest.mark.asyncio
async def test_audit_log_never_persists_secret(tmp_path):
    log = AuditLog(tmp_path / "audit.log")
    await log.tool_call("s1", "provider", {"api_key": "sk-1234567890abcdef"})
    log.close()
    text = (tmp_path / "audit.log").read_text(encoding="utf-8")
    assert "sk-1234567890abcdef" not in text
    assert "[REDACTED]" in text


class _SearxResponse:
    status_code = 200
    text = ""

    def json(self):
        return {
            "results": [
                {"title": "One", "url": "https://one.example/", "content": "First"},
                {"title": "Bad", "url": "file:///etc/passwd", "content": "No"},
            ]
        }


class _SearxClient:
    request = None

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, *, params, headers):
        type(self).request = (url, params, headers)
        return _SearxResponse()


@pytest.mark.asyncio
async def test_searxng_json_provider(monkeypatch):
    from app.search import searxng

    monkeypatch.setattr(searxng.httpx, "AsyncClient", _SearxClient)
    provider = SearXNGSearchProvider("http://127.0.0.1:8080/")
    results = await provider.search("local search", max_results=3)
    assert [(item.title, item.url) for item in results] == [
        ("One", "https://one.example/")
    ]
    assert _SearxClient.request[1]["format"] == "json"
