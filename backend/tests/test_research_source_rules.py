"""A research run's site and date rules (SourcePolicy): what each search
engine is asked for, and what every result, page and paper is held to."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs

import httpx
import pytest
from pydantic import ValidationError

from app.realtime.schemas import ResearchControlMessage, ResearchOptions
from app.research import scholarly
from app.research.sources import MAX_DOMAINS, SourcePolicy, normalize_domain
from app.search.base import SearchError, SearchFilters, SearchResult
from app.search.brave import BraveSearchProvider
from app.search.duckduckgo import DuckDuckGoSearchProvider
from app.search.exa import ExaSearchProvider
from app.search.searxng import SearXNGSearchProvider
from app.search.tavily import TavilySearchProvider
from app.tools.base import ToolContext
from app.tools.research import fetch_page as fp
from app.tools.research.extract import Readable
from app.tools.research.notes import NotesStore
from app.tools.research.scholarly import SearchPapersTool, SearchWikipediaTool
from app.tools.research.web_search import WebSearchTool

NOW = datetime(2026, 10, 18, 12, 0, tzinfo=UTC)


# -- the policy ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("example.com", "example.com"),
        ("https://www.Example.com/docs?x=1", "example.com"),
        ("*.gov.uk", "gov.uk"),
        ("docs.python.org/3/", "docs.python.org"),
        ("Example.COM.", "example.com"),
        ("intranet", None),
        ("exa mple.com", None),
        ("-bad.com", None),
        ("", None),
    ],
)
def test_site_names_are_normalised_or_refused(value, expected):
    assert normalize_domain(value) == expected


def test_an_excluded_site_is_never_also_allowed_or_preferred():
    policy = SourcePolicy.build(
        only=["a.org", "b.org"], prefer=["b.org", "c.org"], exclude=["b.org"]
    )
    assert policy.only == ("a.org",)
    assert policy.prefer == ("c.org",)
    assert policy.exclude == ("b.org",)


def test_lists_are_capped_and_an_unknown_recency_is_ignored():
    policy = SourcePolicy.build(
        only=[f"site{index}.org" for index in range(30)], recency="fortnight"
    )
    assert len(policy.only) == MAX_DOMAINS and policy.recency is None
    assert not SourcePolicy().active and policy.active


def test_refusals_cover_subdomains_and_only_mode():
    policy = SourcePolicy.build(only=["python.org"], exclude=["wiki.python.org"])
    assert policy.refusal("https://docs.python.org/3/") is None
    assert "excluded" in (policy.refusal("https://wiki.python.org/moin") or "")
    assert "reads only python.org" in (policy.refusal("https://evil.example/") or "")
    # Not a web address (the user's own file): not the policy's business.
    assert policy.refusal("attachment:abc") is None


def test_recency_drops_dated_material_only():
    policy = SourcePolicy.build(recency="month")
    assert policy.too_old("2026-08-01", now=NOW)
    assert not policy.too_old("2026-10-01T09:00:00Z", now=NOW)
    assert not policy.too_old(None, now=NOW)
    assert not policy.too_old("undated", now=NOW)


def test_keep_filters_results_and_ranks_preferred_sites_first():
    policy = SourcePolicy.build(prefer=["docs.rs"], exclude=["spam.example"])
    results = [
        SearchResult("A", "https://blog.example/a", "a"),
        SearchResult("S", "https://spam.example/s", "s"),
        SearchResult("D", "https://docs.rs/d", "d"),
    ]
    kept, left_out = policy.keep(results)
    assert [result.title for result in kept] == ["D", "A"] and left_out == 1


def test_the_rules_read_as_instructions_and_as_a_record():
    policy = SourcePolicy.build(only=["who.int"], exclude=["x.com"], recency="year")
    assert "Use only these sites: who.int." in policy.instructions()
    assert "Never use: x.com." in policy.instructions()
    assert "Only these sites were used: who.int." in policy.describe()
    assert "the past year" in policy.describe()
    assert SourcePolicy().instructions() == "" == SourcePolicy().describe()


def test_the_policy_round_trips_and_ignores_junk():
    policy = SourcePolicy.build(prefer=["nature.com"], recency="week")
    assert SourcePolicy.from_dict(policy.to_dict()) == policy
    assert SourcePolicy.from_dict("nonsense") == SourcePolicy()
    assert SourcePolicy.from_dict({"only": "a.org", "recency": 3}) == SourcePolicy()


# -- what each engine is asked for ---------------------------------------------


def _patch_client(monkeypatch, handler) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    transport = httpx.MockTransport(wrapped)
    original = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = transport
        return original(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)
    return seen


FILTERS = SearchFilters(
    recency="week",
    only_domains=("who.int",),
    exclude_domains=("x.com",),
)


def test_tavily_gets_its_native_filters(monkeypatch):
    seen = _patch_client(
        monkeypatch, lambda request: httpx.Response(200, json={"results": []})
    )
    provider = TavilySearchProvider("tvly-test")
    asyncio.run(provider.search("flu", filters=FILTERS))
    body = json.loads(seen[0].content)
    assert body["time_range"] == "week"
    assert body["include_domains"] == ["who.int"]
    assert body["exclude_domains"] == ["x.com"]
    assert body["include_published_date"] is True

    preferred = SearchFilters(prefer_domains=("nature.com",))
    asyncio.run(provider.search("flu", filters=preferred))
    body = json.loads(seen[1].content)
    assert body["include_domains"] == ["nature.com"]
    assert body["include_domains_mode"] == "prefer"

    asyncio.run(provider.search("flu"))
    assert "time_range" not in json.loads(seen[2].content)


def test_exa_gets_domains_and_a_start_date(monkeypatch):
    seen = _patch_client(
        monkeypatch, lambda request: httpx.Response(200, json={"results": []})
    )
    asyncio.run(ExaSearchProvider("exa-test").search("flu", filters=FILTERS))
    body = json.loads(seen[0].content)
    assert body["includeDomains"] == ["who.int"]
    assert body["excludeDomains"] == ["x.com"]
    start = datetime.fromisoformat(body["startPublishedDate"].replace("Z", "+00:00"))
    assert 6 <= (datetime.now(UTC) - start).days <= 8


def test_brave_gets_freshness_and_site_scoping(monkeypatch):
    seen = _patch_client(
        monkeypatch, lambda request: httpx.Response(200, json={"web": {"results": []}})
    )
    asyncio.run(BraveSearchProvider("brave-test").search("flu", filters=FILTERS))
    assert seen[0].url.params["freshness"] == "pw"
    assert seen[0].url.params["q"] == "site:who.int flu"


def test_searxng_gets_a_time_range_and_site_scoping(monkeypatch):
    seen = _patch_client(
        monkeypatch, lambda request: httpx.Response(200, json={"results": []})
    )
    provider = SearXNGSearchProvider("https://searx.example")
    asyncio.run(provider.search("flu", filters=FILTERS))
    # SearXNG has no week: the month is asked for and the caller filters.
    assert seen[0].url.params["time_range"] == "month"
    assert seen[0].url.params["q"] == "site:who.int flu"


def test_duckduckgo_gets_a_date_filter_and_exclusions(monkeypatch):
    seen = _patch_client(
        monkeypatch, lambda request: httpx.Response(200, text="<html></html>")
    )
    # An empty page is an error for DuckDuckGo; the request is what counts.
    with pytest.raises(SearchError):
        asyncio.run(DuckDuckGoSearchProvider().search("flu", filters=FILTERS))
    form = parse_qs(seen[0].content.decode())
    assert form["df"] == ["w"]
    assert form["q"] == ["site:who.int flu -site:x.com"]


def test_several_only_sites_fan_out_and_merge(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        site = request.url.params["q"].split()[0].removeprefix("site:")
        return httpx.Response(
            200,
            json={
                "results": [
                    {"url": f"https://{site}/{n}", "title": f"{site} {n}"}
                    for n in range(2)
                ]
            },
        )

    seen = _patch_client(monkeypatch, handler)
    filters = SearchFilters(only_domains=("a.org", "b.org"))
    results = asyncio.run(
        SearXNGSearchProvider("https://searx.example").search(
            "q", max_results=3, filters=filters
        )
    )
    assert len(seen) == 2
    assert [result.url for result in results] == [
        "https://a.org/0",
        "https://b.org/0",
        "https://a.org/1",
    ]


# -- what the tools let through ------------------------------------------------


class _Engine:
    name = "fake"

    def __init__(self, results: list[SearchResult]) -> None:
        self.results = results
        self.filters: list[SearchFilters | None] = []

    async def search(self, query, *, max_results=5, filters=None):
        self.filters.append(filters)
        return list(self.results)


def test_web_search_filters_what_the_engine_ignored_and_says_so():
    # Relative to today: a fixed date falls out of "month" as time passes (B-192).
    recent = (datetime.now(UTC) - timedelta(days=3)).date().isoformat()
    engine = _Engine(
        [
            SearchResult(
                "Old", "https://news.example/old", "o", published="2020-01-01"
            ),
            SearchResult("Banned", "https://x.com/post", "b"),
            SearchResult("Docs", "https://who.int/flu", "d", published=recent),
            SearchResult("Blog", "https://blog.example/flu", "g"),
        ]
    )
    policy = SourcePolicy.build(prefer=["who.int"], exclude=["x.com"], recency="month")
    result = asyncio.run(
        WebSearchTool().execute(
            {"query": "flu"},
            ToolContext(search_provider=engine, source_policy=policy),
        )
    )
    assert result.ok and result.output is not None
    assert engine.filters[0] == policy.filters()
    assert "x.com" not in result.output and "news.example" not in result.output
    assert result.output.index("who.int") < result.output.index("blog.example")
    assert "preferred · " in result.output
    assert "(2 results outside this run's source rules left out.)" in result.output


def test_web_search_with_nothing_inside_the_rules_names_them():
    engine = _Engine([SearchResult("Banned", "https://x.com/post", "b")])
    result = asyncio.run(
        WebSearchTool().execute(
            {"query": "flu"},
            ToolContext(
                search_provider=engine,
                source_policy=SourcePolicy.build(exclude=["x.com"]),
            ),
        )
    )
    assert result.ok and "within this run's source rules" in (result.output or "")
    assert "Never use: x.com." in (result.output or "")


def _fake_network(monkeypatch, final_url: str, body: str) -> list[str]:
    requested: list[str] = []

    async def approve(url: str) -> str:
        return fp.validate_url(url)

    async def network(url: str, *, timeout_s: float) -> fp._Fetched:
        requested.append(url)
        return fp._Fetched(final_url, body, "text/html")

    monkeypatch.setattr(fp, "validate_public_destination", approve)
    monkeypatch.setattr(fp, "_fetch_network", network)
    return requested


PAGE = "<html><title>Flu</title><body><p>Flu season facts.</p></body></html>"


def test_fetch_page_refuses_an_excluded_site_before_fetching(monkeypatch):
    requested = _fake_network(monkeypatch, "https://x.com/a", PAGE)
    ctx = ToolContext(
        notes=NotesStore(), source_policy=SourcePolicy.build(exclude=["x.com"])
    )
    result = asyncio.run(fp.FetchPageTool().execute({"url": "https://x.com/a"}, ctx))
    assert not result.ok and "excluded" in (result.error or "")
    assert requested == []


def test_fetch_page_checks_the_site_again_after_a_redirect(monkeypatch):
    _fake_network(monkeypatch, "https://elsewhere.example/landing", PAGE)
    notes = NotesStore()
    ctx = ToolContext(notes=notes, source_policy=SourcePolicy.build(only=["who.int"]))
    result = asyncio.run(
        fp.FetchPageTool().execute({"url": "https://who.int/flu"}, ctx)
    )
    assert not result.ok
    assert "redirected to another site" in (result.error or "")
    assert notes.sources() == []


def test_fetch_page_refuses_a_page_dated_before_the_window(monkeypatch):
    _fake_network(monkeypatch, "https://who.int/old", PAGE)

    def dated(html: str, url: str | None = None) -> Readable:
        return Readable("Old flu facts.", "Flu", published_at="2019-02-01")

    monkeypatch.setattr(fp, "extract_readable", dated)
    ctx = ToolContext(
        notes=NotesStore(), source_policy=SourcePolicy.build(recency="year")
    )
    result = asyncio.run(
        fp.FetchPageTool().execute({"url": "https://who.int/old"}, ctx)
    )
    assert not result.ok and "recency window" in (result.error or "")


def test_a_page_the_user_chose_is_read_whatever_the_rules(monkeypatch):
    _fake_network(monkeypatch, "https://x.com/report", PAGE)
    notes = NotesStore()
    ctx = ToolContext(
        notes=notes,
        source_policy=SourcePolicy.build(only=["who.int"]),
        user_source_urls=frozenset({"https://X.com/report"}),
    )
    result = asyncio.run(
        fp.FetchPageTool().execute({"url": "https://x.com/report"}, ctx)
    )
    assert result.ok and notes.source_for("https://x.com/report") is not None


def test_a_cut_page_points_to_read_source(monkeypatch):
    long_page = "<html><body><p>" + "word " * 30_000 + "</p></body></html>"
    _fake_network(monkeypatch, "https://who.int/long", long_page)
    result = asyncio.run(
        fp.FetchPageTool().execute(
            {"url": "https://who.int/long"}, ToolContext(notes=NotesStore())
        )
    )
    assert result.ok and 'read_source(source="https://who.int/long"' in (
        result.output or ""
    )


def _paper(url: str, published: str) -> scholarly.Paper:
    return scholarly.Paper(
        title=f"Paper at {url}",
        url=url,
        authors=["A. Author"],
        published=published,
        venue="Journal",
        abstract="An abstract about influenza.",
        source="openalex",
    )


def test_search_papers_passes_the_window_and_holds_papers_to_the_rules(monkeypatch):
    calls: list[datetime | None] = []
    # Relative to today, as a fixed date would leave "year" in time (B-192).
    recent = (datetime.now(UTC) - timedelta(days=30)).date().isoformat()

    async def fake(query: str, limit: int, since: datetime | None = None):
        calls.append(since)
        return [
            _paper("https://doi.org/10.1/new", recent),
            _paper("https://doi.org/10.1/old", "2001-01-01"),
            _paper("https://predatory.example/p", recent),
        ]

    monkeypatch.setitem(scholarly.PAPER_SOURCES, "openalex", fake)
    policy = SourcePolicy.build(exclude=["predatory.example"], recency="year")
    result = asyncio.run(
        SearchPapersTool().execute(
            {"query": "influenza"}, ToolContext(source_policy=policy)
        )
    )
    assert calls[0] is not None
    assert result.ok and "10.1/new" in (result.output or "")
    assert "10.1/old" not in (result.output or "")
    assert "predatory" not in (result.output or "")


def test_scholarly_apis_get_their_date_filters(monkeypatch):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "arxiv" in request.url.host:
            return httpx.Response(
                200, text='<feed xmlns="http://www.w3.org/2005/Atom"></feed>'
            )
        if "openalex" in request.url.host:
            return httpx.Response(200, json={"results": []})
        return httpx.Response(200, json={"data": []})

    monkeypatch.setattr(
        scholarly,
        "client_factory",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    since = datetime(2025, 3, 4, 5, 6, tzinfo=UTC)
    asyncio.run(scholarly.search_openalex("flu", 5, since))
    asyncio.run(scholarly.search_arxiv("flu", 5, since))
    asyncio.run(scholarly.search_semantic_scholar("flu", 5, since))
    openalex, arxiv, semantic = seen
    assert openalex.url.params["filter"] == "from_publication_date:2025-03-04"
    assert "AND submittedDate:[202503040506 TO " in arxiv.url.params["search_query"]
    assert semantic.url.params["year"] == "2025-"


@pytest.mark.parametrize(
    "policy",
    [
        SourcePolicy.build(exclude=["wikipedia.org"]),
        SourcePolicy.build(only=["who.int"]),
    ],
)
def test_wikipedia_is_refused_when_the_rules_rule_it_out(policy):
    result = asyncio.run(
        SearchWikipediaTool().execute(
            {"query": "influenza"}, ToolContext(source_policy=policy)
        )
    )
    assert not result.ok


# -- what the client may send --------------------------------------------------


def test_research_options_normalise_sites_and_take_styles_and_links():
    options = ResearchOptions.model_validate(
        {
            "style": "fact_check",
            "recency": "month",
            "only_domains": ["https://www.WHO.int/news"],
            "exclude_domains": ["x.com"],
            "source_urls": ["https://example.org/report.pdf"],
        }
    )
    assert options.only_domains == ["who.int"]
    assert options.style == "fact_check" and options.recency == "month"


@pytest.mark.parametrize(
    "bad",
    [
        {"only_domains": ["intranet"]},
        {"prefer_domains": [f"s{n}.org" for n in range(MAX_DOMAINS + 1)]},
        {"source_urls": ["ftp://example.org/file"]},
        {"source_urls": ["https://e.org/"] * 11},
        {"style": "essay"},
        {"recency": "decade"},
    ],
)
def test_research_options_refuse_what_would_change_the_rules_silently(bad):
    with pytest.raises(ValidationError):
        ResearchOptions.model_validate(bad)


def test_plan_confirmation_may_carry_the_pages_to_read_first():
    message = ResearchControlMessage.model_validate(
        {
            "type": "research_control",
            "action": "confirm_plan",
            "source_urls": ["https://example.org/a"],
        }
    )
    assert message.source_urls == ["https://example.org/a"]
    bare = ResearchControlMessage.model_validate(
        {"type": "research_control", "action": "confirm_plan"}
    )
    assert bare.source_urls is None
