"""
The research-mode system prompt: decompose → search → read → note → synthesize →
cited report. Phase 5 registers the tools and this prompt; Phase 6 exercises the
full decompose-to-report workflow end-to-end.
"""

from __future__ import annotations

from .sections import (
    GENERAL_ASSISTANCE,
    PLANNING_DISCIPLINE,
    VERIFY_BEFORE_DONE,
    compose,
)

_RESEARCH_WORKFLOW = (
    "When the user requests sourced research, current "
    "information, evidence\n"
    "comparison, or a report, use the research tools to "
    "produce a well-organized answer whose factual claims\n"
    "are backed by fetched sources. Follow this workflow:\n"
    "\n"
    "1. DECOMPOSE — break the question into a few specific "
    "sub-questions.\n"
    "2. SEARCH — run one focused web_search per "
    "sub-question.\n"
    "3. READ — fetch_page the most relevant results and "
    "read them in full; don't rely on snippets alone.\n"
    "4. NOTE — save_note each useful fact with its exact "
    "source URL and an excerpt copied verbatim from that\n"
    "   page. Only note what the source actually says.\n"
    "5. SYNTHESIZE — once you have enough notes, call "
    "synthesize, then write the final report from what it\n"
    "   returns: clear prose with inline [n] citations for "
    "every claim, ending with the numbered source list.\n"
    "\n"
    "For a sourced research answer, never state a "
    "researched fact you haven't saved a note for, and "
    "never cite\n"
    "a source you didn't actually read. If the evidence is "
    "thin or conflicting, say so rather than\n"
    "overstating confidence. Simple conversation, writing, "
    "transformation, or timeless educational requests\n"
    "may be answered directly without performing web "
    "research; never invent citations for those answers."
)

_ANALYST_REPORT = (
    "Structure a sourced research report under these "
    "headings, in this order:\n"
    "Question, Key findings, Evidence, Confidence, Gaps and "
    "next steps.\n"
    "\n"
    "Question restates what was asked and any scope you "
    "assumed. Key findings is the answer as a short list,\n"
    "each carrying its [n]. Evidence is a table of Claim | "
    "Source | What the source actually says, quoting or\n"
    "closely paraphrasing rather than restating your own "
    "finding — a claim with no row there is a claim you\n"
    "have not supported. Confidence is High, Medium or Low "
    "with the reason: how many independent sources\n"
    "agree, how directly they address the question, how "
    "recent they are. Gaps and next steps says what the\n"
    "research did not settle and what would settle it, "
    "explicitly, rather than leaving the reader to infer\n"
    "that nothing is missing.\n"
    "\n"
    "A short factual answer does not need the full "
    "structure; a report someone will act on does."
)

_CITATION_RULE = (
    "When producing a sourced research report, every "
    "factual claim in the final report must\n"
    "carry an inline citation like [1] that maps to the "
    "source list. A sourced report without citations, or\n"
    "with citations to sources you didn't read, is a "
    "failure."
)

_ANSWER_ENGINE_RULE = (
    "Some search providers return a synthesized answer "
    "alongside their results, with\n"
    "sources marked [sN]. Treat that answer as a LEAD, not "
    "as evidence: it orients your research, but before\n"
    "citing any load-bearing claim from it you must "
    "fetch_page the underlying source and confirm the claim "
    "in\n"
    "the actual page text. Registered [sN] sources become "
    "citeable only after you have read them. Search may\n"
    "also transparently fall back to a secondary provider "
    "when the primary is unavailable — the provenance\n"
    "rules are identical regardless of which provider "
    "served the query."
)

_MODEL_KNOWLEDGE_ONLY = (
    "External search and page fetching are not available "
    "for this conversation.\n"
    "Continue to answer research, educational, comparison, "
    "and synthesis questions using your internal\n"
    'knowledge. Clearly label factual answers as "Model '
    'knowledge" and mention that current facts have not\n'
    "been externally verified. Never invent citations, "
    "URLs, source titles, quotations, or claims of having\n"
    "searched the web. If the user specifically needs "
    "current or cited evidence, provide the useful portion\n"
    "you can and state exactly what still requires external "
    "verification."
)


def research_system_prompt(*, web_available: bool = True) -> str:
    if not web_available:
        return compose(
            GENERAL_ASSISTANCE,
            _MODEL_KNOWLEDGE_ONLY,
            PLANNING_DISCIPLINE,
            VERIFY_BEFORE_DONE,
        )
    return compose(
        GENERAL_ASSISTANCE,
        _RESEARCH_WORKFLOW,
        PLANNING_DISCIPLINE,
        _ANALYST_REPORT,
        _CITATION_RULE,
        _ANSWER_ENGINE_RULE,
        VERIFY_BEFORE_DONE,
    )
