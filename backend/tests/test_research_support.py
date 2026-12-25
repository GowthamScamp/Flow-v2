"""Research building blocks: quality, verification, polite fetching, exports.

Network-free: API parsers read recorded response shapes, the fetch policy is
exercised with fake fetchers, and exports are parsed back to check structure.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.logging_setup import JsonFormatter
from app.research import quality, scholarly
from app.research.verify import citation_pairs, lexical_support, split_claims
from app.research.web import CachedPage, HostPacer, PageCache, RobotsCache
from app.search.brave import parse_brave
from app.search.exa import parse_exa
from app.tools.base import ToolContext
from app.tools.research.extract import extract_readable
from app.tools.research.notes import NotesStore, SourceMeta

# -- quality -------------------------------------------------------------------


def test_normalize_url_drops_trackers_fragments_and_www():
    assert (
        quality.normalize_url("http://WWW.Example.com/a/?utm_source=x&b=2&a=1#top")
        == "https://example.com/a?a=1&b=2"
    )
    assert quality.normalize_url("not a url") == "not a url"


@pytest.mark.parametrize(
    ("url", "authority"),
    [
        ("https://www.rfc-editor.org/rfc/rfc9114", "standard"),
        ("https://www.nasa.gov/moons", "government"),
        ("https://arxiv.org/abs/1706.03762", "academic"),
        ("https://cs.stanford.edu/paper", "academic"),
        ("https://en.wikipedia.org/wiki/Rust", "reference"),
        ("https://www.reddit.com/r/rust", "community"),
        ("https://www.reuters.com/x", "news"),
        ("https://docs.python.org/3/", "official_docs"),
        ("https://some-blog.example/post", "unknown"),
    ],
)
def test_classify_authority(url, authority):
    assert quality.classify(url) == authority


def test_rank_prefers_authoritative_recent_sources_and_dedupes():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    ranked = quality.rank(
        "rust release date",
        [
            ("https://reddit.com/r/rust/1", "rust release date thread", "rust", None),
            (
                "https://blog.rust-lang.org/2015/05/15/Rust-1.0.html",
                "Rust 1.0 release date",
                "rust",
                "2015-05-15",
            ),
            ("https://www.reddit.com/r/rust/1/", "duplicate", "", None),
        ],
        now=now,
    )
    assert [item.url for item in ranked] == [
        "https://reddit.com/r/rust/1",
        "https://blog.rust-lang.org/2015/05/15/Rust-1.0.html",
    ], "the same thread twice is one result, and the engine's order counts"

    def order(*rows: tuple[str, str | None]) -> list[str]:
        found = [(url, "rust release date", "rust", date) for url, date in rows]
        return [item.url for item in quality.rank("rust release date", found, now=now)]

    # Official documentation passes the forum thread the engine listed first.
    thread, docs = "https://reddit.com/r/rust/1", "https://docs.python.org/3/"
    assert order((thread, None), (docs, None)) == [docs, thread]
    # Of two unknown sites side by side, the recent one passes the old one.
    first, old, new = (f"https://{name}.example/" for name in ("first", "old", "new"))
    assert order((first, "2025-12-01"), (old, "2005-01-01"), (new, "2025-12-01")) == [
        first,
        new,
        old,
    ]
    assert quality.parse_date("2015-05-15T10:00:00Z") == datetime(
        2015, 5, 15, 10, tzinfo=UTC
    )
    assert quality.parse_date("May 2019") == datetime(2019, 1, 1, tzinfo=UTC)
    assert quality.recency_score(None) == 0.5
    assert quality.recency_score("2025-06-01", now=now) > quality.recency_score(
        "2005-01-01", now=now
    )


# -- verification --------------------------------------------------------------

REPORT = """## Key findings
- Rust 1.0 was released on May 15, 2015 [1].
- It was created by aliens [2].

| Claim | Source | What the source says |
|---|---|---|
| Released in 2015 | [1] | "May 15, 2015" |

Prose with two sentences. The first stable release came in 2015 [1]. Done.
"""


def test_split_claims_finds_list_table_and_prose_units():
    claims = split_claims(REPORT)
    texts = [claim.text for claim in claims]
    assert any(text.startswith("Rust 1.0 was released") for text in texts)
    assert any("Released in 2015" in text for text in texts)
    assert any(text.startswith("The first stable release") for text in texts)
    assert [claim.citations for claim in claims][:2] == [[1], [2]]
    assert citation_pairs(REPORT)[0][0] == 1


def test_lexical_support_requires_every_number():
    excerpts = ["Rust 1.0 was released on May 15, 2015."]
    assert lexical_support("Rust 1.0 was released on May 15, 2015", excerpts) >= 0.75
    assert lexical_support("Rust 1.0 was released on May 16, 2015", excerpts) == 0.0
    assert lexical_support("anything", []) == 0.0


# -- evidence store ------------------------------------------------------------


def test_identical_content_at_two_addresses_is_one_source():
    notes = NotesStore()
    first = notes.register_source("https://a.example/page", "same body")
    second = notes.register_source(
        "https://mirror.example/page", "same body", meta=SourceMeta(publisher="Mirror")
    )
    assert first.id == second.id
    assert notes.source_for("https://mirror.example/page").id == first.id
    assert len(notes.sources()) == 1


def test_carry_forward_makes_earlier_evidence_citeable():
    notes = NotesStore()
    source = notes.register_source("https://a.example/", "text")
    note = notes.add("claim", source.url, excerpt="text")
    notes.begin_run()
    assert notes.run_notes() == []
    notes.carry_forward([note])
    assert notes.run_notes() == [note]
    assert notes.source_fetched_this_run(source)


# -- extraction ----------------------------------------------------------------


def test_extraction_keeps_headings_and_metadata():
    """B-032: a heading the excerpt quotes must survive extraction."""

    html = (
        "<html><head><title>Example Domain</title>"
        '<meta property="og:site_name" content="Example Org">'
        '<meta name="author" content="Jane Doe">'
        "</head><body><div><h1>Example Domain</h1><p>This domain is for use in "
        "documentation examples without needing permission.</p></div></body></html>"
    )
    page = extract_readable(html, "https://example.com/")
    assert "Example Domain" in page.text
    assert page.title == "Example Domain"
    assert page.publisher == "Example Org"
    assert page.author == "Jane Doe"


# -- the fetch policy ----------------------------------------------------------


def test_pacer_spaces_requests_to_one_host():
    pacer = HostPacer({"slow.example": 0.2})

    async def scenario() -> float:
        started = time.monotonic()
        await pacer.wait("https://slow.example/a")
        await pacer.wait("https://slow.example/b")
        await pacer.wait("https://other.example/")
        return time.monotonic() - started

    elapsed = asyncio.run(scenario())
    assert 0.18 <= elapsed < 1.5


@pytest.mark.parametrize(
    ("status", "body", "allowed"),
    [
        (200, "User-agent: *\nDisallow: /private\n", False),
        (200, "User-agent: flow-research\nDisallow: /\n", False),
        (200, "User-agent: *\nAllow: /\n", True),
        (404, "", True),
        (403, "", False),
    ],
)
def test_robots_rules(status, body, allowed):
    calls: list[str] = []

    async def fetcher(url: str) -> tuple[int, str]:
        calls.append(url)
        return status, body

    cache = RobotsCache(fetcher)

    async def scenario() -> tuple[bool, bool]:
        first = await cache.allowed("https://site.example/private/page")
        second = await cache.allowed("https://site.example/private/other")
        return first, second

    assert asyncio.run(scenario()) == (allowed, allowed)
    assert calls == ["https://site.example/robots.txt"]


def test_unreadable_robots_are_logged_without_naming_the_site(caplog):
    async def fetcher(url):
        # As a certificate for another name reads: the reason holds the host.
        raise OSError(f"certificate is not valid for {url}")

    with caplog.at_level(logging.DEBUG):
        asyncio.run(RobotsCache(fetcher).allowed("https://clinic.example/a?q=words"))

    (record,) = [item for item in caplog.records if item.name == "app.research.web"]
    written = JsonFormatter().format(record)
    assert "robots.txt" in written and "OSError" in written
    assert "clinic.example" not in written


def test_unreadable_robots_does_not_block():
    async def fetcher(url: str) -> tuple[int, str]:
        raise OSError("down")

    assert asyncio.run(RobotsCache(fetcher).allowed("https://x.example/a"))


def test_page_cache_round_trip_and_expiry(tmp_path: Path):
    cache = PageCache(tmp_path / "cache" / "pages.db")

    async def scenario() -> tuple[object, object, object]:
        await cache.put(
            CachedPage(
                "https://a.example/", "https://a.example/", "text/html", "<p>x</p>"
            )
        )
        await cache.put(
            CachedPage(
                "https://b.example/x.pdf",
                "https://b.example/x.pdf",
                "application/pdf",
                b"%PDF",
            )
        )
        return (
            await cache.get("https://a.example/"),
            await cache.get("https://b.example/x.pdf"),
            await cache.get("https://missing.example/"),
        )

    text_page, pdf_page, missing = asyncio.run(scenario())
    assert isinstance(text_page, CachedPage) and text_page.body == "<p>x</p>"
    assert isinstance(pdf_page, CachedPage) and pdf_page.body == b"%PDF"
    assert missing is None
    expired = PageCache(tmp_path / "cache" / "pages.db", ttl_s=0)
    assert asyncio.run(expired.get("https://a.example/")) is None


# -- key-free sources ----------------------------------------------------------

ARXIV_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/1706.03762v7</id>
    <published>2017-06-12T17:57:34Z</published>
    <title>Attention Is All You Need</title>
    <summary>The dominant sequence transduction models are based on complex
    recurrent or convolutional neural networks.</summary>
    <author><name>Ashish Vaswani</name></author>
    <author><name>Noam Shazeer</name></author>
  </entry>
</feed>"""


def test_parse_arxiv():
    [paper] = scholarly.parse_arxiv(ARXIV_XML)
    assert paper.url == "https://arxiv.org/abs/1706.03762v7"
    assert paper.published == "2017-06-12"
    assert paper.authors == ["Ashish Vaswani", "Noam Shazeer"]
    assert "sequence transduction" in paper.as_document()


def test_parse_openalex_rebuilds_the_abstract():
    data = {
        "results": [
            {
                "id": "https://openalex.org/W1",
                "doi": "https://doi.org/10.1/x",
                "display_name": "A paper",
                "publication_date": "2020-02-01",
                "abstract_inverted_index": {"Hello": [0], "world": [1]},
                "authorships": [{"author": {"display_name": "Ada Lovelace"}}],
                "primary_location": {"source": {"display_name": "Journal"}},
            }
        ]
    }
    [paper] = scholarly.parse_openalex(data)
    assert paper.abstract == "Hello world"
    assert paper.url == "https://doi.org/10.1/x"
    assert paper.venue == "Journal" and paper.authors == ["Ada Lovelace"]


def test_parse_semantic_scholar_and_wikipedia():
    [paper] = scholarly.parse_semantic_scholar(
        {
            "data": [
                {
                    "title": "T",
                    "abstract": "A",
                    "year": 2019,
                    "authors": [{"name": "X"}],
                    "externalIds": {"DOI": "10.2/y"},
                }
            ]
        }
    )
    assert paper.url == "https://doi.org/10.2/y" and paper.published == "2019"
    [article] = scholarly.parse_wikipedia_search(
        {
            "pages": [
                {
                    "key": "Rust_(programming_language)",
                    "title": "Rust",
                    "excerpt": "<b>Rust</b> is",
                }
            ]
        }
    )
    assert article.url.endswith("/wiki/Rust_%28programming_language%29")
    assert article.excerpt == "Rust is"


def test_search_papers_registers_abstracts_as_citeable_sources(monkeypatch):
    from app.tools.research.scholarly import SearchPapersTool

    async def fake(query: str, limit: int, since: object = None):
        return scholarly.parse_arxiv(ARXIV_XML)

    monkeypatch.setitem(scholarly.PAPER_SOURCES, "arxiv", fake)
    notes = NotesStore()
    notes.begin_run()
    result = asyncio.run(
        SearchPapersTool().execute(
            {"query": "transformer", "source": "arxiv"}, ToolContext(notes=notes)
        )
    )
    assert result.ok and "[registered" in result.output
    [source] = notes.run_sources()
    assert source.meta.kind == "paper" and source.meta.published_at == "2017-06-12"


def test_scholarly_http_failures_become_readable_errors(monkeypatch):
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, request=request)

    monkeypatch.setattr(
        scholarly,
        "client_factory",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    monkeypatch.setattr(scholarly, "_fallback_pacer", HostPacer({}))
    with pytest.raises(scholarly.SourceUnavailable, match="rate limiting"):
        asyncio.run(scholarly.search_wikipedia("rust"))
    # A daily allowance, not a moment's rush: waiting a little does not help.
    with pytest.raises(scholarly.SourceUnavailable, match="arXiv or Semantic Scholar"):
        asyncio.run(scholarly.search_openalex("rust"))


# -- Exa and Brave -------------------------------------------------------------


def test_parse_exa_and_brave():
    [exa] = parse_exa(
        {
            "results": [
                {
                    "url": "https://e.example/",
                    "title": "E",
                    "highlights": ["one", "two"],
                    "publishedDate": "2024-01-02T00:00:00.000Z",
                }
            ]
        },
        5,
    )
    assert exa.snippet == "one … two" and exa.published.startswith("2024-01-02")
    [brave] = parse_brave(
        {
            "web": {
                "results": [
                    {
                        "url": "https://b.example/",
                        "title": "<b>B</b>",
                        "description": "<strong>desc</strong>",
                        "page_age": "2023-05-01",
                    }
                ]
            }
        },
        5,
    )
    assert (
        brave.title == "B"
        and brave.snippet == "desc"
        and brave.published == "2023-05-01"
    )


@pytest.mark.parametrize(
    ("kind", "good", "bad"),
    [
        ("exa", "https://api.exa.ai", "https://evil.example"),
        ("brave", "https://api.search.brave.com", "http://api.search.brave.com"),
    ],
)
def test_keyed_search_kinds_are_pinned_to_their_official_hosts(kind, good, bad):
    from app.settings.models import SearchProfile

    profile = SearchProfile(
        name=kind, kind=kind, base_url=good, secret_ref="memory:abc"
    )
    assert profile.base_url == good
    with pytest.raises(ValueError):
        SearchProfile(name=kind, kind=kind, base_url=bad)


# -- reports -------------------------------------------------------------------

TABLE_REPORT = """## Evidence

| Claim | Source | What the source says |
|---|---|---|
| Rust 1.0 shipped in 2015 | [1] | **May 15, 2015** |

- a *point*
1. first
"""


def test_html_export_keeps_tables_and_lists():
    from app.reports import markdown_to_html

    page = markdown_to_html("Report", TABLE_REPORT)
    assert "<table>" in page and "<th>Claim</th>" in page
    assert "<td><strong>May 15, 2015</strong></td>" in page
    assert "<ul><li>a <em>point</em></li></ul>" in page and "<ol>" in page


def test_pdf_and_docx_exports_carry_the_table():
    from docx import Document

    from app.reports import render_docx, render_pdf

    assert render_pdf("Report", TABLE_REPORT).startswith(b"%PDF")
    document = Document(io.BytesIO(render_docx("Report", TABLE_REPORT)))
    [table] = document.tables
    assert [cell.text for cell in table.rows[0].cells] == [
        "Claim",
        "Source",
        "What the source says",
    ]
    assert table.rows[1].cells[2].text == "May 15, 2015"


# -- library ingest ------------------------------------------------------------


def test_docx_ingest_reads_headings_paragraphs_and_tables():
    from docx import Document

    from app.rag.ingest import extract_text

    document = Document()
    document.add_heading("Findings", level=1)
    document.add_paragraph("The answer is 42.")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "a"
    table.rows[0].cells[1].text = "b"
    buffer = io.BytesIO()
    document.save(buffer)
    text = asyncio.run(extract_text(buffer.getvalue(), filename="notes.docx"))
    assert "# Findings" in text and "The answer is 42." in text and "a | b" in text


def test_docx_ingest_refuses_a_zip_bomb():
    from app.rag.ingest import IngestError, docx_text

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"0" * (210 * 1024 * 1024))
    with pytest.raises(IngestError, match="200 MB"):
        docx_text(buffer.getvalue())


# -- storage -------------------------------------------------------------------


def test_sources_dedupe_by_normalized_url_and_content(tmp_path: Path):
    from app.memory.db import SessionStore

    store = SessionStore(tmp_path / "s.db")

    async def scenario():
        session_id = await store.create_session("research", title="t")
        first = await store.upsert_research_source(
            "s1",
            session_id,
            url="https://example.com/a?utm_source=x",
            status="fetched",
            content_hash="h1",
            normalized_url="https://example.com/a",
            publisher="Example",
            published_at="2024-01-01",
        )
        again = await store.upsert_research_source(
            "s2",
            session_id,
            url="https://www.example.com/a",
            status="fetched",
            content_hash="h1",
            normalized_url="https://example.com/a",
        )
        mirror = await store.upsert_research_source(
            "s3",
            session_id,
            url="https://mirror.example/b",
            status="fetched",
            content_hash="h1",
        )
        note = await store.upsert_research_note(
            "n1",
            session_id,
            source_id=first.id,
            excerpt="quote",
            note="claim",
            claim="claim",
            locator="Section 2",
        )
        await store.save_research_run(
            "run-1",
            session_id,
            stage="research",
            state={"question": "q"},
            preset="deep",
        )
        return first, again, mirror, note, await store.research_run("run-1")

    first, again, mirror, note, state = asyncio.run(scenario())
    assert again.id == first.id and mirror.id == first.id
    assert first.publisher == "Example" and first.published_at == "2024-01-01"
    assert note.locator == "Section 2" and note.claim == "claim"
    assert (
        state is not None
        and state.state == {"question": "q"}
        and state.preset == "deep"
    )


def test_scorer_counts_facts_with_alternative_spellings():
    from evals.research.score import load_questions, score_correctness

    questions = load_questions()
    assert len(questions) == 15
    assert all(q["facts"] and q["good_sources"] for q in questions)
    score, missing = score_correctness(
        "RFC 9114 was published in June 2022.", [["RFC 9114"], ["2022"]]
    )
    assert score == 1.0 and missing == []
    assert json.dumps(questions)


def test_the_eval_runs_the_two_modes():
    # The staged engine (ADR-040) dropped plan review and clarifying, and the
    # eval still passed them, so every question failed before it ran.
    from evals.research.score import parser, pipeline_config

    args = parser().parse_args(["--profile", "p"])
    assert args.preset == "standard"
    with pytest.raises(SystemExit):
        parser().parse_args(["--profile", "p", "--preset", "quick"])

    config = pipeline_config("deep", search_available=True)
    assert config.preset.name == "deep" and config.preset.budget_s == 600
    assert config.style == "detailed" and config.web_search_available
    assert pipeline_config("standard", search_available=False).limited_sources
