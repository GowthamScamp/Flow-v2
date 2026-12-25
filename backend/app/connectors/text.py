"""Mail and chat bodies as plain text, from HTML, with the standard library only.

The model reads text, not markup: a mail's HTML is mostly layout tables, styles
and tracking. ``html_to_text`` keeps the words, line breaks, list items, image
descriptions and link targets, and drops scripts, styles and anything the
sender hid (``display:none``, a text size of 0 and the like), where injected
instructions are most often put. The result is bounded.
"""

from __future__ import annotations

import re
from collections import Counter
from html.parser import HTMLParser

from .base import BODY_CHARS, clip

#: HTML longer than this is cut before it is read.
MAX_HTML_CHARS = 400_000
#: A link's target is shown up to this many characters.
_LINK_CHARS = 160

_SKIP = frozenset(
    {
        "script",
        "style",
        "head",
        "title",
        "noscript",
        "template",
        "svg",
        "math",
        "object",
        "iframe",
        "select",
    }
)
_PARAGRAPH = frozenset(
    {"p", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "table", "ul"}
    | {"ol", "dl", "hr", "figure", "address"}
)
_LINE = frozenset(
    {"div", "section", "article", "header", "footer", "main", "aside", "nav", "tr"}
    | {"dt", "dd", "form", "fieldset", "figcaption", "center", "caption", "li"}
)
_VOID = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta"}
    | {"param", "source", "track", "wbr"}
)
_HIDDEN = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden"
    r"|(?:max-height|opacity)\s*:\s*0(?:\.0+)?(?:px|pt|em|rem|%)?\s*(?:;|!|$)",
    re.IGNORECASE,
)
#: Hidden in Outlook on Windows only.
_OUTLOOK_HIDDEN = re.compile(r"mso-hide\s*:\s*all", re.IGNORECASE)
#: ``font-size: 0``, or the size in ``font: 14px/20px Arial``.
_FONT = re.compile(
    r"(?:^|;)\s*font(?P<size>-size)?\s*:(?P<value>[^;!]*)(?P<important>!\s*important)?",
    re.IGNORECASE,
)
_LENGTH = re.compile(r"(\d*\.?\d+)([a-z]+|%)?")
_SIZE_WORDS = frozenset(
    {"xx-small", "x-small", "small", "medium", "large", "x-large", "xx-large"}
    | {"xxx-large", "initial"}
)
#: Units that count from the size of the text around: nothing stays nothing.
_RELATIVE = frozenset({"em", "%", "ex", "ch"})
#: Characters mail uses to pad previews or hide text: zero widths, soft hyphens.
_INVISIBLE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff\u034f\u00ad\u180e]")
_RUNS = re.compile(r"[ \t\r\f\v]+")
_WHITE = re.compile(r"\s+")
_BLANKS = re.compile(r"\n{3,}")


def _hidden(tag: str, attrs: dict[str, str | None]) -> bool:
    if "hidden" in attrs:
        return True
    style = attrs.get("style") or ""
    if _HIDDEN.search(style):
        return True
    # On a link this marks the button every other program shows, beside a drawn
    # one for Outlook.
    button = tag == "a" and bool(attrs.get("href"))
    return not button and bool(_OUTLOOK_HIDDEN.search(style))


def _no_size(style: str, around: bool) -> bool:
    """Whether text in an element of this style has the size 0. ``around`` is
    whether the text around the element has."""

    none, settled = around, False
    for found in _FONT.finditer(style):
        said = _says_no_size(found["value"], bool(found["size"]), around)
        if said is None or (settled and not found["important"]):
            continue
        none, settled = said, bool(found["important"])
    return none


def _says_no_size(value: str, size_alone: bool, around: bool) -> bool | None:
    """The same for the value of one ``font-size`` or ``font``. None: it sets no size,
    or a browser takes it for a mistake and passes it by."""

    words = re.sub(r"\s*/\s*", "/", value.lower()).split()
    if words in (["inherit"], ["unset"]):
        return around
    for at, word in enumerate(words):
        size = word.partition("/")[0]
        length = _LENGTH.fullmatch(size)
        if size in _SIZE_WORDS:
            none = False
        elif length is None:
            continue
        elif float(length[1]) == 0:
            none = True
        elif length[2] in _RELATIVE:
            none = around
        elif length[2] is None:
            if size_alone:
                return None  # A length needs its unit.
            continue  # A weight: "font: 700 14px Arial".
        else:
            none = False
        # ``font`` needs the name of a font after the size.
        whole = size_alone or len(words) > at + 1 or words == ["initial"]
        return none if whole else None
    return None


class _Text(HTMLParser):
    def __init__(self, limit: int) -> None:
        super().__init__(convert_charrefs=True)
        self._out: list[str] = []
        self._size = 0
        self._limit = limit
        self._skip_tag: str | None = None
        self._skip_depth = 0
        self._links: list[tuple[str | None, int]] = []
        #: The open elements, and whether text in each has the size 0. Mail
        #: builders wrap a whole mail in that and set the real size further in.
        self._open: list[tuple[str, bool]] = []
        self._open_tags: Counter[str] = Counter()
        #: Whether text was dropped for its size since the last link began.
        self._unseen = False
        #: How many line breaks the text ends with, so blocks next to each
        #: other share theirs rather than stack them.
        self._breaks = 0
        #: Whether text was left out for length.
        self.cut = False

    @property
    def text(self) -> str:
        return "".join(self._out)

    def _write(self, text: str) -> None:
        if not text:
            return
        if self._size > self._limit:
            self.cut = self.cut or bool(text.strip())
            return
        self._out.append(text)
        self._size += len(text)
        kept = text.rstrip("\n")
        self._breaks = len(text) - len(kept) if kept else self._breaks + len(text)

    def _break(self, count: int) -> None:
        if self._out and count > self._breaks:
            self._write("\n" * (count - self._breaks))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._skip_tag is not None:
            if tag == self._skip_tag:
                self._skip_depth += 1
            return
        found = dict(attrs)
        if tag in _SKIP or _hidden(tag, found):
            if tag not in _VOID:
                self._skip_tag, self._skip_depth = tag, 1
            return
        if tag not in _VOID:
            around = self._open[-1][1] if self._open else False
            self._open.append((tag, _no_size(found.get("style") or "", around)))
            self._open_tags[tag] += 1
        if tag == "br":
            self._break(1)
        elif tag in _PARAGRAPH:
            self._break(2)
            if tag == "hr":
                self._write("———\n")
        elif tag in _LINE:
            self._break(1)
            if tag == "li":
                self._write("- ")
        elif tag in ("td", "th"):
            self._write(" ")
        elif tag == "img":
            alt = " ".join((found.get("alt") or "").split())
            if alt:
                self._write(f"[{clip(alt, 80)}]")
        elif tag == "a":
            href = (found.get("href") or "").strip()
            keep = href.lower().startswith(("http://", "https://", "mailto:"))
            self._links.append((href if keep else None, len(self._out)))
            self._unseen = False

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if self._skip_tag is not None:
            if tag == self._skip_tag:
                self._skip_depth -= 1
                if self._skip_depth <= 0:
                    self._skip_tag = None
            return
        if self._open_tags[tag]:
            # What was left open inside it ends with it.
            closed = ""
            while closed != tag:
                closed = self._open.pop()[0]
                self._open_tags[closed] -= 1
        if tag in _PARAGRAPH:
            self._break(2)
        elif tag in _LINE:
            self._break(1)
        elif tag == "a" and self._links:
            href, start = self._links.pop()
            if href is None:
                return
            label = " ".join("".join(self._out[start:]).split())
            if not label and self._unseen:
                return
            target = href.removeprefix("mailto:")
            if target and target != label and target not in label:
                self._write(f" <{clip(target, _LINK_CHARS)}>")

    def handle_data(self, data: str) -> None:
        if self._skip_tag is not None:
            return
        # In HTML every run of white space, line breaks too, is one space.
        text = _WHITE.sub(" ", _INVISIBLE.sub("", data))
        if self._open and self._open[-1][1]:
            self._unseen = self._unseen or bool(text.strip())
            return
        if text.strip() or (self._out and not self._breaks):
            self._write(text)


#: Said after a body that was cut for length.
CUT_NOTE = "[The rest is cut: it is longer.]"


def _tidy(text: str, limit: int, *, cut: bool = False) -> str:
    lines = [_RUNS.sub(" ", line).strip() for line in text.split("\n")]
    joined = _BLANKS.sub("\n\n", "\n".join(lines)).strip()
    if len(joined) <= limit and not cut:
        return joined
    return f"{clip(joined, limit)}\n{CUT_NOTE}"


def html_to_text(html: str, limit: int = BODY_CHARS) -> str:
    """The readable text of an HTML body, at most about ``limit`` characters."""

    parser = _Text(limit)
    gave_up = False
    try:
        parser.feed(html[:MAX_HTML_CHARS])
        parser.close()
    except (AssertionError, ValueError):
        # HTMLParser gives up on some broken markup; what it read so far stands,
        # marked as cut so the model knows the body may go on.
        gave_up = True
    cut = gave_up or parser.cut or len(html) > MAX_HTML_CHARS
    return _tidy(parser.text, limit, cut=cut)


def plain_text(text: str, limit: int = BODY_CHARS) -> str:
    """A plain body tidied the same way: one newline style, no padding."""

    cleaned = _INVISIBLE.sub("", text[: limit * 2]).replace("\r\n", "\n")
    return _tidy(
        cleaned.replace("\r", "\n").replace("\xa0", " "),
        limit,
        cut=len(text) > limit * 2,
    )


__all__ = ["CUT_NOTE", "MAX_HTML_CHARS", "html_to_text", "plain_text"]
