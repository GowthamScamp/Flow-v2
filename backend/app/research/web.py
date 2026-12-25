"""How research reads the web politely: identity, pace, robots.txt, a cache.

- One honest user agent for every research request.
- Per-host pacing, slower for APIs that ask for it (arXiv: 3 s; Semantic
  Scholar without a key: about 1 request a second).
- robots.txt is honoured for page reads (not for the documented APIs), with
  each host's rules cached for an hour; a robots file that cannot be read
  does not block reading.
- A persistent page cache in app data (24 h) so a re-run or a follow-up does
  not fetch the same pages again.

The policy is installed by the application at startup. Code paths without
one (unit tests, the offline corpus) fetch directly, as before.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from collections.abc import Awaitable, Callable
from contextlib import closing, suppress
from dataclasses import dataclass
from pathlib import Path
from urllib import robotparser
from urllib.parse import urlsplit

from ..file_security import ensure_private_directory

_log = logging.getLogger(__name__)

USER_AGENT = "flow-research/2.1 (personal research assistant; honours robots.txt)"
ROBOTS_AGENT = "flow-research"

#: Minimum seconds between requests to one host.
DEFAULT_INTERVAL_S = 1.0
HOST_INTERVALS_S: dict[str, float] = {
    "export.arxiv.org": 3.0,
    "api.semanticscholar.org": 1.1,
    "api.openalex.org": 0.2,
    "en.wikipedia.org": 0.2,
    "api.exa.ai": 0.2,
    "api.search.brave.com": 1.0,
    # The no-key HTML endpoint blocks a burst of automated queries (B-100).
    "html.duckduckgo.com": 2.0,
}
_ROBOTS_TTL_S = 3_600.0
_PAGE_TTL_S = 24 * 3_600.0
_PAGE_CACHE_MAX_ROWS = 4_000


class HostPacer:
    """Spaces requests to each host; concurrent callers queue per host."""

    def __init__(self, intervals: dict[str, float] | None = None) -> None:
        self._intervals = dict(HOST_INTERVALS_S if intervals is None else intervals)
        self._next: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def interval(self, host: str) -> float:
        return self._intervals.get(host, DEFAULT_INTERVAL_S)

    async def wait(self, url: str) -> None:
        host = (urlsplit(url).hostname or "").lower()
        if not host:
            return
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            now = time.monotonic()
            ready = self._next.get(host, 0.0)
            if ready > now:
                await asyncio.sleep(ready - now)
            self._next[host] = time.monotonic() + self.interval(host)


#: Fetches a URL's body as text: ``(status, body)``; raises on transport failure.
RobotsFetcher = Callable[[str], Awaitable[tuple[int, str]]]


class RobotsCache:
    def __init__(self, fetcher: RobotsFetcher, *, ttl_s: float = _ROBOTS_TTL_S) -> None:
        self._fetch = fetcher
        self._ttl = ttl_s
        self._rules: dict[str, tuple[float, robotparser.RobotFileParser | None]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        if not parts.hostname:
            return True
        origin = f"{parts.scheme}://{parts.netloc}"
        lock = self._locks.setdefault(origin, asyncio.Lock())
        async with lock:
            cached = self._rules.get(origin)
            if cached is None or time.monotonic() - cached[0] > self._ttl:
                cached = (time.monotonic(), await self._load(origin))
                self._rules[origin] = cached
        rules = cached[1]
        return True if rules is None else rules.can_fetch(ROBOTS_AGENT, url)

    async def _load(self, origin: str) -> robotparser.RobotFileParser | None:
        try:
            status, body = await self._fetch(f"{origin}/robots.txt")
        except Exception as exc:
            # An unreadable robots.txt does not forbid reading. Logged without
            # the site, which tells what was researched; so does the reason's
            # own text, which can name the host.
            _log.info("A site's robots.txt is unavailable (%s)", type(exc).__name__)
            return None
        parser = robotparser.RobotFileParser()
        if status in {401, 403}:
            # The conventional reading: the site restricts everything.
            parser.parse(["User-agent: *", "Disallow: /"])
            return parser
        if status >= 400:
            return None
        parser.parse(body.splitlines())
        return parser


@dataclass
class CachedPage:
    url: str
    final_url: str
    content_type: str
    body: str | bytes


class PageCache:
    """Fetched pages on disk, keyed by the requested URL, for a day."""

    def __init__(self, path: Path, *, ttl_s: float = _PAGE_TTL_S) -> None:
        ensure_private_directory(path.parent)
        self._path = path
        self._ttl = ttl_s
        try:
            self._create()
        except sqlite3.DatabaseError:
            # Damaged by a crash or a full disk. It only saves re-reading pages,
            # so it starts again empty; it must never keep the app from starting.
            _log.warning("Research page cache is unreadable; starting a new one")
            for suffix in ("", "-wal", "-shm"):
                with suppress(OSError):
                    Path(f"{path}{suffix}").unlink(missing_ok=True)
            try:
                self._create()
            except sqlite3.Error:
                # Reads and writes report their own failure and fetch instead.
                _log.warning("Research page cache unavailable", exc_info=True)

    def _create(self) -> None:
        with closing(sqlite3.connect(self._path)) as conn, conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS pages (url TEXT PRIMARY KEY, "
                "final_url TEXT NOT NULL, content_type TEXT NOT NULL, "
                "body BLOB NOT NULL, is_text INTEGER NOT NULL, "
                "fetched_at REAL NOT NULL)"
            )

    def _get(self, url: str) -> CachedPage | None:
        with closing(sqlite3.connect(self._path, timeout=5.0)) as conn:
            row = conn.execute(
                "SELECT final_url, content_type, body, is_text, fetched_at "
                "FROM pages WHERE url=?",
                (url,),
            ).fetchone()
        if row is None or time.time() - float(row[4]) > self._ttl:
            return None
        body: str | bytes = bytes(row[2]).decode("utf-8") if row[3] else bytes(row[2])
        return CachedPage(url, str(row[0]), str(row[1]), body)

    def _put(self, page: CachedPage) -> None:
        is_text = isinstance(page.body, str)
        raw = page.body.encode("utf-8") if isinstance(page.body, str) else page.body
        with closing(sqlite3.connect(self._path, timeout=5.0)) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO pages VALUES (?,?,?,?,?,?)",
                (
                    page.url,
                    page.final_url,
                    page.content_type,
                    raw,
                    int(is_text),
                    time.time(),
                ),
            )
            conn.execute(
                "DELETE FROM pages WHERE fetched_at < ? OR url NOT IN "
                "(SELECT url FROM pages ORDER BY fetched_at DESC LIMIT ?)",
                (time.time() - self._ttl, _PAGE_CACHE_MAX_ROWS),
            )

    async def get(self, url: str) -> CachedPage | None:
        try:
            return await asyncio.to_thread(self._get, url)
        except sqlite3.Error:
            _log.warning("Research page cache read failed", exc_info=True)
            return None

    async def put(self, page: CachedPage) -> None:
        try:
            await asyncio.to_thread(self._put, page)
        except sqlite3.Error:
            # The cache saves time; a failure to save only costs a re-fetch.
            _log.warning("Research page cache write failed", exc_info=True)


@dataclass
class FetchPolicy:
    pacer: HostPacer
    robots: RobotsCache | None
    cache: PageCache | None


_policy: FetchPolicy | None = None


def install_policy(policy: FetchPolicy | None) -> None:
    global _policy
    _policy = policy


def current_policy() -> FetchPolicy | None:
    return _policy


def default_policy(data_dir: Path, robots_fetcher: RobotsFetcher) -> FetchPolicy:
    return FetchPolicy(
        pacer=HostPacer(),
        robots=RobotsCache(robots_fetcher),
        cache=PageCache(data_dir / "research" / "page_cache.db"),
    )


__all__ = [
    "ROBOTS_AGENT",
    "USER_AGENT",
    "CachedPage",
    "FetchPolicy",
    "HostPacer",
    "PageCache",
    "RobotsCache",
    "current_policy",
    "default_policy",
    "install_policy",
]
