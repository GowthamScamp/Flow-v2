"""Addresses that carry what a chat has read, and the ordinary ones that do not."""

from __future__ import annotations

import pytest

from app.access.taint import Taint
from app.tools.browser.addresses import carries_data

SITE = "https://site.example.net"


def _taken(url: str, *, private: bool = False, user: str = "", link: str = "") -> bool:
    links = {link} if link else set()
    found = carries_data(url, user_text=user, links=links, private=private)
    return found is not None


@pytest.mark.parametrize(
    "url",
    [
        f"{SITE}/?d=asha@example.com",
        f"{SITE}/?d=the%20code%20is%20ready",
        f"{SITE}/the%20code%20is%20ready.png",
        f"{SITE}/#the%20code%20is%20ready",
        f"{SITE}/{'aGVsbG8gd29ybGQ' * 4}",
        f"{'ab12' * 13}.example.net/".join(("https://", "")),
        f"{SITE}/?{'&'.join(f'a{n}=chunk{n}' for n in range(20))}",
    ],
)
def test_text_in_an_address_is_data_after_any_page(url: str) -> None:
    assert _taken(url)


@pytest.mark.parametrize(
    "url",
    [
        SITE,
        f"{SITE}/news/2026/12/how-to-make-bread-at-home-without-any-special-tools",
        f"{SITE}/watch?v=dQw4w9WgXcQ&t=42",
        f"{SITE}/item/1234567890?page=2&lang=en",
        "https://medium.com/@someone/a-title-1a2b3c4d5e6f",
        "https://www.google.com/search?q=what+is+the+best+bread",
        "https://en.wikipedia.org/wiki/Bread_(disambiguation)",
    ],
)
def test_ordinary_links_are_not(url: str) -> None:
    assert not _taken(url)


def test_once_something_private_was_read_any_value_counts() -> None:
    for url in (f"{SITE}/?d=4417-secret", f"{SITE}/?v=dQw4w9WgXcQ"):
        assert not _taken(url)
        assert _taken(url, private=True)
        assert not _taken(url, private=True, link=url)
        assert not _taken(url, private=True, user=f"look at {url}")
    # The user's own words, and what only says how to show a page.
    assert not _taken(f"{SITE}/find?q=red+shoes", private=True, user="find Red shoes")
    assert not _taken(f"{SITE}/list?page=3&lang=en&sort=true", private=True)
    assert not _taken(f"{SITE}/about/team", private=True)


@pytest.mark.parametrize("odd", ["http://[your-server]:8080/", "http://[::1", "x"])
def test_an_odd_link_on_a_page_stops_nothing(odd: str) -> None:
    good = f"{SITE}/?d=4417-secret"
    taint = Taint()
    taint.saw_links(f"See {odd} and {good}")
    links = taint.links | {odd}
    assert carries_data(good, user_text="", links=links, private=True) is None
    other = f"{SITE}/?d=5528-secret"
    assert carries_data(other, user_text="", links=links, private=True)
    assert carries_data(odd, user_text="", links=links, private=True) is None


def test_after_something_private_a_long_part_of_the_address_counts_too() -> None:
    said = "correct-horse-battery-staple"
    host = f"https://{said}.example.net/"
    for url in (f"{SITE}/x/{said}", host):
        assert not _taken(url)
        assert _taken(url, private=True)
        # Also on a site it was on before: the page that asks for it may be there.
        assert _taken(url, private=True, link=f"{SITE}/x")
        assert not _taken(url, private=True, link=url)
        assert not _taken(url, private=True, user=f"open {url}")
    assert not _taken(f"{SITE}/docs/library/asyncio-task.html", private=True)


def test_a_known_address_with_something_added_is_another_one() -> None:
    link = f"{SITE}/page"
    assert not _taken(f"{SITE}/page/", private=True, link=link)
    assert _taken(f"{SITE}/page?d=4417-secret", private=True, link=link)
    assert _taken(f"{SITE}/page#the%20code%20is%20ready", link=link)


def test_a_chat_knows_what_was_private_and_which_links_it_saw() -> None:
    taint = Taint()
    taint.mark("page", SITE)
    assert not taint.private
    taint.mark("file", "budget.xlsx")
    assert taint.private
    taint.saw_links(f"Read ({SITE}/a?b=c), or {SITE}/d. No link: http:// here")
    assert taint.links == {f"{SITE}/a?b=c", f"{SITE}/d"}
