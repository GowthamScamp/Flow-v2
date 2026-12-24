"""Words and sentences in any language, for the ranking and quoting done by code.

Research picks sources and sentences without a model wherever it can, by the
words a question and a page share. Counting only ``a-z`` words made that zero
for a question in Russian, Hindi, Tamil, Arabic or Chinese: no sentence fitted,
so a run that had found good pages reported that nothing could be quoted.

English text gives exactly what the plain ``[a-z0-9]`` patterns gave.
"""

from __future__ import annotations

import re
import unicodedata

#: Signs that are part of a word but that ``\\w`` leaves out: accents written
#: apart, Hebrew and Arabic points, and the vowel signs of the Indic scripts
#: (whose full stops, the dandas, are not among them).
WORD_MARKS = (
    "\u0300-\u036f\u0483-\u0489\u0591-\u05bd\u05bf\u05c1\u05c2\u05c7"
    "\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06dc\u06df-\u06e8\u06ea-\u06ed"
    "\u0900-\u0963\u0966-\u0dff\u0e31-\u0e4e\u0eb1-\u0ece\u0f71-\u0f84"
    "\u102b-\u103e\u17b4-\u17d3\u200c\u200d"
)
#: Scripts written without spaces between words, and Korean, whose words carry
#: their particles: two pages share pairs of characters there, not whole runs.
_UNSPACED = (
    "\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf"
    "\u4e00-\u9fff\uac00-\ud7a3\uf900-\ufaff\U00020000-\U0003134f"
)
_ASCII_WORD = re.compile(r"[a-z0-9]+")
_RUN = re.compile(rf"(?:[^\W_]|[{WORD_MARKS}])+")
_SEGMENT = re.compile(rf"[{_UNSPACED}]+|[^{_UNSPACED}]+")
_UNSPACED_CHAR = re.compile(rf"[{_UNSPACED}]")
#: A character that is a syllable or a whole word: Chinese, Japanese, Korean.
_SYLLABLE = re.compile(
    "[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7a3\uf900-\ufaff"
    "\U00020000-\U0003134f]"
)
_ACCENTS = re.compile(r"[\u0300-\u036f]+")


def words(text: str, shortest: int = 3) -> list[str]:
    """The lower-case words of ``text`` at least ``shortest`` long, without
    their accents; pairs of characters where words are not set apart."""

    lowered = text.lower()
    if lowered.isascii():
        return [word for word in _ASCII_WORD.findall(lowered) if len(word) >= shortest]
    plain = unicodedata.normalize(
        "NFC", _ACCENTS.sub("", unicodedata.normalize("NFD", lowered))
    )
    found: list[str] = []
    for run in _RUN.findall(plain):
        for part in _SEGMENT.findall(run):
            if not _UNSPACED_CHAR.match(part):
                if len(part) >= shortest:
                    found.append(part)
            elif len(part) == 1:
                found.append(part)
            else:
                found.extend(part[at : at + 2] for at in range(len(part) - 1))
    return found


def comparable(question: str, text: str) -> bool:
    """Whether shared words can say anything about the two at all: a question
    in Tamil and a page in English share none, however well it answers."""

    asked = {word.isascii() for word in words(question)}
    found = {word.isascii() for word in words(text)}
    return not asked or not found or bool(asked & found)


def reading_length(text: str) -> int:
    """``len``, counting a Chinese, Japanese or Korean character as three: a
    sentence says in fifteen of them what takes forty-five letters in English."""

    return len(text) + 2 * len(_SYLLABLE.findall(text))


def _capitals() -> str:
    """Upper-case letters outside ASCII (accented Latin, Greek, Cyrillic,
    Armenian), then the letters of scripts that have no case."""

    cased = "".join(
        chr(code)
        for code in range(0xC0, 0x590)
        if chr(code).isalpha() and not chr(code).islower()
    )
    return cased + "\u05d0-\u109f\u10d0-\u10ff\u1200-\u18ff\u3040-\u9fff\uac00-\ud7a3"


#: Where a sentence ends in text that is not English, to be joined with a
#: caller's own English rule: a full stop before a capital outside ASCII, a
#: danda or an Arabic mark before a space, and a CJK full stop anywhere, unless
#: a closing quote or a citation belongs to it.
OTHER_SENTENCE_ENDS = (
    rf"(?<=[.!?\u2026])\s+(?=[\"'(\[\u00ab\u201c\u201e]?[{_capitals()}])"
    r"|(?<=[\u0964\u0965\u061f\u06d4])\s+"
    r"|(?<=[\u3002\uff01\uff1f])(?![\u300d\u300f\u201d\u2019\uff09)\]]|\s*\[|$)"
    r"|(?<=[\u3002\uff01\uff1f][\u300d\u300f\u201d\u2019\uff09])(?!\s*\[|$)"
)
#: The marks a sentence can end in, for a character class.
SENTENCE_MARKS = ".!?\u2026\u3002\uff01\uff1f\u0964\u0965\u061f\u06d4"

__all__ = [
    "OTHER_SENTENCE_ENDS",
    "SENTENCE_MARKS",
    "WORD_MARKS",
    "comparable",
    "reading_length",
    "words",
]
