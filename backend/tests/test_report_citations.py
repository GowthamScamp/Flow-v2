"""A report's sources as BibTeX and RIS, for reference managers."""

from __future__ import annotations

from app.reports import CitedSource, listed_sources, render_bibtex, render_ris

REPORT = """## Key findings

- Rust 1.0 shipped in 2015 [1].

## Sources

[1] Rust history — Rust Blog · 2015-05-15 · official documentation. <https://blog.rust-lang.org/2015/05/15/Rust-1.0.html>

[2] Meeting notes — your file.

[3] A title — with a dash — web. <https://example.org/a>
"""


def test_the_report_source_list_is_parsed_back():
    one, two, three = listed_sources(REPORT)
    assert (one.number, one.title, one.published) == (1, "Rust history", "2015-05-15")
    assert one.url == "https://blog.rust-lang.org/2015/05/15/Rust-1.0.html"
    assert (two.title, two.kind, two.url) == ("Meeting notes", "file", None)
    assert three.title == "A title — with a dash"
    assert listed_sources("# No sources here\n") == []


PAPER = CitedSource(
    number=1,
    title="Attention Is All You Need",
    url="https://arxiv.org/abs/1706.03762",
    kind="paper",
    authors=("Ashish Vaswani", "Noam Shazeer"),
    publisher="NeurIPS",
    published="2017-06-12",
    accessed="2026-10-18",
)
PAGE = CitedSource(
    number=2,
    title="50% off: R&D_notes {draft} #1 ~ ^",
    url="https://example.org/a?b=1&c=%20",
    published="2024",
    accessed="2026-10-18",
)
FILE = CitedSource(number=3, title="notes.txt", kind="file")


def test_bibtex_entries_by_kind_with_specials_escaped():
    bib = render_bibtex([PAPER, PAGE, FILE])
    assert "@article{vaswani2017_1," in bib
    assert "  author = {Ashish Vaswani and Noam Shazeer}," in bib
    assert "  journal = {NeurIPS}," in bib and "  year = {2017}," in bib
    assert "@misc{off2024_2," in bib
    assert (
        r"  title = {{50\% off: R\&D\_notes \{draft\} \#1 \textasciitilde{} "
        r"\textasciicircum{}}},"
    ) in bib
    # Addresses stay verbatim for the url package.
    assert "  url = {https://example.org/a?b=1&c=%20}," in bib
    assert "  urldate = {2026-10-18}," in bib
    assert "  note = {Accessed 2026-10-18}" in bib
    assert (
        "@misc{notes_3,\n  title = {{notes.txt}},\n  note = {Provided by the user}\n}"
    ) in bib
    assert bib.count("@") == 3 and bib.endswith("}\n")
    assert render_bibtex([]) == ""


def test_ris_records_by_kind():
    ris = render_ris([PAPER, PAGE, FILE])
    paper, page, file = ris.rstrip("\n").split("\n\n")
    assert paper.splitlines() == [
        "TY  - JOUR",
        "TI  - Attention Is All You Need",
        "AU  - Ashish Vaswani",
        "AU  - Noam Shazeer",
        "JO  - NeurIPS",
        "PY  - 2017",
        "DA  - 2017/06/12",
        "UR  - https://arxiv.org/abs/1706.03762",
        "Y2  - 2026/10/18",
        "ER  - ",
    ]
    assert page.startswith("TY  - ELEC\n") and "PY  - 2024" in page
    assert "DA  - " not in page
    assert file.splitlines() == [
        "TY  - GEN",
        "TI  - notes.txt",
        "N1  - Provided by the user",
        "ER  - ",
    ]
    assert render_ris([]) == ""


def test_titles_with_line_breaks_stay_on_one_line():
    source = CitedSource(number=1, title="Line one\nline two")
    assert "TI  - Line one line two" in render_ris([source])
    assert "{{Line one line two}}" in render_bibtex([source])
