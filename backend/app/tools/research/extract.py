"""URL safety and dependency-free readable HTML extraction."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit

import trafilatura

# Its per-page "discarding data" notices are routine for short pages and
# would fill the log on every research run.
logging.getLogger("trafilatura").setLevel(logging.ERROR)


class UrlError(Exception):
    pass


class _ValidatedPublicURL(str):
    """Normalized URL carrying the public addresses approved for connection.

    A string subtype preserves the existing helper contract for callers/tests,
    while allowing the network fetcher to connect to one of these exact IPs
    instead of asking DNS a second time after validation (a rebinding window).
    """

    addresses: tuple[str, ...]

    def __new__(cls, value: str, addresses: list[str]) -> _ValidatedPublicURL:
        instance = super().__new__(cls, value)
        instance.addresses = tuple(addresses)
        return instance


_SAFE_PORTS = {80, 443}
_BLOCKED_HOSTS = {
    "localhost",
    "localhost.localdomain",
    "metadata",
    "metadata.google.internal",
    "instance-data",
    "instance-data.ec2.internal",
}


def _assert_public_ip(value: str) -> None:
    try:
        address = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError as exc:
        raise UrlError(f"URL resolved to an invalid IP address: {value}") from exc
    # Here, not at the top: this module is read when Flow starts, the browser's
    # package only when it is used (tests/test_light_startup.py).
    from ...browser.urls import is_public

    if not is_public(address):
        raise UrlError(f"URL targets a non-public address ({address}) and was blocked.")


def validate_url(url: str) -> str:
    """Validate and normalize an HTTP(S) URL without performing DNS."""
    raw = url.strip()
    if len(raw) > 4096:
        raise UrlError("URL is too long.")
    parsed = urlsplit(raw)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise UrlError(
            f"only http/https URLs are "
            f"allowed (got scheme '{parsed.scheme or 'none'}')."
        )
    try:
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise UrlError(f"invalid URL authority: {exc}") from exc
    if not host:
        raise UrlError("URL has no host.")
    if parsed.username is not None or parsed.password is not None:
        raise UrlError("URLs containing credentials are not allowed.")
    host = host.rstrip(".").lower()
    if host in _BLOCKED_HOSTS or host.endswith(".localhost") or host.endswith(".local"):
        raise UrlError(f"URL host '{host}' is local/private and was blocked.")
    if port is not None and port not in _SAFE_PORTS:
        raise UrlError(
            f"URL port {port} is not allowed; only ports 80 and 443 are permitted."
        )
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        logging.getLogger(__name__).debug(
            "Handled failure in validate_url", exc_info=True
        )
    else:
        _assert_public_ip(host)

    # Fragments are client-side only and should not create duplicate fetch/cache
    # identities. Lower-case scheme/host while preserving path/query bytes.
    default_port = (parsed.scheme.lower() == "http" and port == 80) or (
        parsed.scheme.lower() == "https" and port == 443
    )
    host_display = f"[{host}]" if ":" in host else host
    netloc = host_display if port is None or default_port else f"{host_display}:{port}"
    return urlunsplit(
        (parsed.scheme.lower(), netloc, parsed.path or "/", parsed.query, "")
    )


async def validate_public_destination(url: str) -> str:
    """Validate URL syntax and return the exact public DNS answers to contact."""
    normalized = validate_url(url)
    parsed = urlsplit(normalized)
    assert parsed.hostname is not None
    try:
        ipaddress.ip_address(parsed.hostname.split("%", 1)[0])
        addresses = [parsed.hostname]
    except ValueError:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(
                parsed.hostname,
                port,
                type=socket.SOCK_STREAM,
            )
        except socket.gaierror as exc:
            raise UrlError(
                f"could not resolve URL host '{parsed.hostname}': {exc}"
            ) from exc
        addresses = sorted({str(info[4][0]) for info in infos})
        if not addresses:
            # `from None`: the ValueError above only meant "not an IP literal",
            # and chaining it would suggest it caused this failure.
            raise UrlError(
                f"URL host '{parsed.hostname}' resolved to no addresses."
            ) from None
    for address in addresses:
        _assert_public_ip(address)
    return _ValidatedPublicURL(normalized, addresses)


_SKIP_SUBTREES = {
    "script",
    "style",
    "noscript",
    "head",
    "nav",
    "footer",
    "aside",
    "svg",
    "template",
}
_BLOCKS = {
    "p",
    "div",
    "section",
    "article",
    "br",
    "li",
    "tr",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "header",
    "blockquote",
    "pre",
}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0
        self.title: str | None = None
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        if tag in _SKIP_SUBTREES:
            self._skip_depth += 1
        if tag == "title":
            self._in_title = True
        if tag in _BLOCKS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_SUBTREES and self._skip_depth > 0:
            self._skip_depth -= 1
        if tag == "title":
            self._in_title = False
        if tag in _BLOCKS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title and self.title is None:
            self.title = data.strip() or None
        if self._skip_depth == 0:
            self._parts.append(data)

    def text(self) -> str:
        lines = [" ".join(line.split()) for line in "".join(self._parts).splitlines()]
        out: list[str] = []
        blank = False
        for line in lines:
            if line:
                out.append(line)
                blank = False
            elif not blank:
                out.append("")
                blank = True
        return "\n".join(out).strip()


def html_to_text(html: str) -> tuple[str, str | None]:
    parser = _TextExtractor()
    parser.feed(html)
    return parser.text(), parser.title


@dataclass(frozen=True)
class Readable:
    """A page's main content and what it says about itself."""

    text: str
    title: str | None
    publisher: str | None = None
    author: str | None = None
    published_at: str | None = None


#: Below this, trafilatura has probably judged a short page to be boilerplate;
#: the plain extractor is then the better reading.
_MIN_MAIN_CONTENT_CHARS = 200


def extract_readable(html: str, url: str | None = None) -> Readable:
    """Main content as Markdown (headings and tables kept), plus metadata.

    trafilatura drops navigation, footers and cookie banners and keeps
    headings, which the excerpt check needs (B-032). Short pages it treats as
    boilerplate fall back to the plain extractor so nothing readable is lost.
    """

    plain, plain_title = html_to_text(html)
    try:
        main = trafilatura.extract(
            html,
            url=url,
            output_format="markdown",
            include_tables=True,
            include_formatting=True,
            include_links=False,
            include_comments=False,
            favor_recall=True,
            deduplicate=True,
        )
        meta = trafilatura.extract_metadata(html, default_url=url)
    except Exception:
        # A parser failure on hostile markup must not lose the page.
        logging.getLogger(__name__).info(
            "Main-content extraction failed; using plain text", exc_info=True
        )
        return Readable(plain, plain_title)
    text = (main or "").strip()
    if len(text) < _MIN_MAIN_CONTENT_CHARS and len(plain) > len(text):
        text = plain
    # The document's own <title> first; trafilatura's guess (often the first
    # heading) only when the page has none.
    title = plain_title or (getattr(meta, "title", None) if meta else None) or None
    return Readable(
        text=text,
        title=title,
        publisher=_clean(getattr(meta, "sitename", None)) if meta else None,
        author=_clean(getattr(meta, "author", None)) if meta else None,
        published_at=_clean(getattr(meta, "date", None)) if meta else None,
    )


def _clean(value: object) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text[:300] or None
