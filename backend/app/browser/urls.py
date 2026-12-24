"""Which addresses Flow's browser may load: public http and https, nothing else.

The same rules as research's page fetcher (tools/research/extract.py), kept
here without that module's HTML extractor so the browser stays light:

- only ``http:`` and ``https:``. Never ``file:``, ``data:``, ``javascript:``,
  ``chrome:``, ``edge:``, ``about:`` or ``view-source:``;
- no user name or password in the URL;
- no loopback, private, link-local or otherwise non-public address, whether
  it is written as an IP (in any of the forms a browser accepts, such as
  ``2130706433`` or ``0x7f.1``), named as a local host (``localhost``,
  ``*.local``) or reached by a name that resolves to one.

The check runs when the model opens a page and again for every page the tab
loads (``Fetch.requestPaused`` in edge.py), so a link or a redirect to the
router's admin page is refused as well.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable, Collection
from urllib.parse import urlsplit, urlunsplit

from .errors import BlockedUrlError, NavigationError

#: Looks a host name up: the addresses it resolves to, as strings.
Resolver = Callable[[str], Awaitable[list[str]]]

_MAX_URL = 8192
_SCHEMES = frozenset({"http", "https"})
_BLOCKED_HOSTS = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata",
        "metadata.google.internal",
        "instance-data",
        "instance-data.ec2.internal",
        "wpad",
    }
)
#: Name endings that only ever mean a machine on this computer or its network.
_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa", ".lan")
_WHY_SCHEME = {
    "file": "Flow's browser does not open files on this computer.",
    "data": "Flow's browser does not open data: URLs.",
    "javascript": "Flow's browser does not run javascript: URLs.",
    "chrome": "Flow's browser does not open the browser's own settings pages.",
    "edge": "Flow's browser does not open the browser's own settings pages.",
    "about": "Flow's browser does not open about: pages.",
    "view-source": "Flow's browser does not open view-source: pages.",
}


async def resolve_host(host: str) -> list[str]:
    """The addresses ``host`` resolves to, through the system resolver."""

    infos = await asyncio.get_running_loop().getaddrinfo(
        host, None, type=socket.SOCK_STREAM
    )
    return sorted({str(info[4][0]) for info in infos})


def origin_of(url: str) -> str:
    """``scheme://host[:port]`` of a URL, lower-cased, for allow-lists."""

    parts = urlsplit(url)
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}"


def host_of(url: str) -> str:
    """The URL's host name, lower-cased and without a trailing dot ("" if none)."""

    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    return host.rstrip(".").lower()


def _ipv4_number(part: str) -> int | None:
    """One part of a numeric host as the URL standard reads it, else None."""

    if not part:
        return None
    try:
        if part[:2].lower() == "0x":
            return int(part[2:] or "0", 16)
        if len(part) > 1 and part[0] == "0":
            return int(part[1:], 8)
        return int(part, 10)
    except ValueError:
        return None


def _numeric_host(host: str) -> ipaddress.IPv4Address | None:
    """The IPv4 address a browser reads ``host`` as, when it reads it as one.

    Browsers accept ``127.1``, ``2130706433``, ``0x7f.0.0.1`` and ``0177.0.0.1``
    as 127.0.0.1. Raises BlockedUrlError for a host that ends in a number but
    is no valid address, which a browser refuses as well.
    """

    parts = host.split(".")
    if parts and parts[-1] == "":
        parts.pop()
    if not parts or _ipv4_number(parts[-1]) is None:
        return None
    numbers = [_ipv4_number(part) for part in parts]
    if len(numbers) > 4 or any(n is None for n in numbers):
        raise BlockedUrlError(f"'{host}' is not an address Flow's browser can open.")
    values = [n for n in numbers if n is not None]
    *head, last = values
    if any(n > 255 for n in head) or last >= 256 ** (5 - len(values)):
        raise BlockedUrlError(f"'{host}' is not an address Flow's browser can open.")
    value = last
    for index, number in enumerate(head):
        value += number * 256 ** (3 - index)
    return ipaddress.IPv4Address(value)


#: IPv6 ranges whose last 32 bits are an IPv4 address the network goes on to:
#: NAT64 (RFC 6052, 8215) and the old "compatible" and "translated" forms.
_IPV4_AT_THE_END = tuple(
    ipaddress.IPv6Network(text)
    for text in ("64:ff9b::/96", "64:ff9b:1::/48", "::/96", "::ffff:0:0:0/96")
)


def _inside(address: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address an IPv6 one stands for, when it stands for one."""

    if address.teredo is not None:
        return address.teredo[1]
    found = address.ipv4_mapped or address.sixtofour
    if found is None and any(address in network for network in _IPV4_AT_THE_END):
        found = ipaddress.IPv4Address(int(address) & 0xFFFF_FFFF)
    return found


def is_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Whether an address is on the internet: the one answer for the browser and
    for research's page fetcher (tools/research/extract.py)."""

    if isinstance(address, ipaddress.IPv6Address):
        inside = _inside(address)
        if inside is not None and (not inside.is_global or inside.is_multicast):
            # ``64:ff9b::a00:1`` is 10.0.0.1 by another name.
            return False
        if address.is_site_local:
            # IPv6's old private range, which Python counts as public.
            return False
    return address.is_global and not address.is_multicast


def _literal(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host.strip("[]").split("%", 1)[0])
    except ValueError:
        return _numeric_host(host)


def check_url_syntax(url: str, *, allowed_origins: Collection[str] = ()) -> str:
    """The URL, normalised, when its form is one the browser may load.

    No DNS here: a name that resolves to a private address is caught by
    ``check_url``. Raises BlockedUrlError with a message for the model.
    """

    raw = url.strip()
    if not raw:
        raise BlockedUrlError("No URL was given.")
    if len(raw) > _MAX_URL:
        raise BlockedUrlError("The URL is too long.")
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").rstrip(".").lower()
        port = parts.port
    except ValueError as exc:
        raise BlockedUrlError(f"The URL is not valid: {exc}.") from exc
    scheme = parts.scheme.lower()
    if scheme not in _SCHEMES:
        raise BlockedUrlError(
            _WHY_SCHEME.get(
                scheme,
                "Flow's browser opens only http and https pages"
                + (f" (not {scheme}:)." if scheme else "."),
            )
        )
    if not host:
        raise BlockedUrlError("The URL has no host.")
    if parts.username is not None or parts.password is not None:
        raise BlockedUrlError("URLs with a user name or password are not opened.")
    netloc = f"[{host}]" if ":" in host else host
    if port is not None:
        netloc = f"{netloc}:{port}"
    normalized = urlunsplit(
        (scheme, netloc, parts.path or "/", parts.query, parts.fragment)
    )
    if origin_of(normalized) in {o.lower() for o in allowed_origins}:
        return normalized
    if host in _BLOCKED_HOSTS or host.endswith(_LOCAL_SUFFIXES):
        raise BlockedUrlError(
            f"'{host}' is on this computer or its local network, which Flow's "
            "browser does not open."
        )
    address = _literal(host)
    if address is not None and not is_public(address):
        raise BlockedUrlError(
            f"{address} is not a public address, so Flow's browser does not open it."
        )
    return normalized


async def check_url(
    url: str,
    *,
    resolver: Resolver = resolve_host,
    allowed_origins: Collection[str] = (),
) -> str:
    """``check_url_syntax``, and every address the host resolves to is public.

    Raises BlockedUrlError for a refused URL and NavigationError for a name
    that does not resolve.
    """

    normalized = check_url_syntax(url, allowed_origins=allowed_origins)
    if origin_of(normalized) in {o.lower() for o in allowed_origins}:
        return normalized
    host = host_of(normalized)
    if _literal(host) is not None:
        return normalized
    try:
        addresses = await resolver(host)
    except (OSError, UnicodeError) as exc:
        raise NavigationError(f"Could not find the site '{host}'.") from exc
    if not addresses:
        raise NavigationError(f"Could not find the site '{host}'.")
    for value in addresses:
        try:
            address = ipaddress.ip_address(value.split("%", 1)[0])
        except ValueError:
            raise BlockedUrlError(f"'{host}' resolved to something odd.") from None
        if not is_public(address):
            raise BlockedUrlError(
                f"'{host}' leads to {address}, which is not a public address, "
                "so Flow's browser does not open it."
            )
    return normalized


__all__ = [
    "Resolver",
    "check_url",
    "check_url_syntax",
    "host_of",
    "is_public",
    "origin_of",
    "resolve_host",
]
