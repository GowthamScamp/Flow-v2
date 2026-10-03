"""FallbackSearchProvider: ordering, health memory, and answer pass-through."""

from __future__ import annotations

import asyncio

import pytest

from app.search.base import SearchError, SearchResponse, SearchResult
from app.search.fallback import FallbackSearchProvider


class _Fake:
    def __init__(self, name: str, *, fail: bool = False) -> None:
        self.name = name
        self.fail = fail
        self.calls = 0

    async def search(self, query: str, *, max_results: int = 5):
        self.calls += 1
        if self.fail:
            raise SearchError(f"{self.name} down")
        return [
            SearchResult(
                title=self.name, url=f"https://{self.name}.example", snippet=""
            )
        ]


class _FakeAnswer(_Fake):
    async def search_with_answer(self, query: str, *, max_results: int = 5):
        self.calls += 1
        if self.fail:
            raise SearchError(f"{self.name} down")
        return SearchResponse(
            results=[
                SearchResult(
                    title=self.name, url=f"https://{self.name}.example", snippet=""
                )
            ],
            answer=f"answer from {self.name}",
            provider_name=self.name,
        )


def test_uses_first_provider_when_healthy():
    first, second = _Fake("first"), _Fake("second")
    chain = FallbackSearchProvider([first, second])
    results = asyncio.run(chain.search("q"))
    assert results[0].title == "first"
    assert second.calls == 0
    assert chain.name == "auto:first"
    assert chain.consume_switch() is None


def test_falls_through_and_reports_switch():
    first, second = _Fake("first", fail=True), _Fake("second")
    chain = FallbackSearchProvider([first, second])
    results = asyncio.run(chain.search("q"))
    assert results[0].title == "second"
    assert chain.name == "auto:second"
    assert chain.consume_switch() == ("first", "second")
    # One-shot: consumed.
    assert chain.consume_switch() is None


def test_cooldown_skips_failed_provider_then_retries(monkeypatch):
    now = {"t": 0.0}

    def fake_monotonic() -> float:
        return now["t"]

    monkeypatch.setattr("app.search.fallback.time.monotonic", fake_monotonic)
    first, second = _Fake("first", fail=True), _Fake("second")
    chain = FallbackSearchProvider(
        [first, second], failure_threshold=2, cooldown_seconds=100
    )

    asyncio.run(chain.search("q"))  # failure 1, still eligible next time
    asyncio.run(chain.search("q"))  # failure 2 -> cooldown starts
    calls_after_threshold = first.calls
    asyncio.run(chain.search("q"))  # inside cooldown: first is skipped
    assert first.calls == calls_after_threshold

    now["t"] = 200.0  # past cooldown
    asyncio.run(chain.search("q"))
    assert first.calls == calls_after_threshold + 1


def test_success_resets_failure_count():
    flaky, backup = _Fake("flaky", fail=True), _Fake("backup")
    chain = FallbackSearchProvider([flaky, backup], failure_threshold=2)
    asyncio.run(chain.search("q"))
    flaky.fail = False
    asyncio.run(chain.search("q"))
    assert chain.name == "auto:flaky"
    assert chain.consume_switch() == ("backup", "flaky")


def test_all_failed_raises_aggregate():
    chain = FallbackSearchProvider([_Fake("a", fail=True), _Fake("b", fail=True)])
    with pytest.raises(SearchError, match=r"a: a down.*b: b down"):
        asyncio.run(chain.search("q"))


def test_answer_passthrough_and_downgrade():
    answerer = _FakeAnswer("answerer")
    plain = _Fake("plain")
    chain = FallbackSearchProvider([answerer, plain])
    response = asyncio.run(chain.search_with_answer("q"))
    assert response.answer == "answer from answerer"

    answerer.fail = True
    response = asyncio.run(chain.search_with_answer("q"))
    assert response.answer is None
    assert response.provider_name == "plain"
    assert response.results[0].title == "plain"


def test_requires_at_least_one_provider():
    with pytest.raises(ValueError):
        FallbackSearchProvider([])
