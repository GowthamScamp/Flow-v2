"""What Flow's browser opens: public http and https pages, nothing else."""

from __future__ import annotations

import pytest

from app.browser.errors import BlockedUrlError, NavigationError
from app.browser.urls import check_url, check_url_syntax, host_of


async def _public(host: str) -> list[str]:
    return {"example.com": ["93.184.215.14"], "intranet.example": ["10.1.2.3"]}.get(
        host, []
    )


@pytest.mark.parametrize(
    "url",
    [
        "file:///C:/Users/me/secrets.txt",
        "chrome://settings",
        "edge://settings/passwords",
        "data:text/html,<script>alert(1)</script>",
        "javascript:alert(1)",
        "about:blank",
        "view-source:https://example.com",
        "ftp://example.com/file",
        "http://localhost:8000/",
        "http://app.localhost/",
        "http://printer.local/",
        "http://127.0.0.1/",
        "http://127.1/",
        "http://2130706433/",
        "http://0x7f.0.0.1/",
        "http://0177.0.0.1/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://10.0.0.1/admin",
        "http://192.168.1.1/",
        "http://172.16.0.5/",
        "http://169.254.169.254/latest/meta-data/",
        "http://100.64.0.1/",
        "http://0.0.0.0/",
        "http://224.0.0.251/",
        "http://[ff02::1]/",
        "http://[2002:7f00:1::]/",
        # 10.0.0.1 and this computer, inside IPv6 addresses.
        "http://[64:ff9b::a00:1]/",
        "http://[64:ff9b::127.0.0.1]/",
        "http://[64:ff9b:1::a00:1]/",
        "http://[2001:0:4136:e378:8000:63bf:f5ff:fffe]/",
        "http://[::10.0.0.1]/",
        "http://[::ffff:0:10.0.0.1]/",
        # IPv6's old private range, and ranges the public internet does not route.
        "http://[fec0::1]/",
        "http://[64:ff9b:1::808:808]/",
        "http://[2002:808:808::1]/",
        "http://[2001:0:4136:e378:8000:63bf:f7f7:f7f7]/",
        "http://localhost./",
        pytest.param("https://example.com/" + "a" * 9_000, id="too long"),
        "http://metadata.google.internal/",
        "https://user:pass@example.com/",
        "",
    ],
)
def test_these_are_refused(url: str) -> None:
    with pytest.raises(BlockedUrlError):
        check_url_syntax(url)


def test_a_public_page_is_opened_as_written() -> None:
    url = "https://Example.com/a/b?q=1#part"
    assert check_url_syntax(url) == "https://example.com/a/b?q=1#part"
    assert check_url_syntax("http://example.com") == "http://example.com/"
    assert check_url_syntax("https://93.184.215.14:8443/x") == (
        "https://93.184.215.14:8443/x"
    )


@pytest.mark.asyncio
async def test_a_name_that_leads_to_a_private_address_is_refused() -> None:
    assert await check_url("https://example.com/", resolver=_public) == (
        "https://example.com/"
    )
    with pytest.raises(BlockedUrlError, match=r"10\.1\.2\.3"):
        await check_url("https://intranet.example/", resolver=_public)


@pytest.mark.asyncio
async def test_a_name_that_does_not_resolve_is_a_navigation_error() -> None:
    with pytest.raises(NavigationError, match="Could not find"):
        await check_url("https://nowhere.example/", resolver=_public)


@pytest.mark.asyncio
async def test_an_allowed_origin_is_the_only_way_to_a_local_page() -> None:
    allowed = {"http://127.0.0.1:8765"}
    url = "http://127.0.0.1:8765/form.html"
    assert await check_url(url, resolver=_public, allowed_origins=allowed) == url
    with pytest.raises(BlockedUrlError):
        await check_url("http://127.0.0.1:9999/", allowed_origins=allowed)


def test_host_of() -> None:
    assert host_of("https://WWW.Example.com./x") == "www.example.com"
    assert host_of("not a url") == ""


@pytest.mark.parametrize(
    "url",
    [
        "http://[64:ff9b::808:808]/",
        "http://[2606:4700:4700::1111]/",
        "http://[::ffff:8.8.8.8]/",
    ],
)
def test_a_public_ipv6_address_is_opened(url: str) -> None:
    # The first is 8.8.8.8 as a network with no IPv4 of its own reaches it.
    assert check_url_syntax(url) == url


@pytest.mark.asyncio
async def test_a_name_that_leads_inside_through_nat64_is_refused() -> None:
    async def resolver(host: str) -> list[str]:
        return ["64:ff9b::c0a8:101"]

    with pytest.raises(BlockedUrlError, match="not a public address"):
        await check_url("https://example.com/", resolver=resolver)
