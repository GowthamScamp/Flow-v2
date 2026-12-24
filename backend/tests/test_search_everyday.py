"""Search providers as the app wires them, and what their answers really hold."""

from __future__ import annotations

import asyncio
import time

import pytest

from app.research import scholarly
from app.search import fallback
from app.search.base import (
    ExtractedPage,
    SearchFilters,
    SearchResult,
    extractor_of,
)
from app.search.brave import parse_brave
from app.search.duckduckgo import _unwrap_redirect
from app.search.fallback import FallbackSearchProvider
from app.search.http_limits import BoundedResponse
from app.search.observed import observe_search_health
from app.search.searxng import SearXNGSearchProvider


class _Plain:
    def __init__(self, name: str, *, hangs: bool = False) -> None:
        self.name = name
        self.hangs = hangs
        self.asked = 0

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]:
        self.asked += 1
        if self.hangs:
            await asyncio.sleep(30)
        return [SearchResult(self.name, f"https://{self.name}.org/", "text")]


class _Reader(_Plain):
    async def extract(
        self,
        urls: list[str],
        *,
        query: str | None = None,
        chunks_per_source: int = 3,
        timeout_seconds: float = 10.0,
    ) -> list[ExtractedPage]:
        return []


async def _ignore(healthy: bool, error: str | None) -> None:
    del healthy, error


def test_the_page_reader_is_found_behind_the_apps_own_wrappers():
    # The app observes the chosen profile, then puts the fallback behind it.
    # The reader was looked for one wrapper deep, so it was never used.
    reader = _Reader("tavily")
    built = FallbackSearchProvider(
        [observe_search_health(reader, _ignore), _Plain("duckduckgo")]
    )
    assert extractor_of(built) is reader
    assert extractor_of(FallbackSearchProvider([_Plain("a"), _Plain("b")])) is None
    assert extractor_of(None) is None


async def test_a_provider_that_hangs_makes_way_for_the_fallback(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(fallback, "_HUNG_AFTER_S", 0.02)
    hung, spare = _Plain("tavily", hangs=True), _Plain("duckduckgo")
    chain = FallbackSearchProvider([hung, spare])
    for _ in range(2):
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.05):
                await chain.search("q")

    started = time.monotonic()
    [result] = await chain.search("q")

    assert result.title == "duckduckgo" and time.monotonic() - started < 1
    assert hung.asked == 2


async def test_a_quick_stop_is_not_held_against_a_provider():
    chain = FallbackSearchProvider([_Plain("tavily", hangs=True)])
    for _ in range(3):
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.01):
                await chain.search("q")
    assert chain._health == {}


async def test_results_survive_a_failure_to_note_the_profiles_health():
    async def broken(healthy: bool, error: str | None) -> None:
        raise OSError("disk full")

    observed = observe_search_health(_Plain("exa"), broken)
    assert [item.title for item in await observed.search("q")] == ["exa"]


@pytest.mark.parametrize("data", [None, [], "busy", {"results": None}, {"data": [1]}])
def test_an_odd_reply_from_a_paper_service_is_no_papers(data: object):
    assert scholarly.parse_openalex(data) == []
    assert scholarly.parse_semantic_scholar(data) == []
    assert scholarly.parse_wikipedia_search(data) == []


def test_an_address_is_decoded_once():
    wrapped = (
        "//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa%2520b%3Fq%3DR%2526D"
        "&rut=1"
    )
    assert _unwrap_redirect(wrapped) == "https://example.com/a%20b?q=R%26D"


def test_braves_html_reads_as_words():
    [result] = parse_brave(
        {
            "web": {
                "results": [
                    {
                        "url": "https://example.org/",
                        "title": "It&#x27;s <strong>R&amp;D</strong>",
                        "description": "&quot;Quoted&quot; <strong>text</strong>",
                    }
                ]
            }
        },
        5,
    )
    assert (result.title, result.snippet) == ("It's R&D", '"Quoted" text')


async def test_searxng_results_carry_their_date(monkeypatch: pytest.MonkeyPatch):
    # Without it, "this week" could not be told from last year.
    async def answer(*args: object, **kwargs: object) -> BoundedResponse:
        return BoundedResponse(
            200,
            b'{"results": [{"url": "https://a.org/x", "title": "A", "content": "c",'
            b' "publishedDate": "2026-12-01T00:00:00"}, {"url": "https://b.org/"}]}',
        )

    monkeypatch.setattr("app.search.searxng.request_bounded", answer)
    dated, undated = await SearXNGSearchProvider("http://127.0.0.1:9").search("q")
    assert dated.published == "2026-12-01T00:00:00" and undated.published is None
