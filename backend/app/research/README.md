# backend/app/research

The research engine (ADR-040, depth set by the work in ADR-058). **Standard** does moderate
research: up to three searches, the best four pages read in full, and a cited answer. **Deep**
plans four to six sub-questions, reads up to 12 pages in full, fills gaps in up to three rounds
and writes a sectioned report. The clock is only a ceiling for a slow local model (240 s and
600 s), and no time is shown to the user.

| Module         | What it does                                                                     |
| -------------- | -------------------------------------------------------------------------------- |
| `pipeline.py`  | A question in, a cited answer out: routing, accounting, resume                   |
| `engine.py`    | The staged engine for Standard and Deep                                          |
| `presets.py`   | What each mode does, and the second each stage must end by                       |
| `clock.py`     | The run's clock and `run_stage`, which gives every stage a fallback              |
| `earlier.py`   | The chat above a question, so that "research this further" is understood         |
| `router.py`    | Intake and routing, and Deep's plan                                              |
| `gate.py`      | The web gate and ranking, without a model                                        |
| `evidence.py`  | Evidence as a ledger of claims tied to numbered sentences                        |
| `writer.py`    | Writing with `[E#]` tags mapped to citations, and the check of numbers and dates |
| `verify.py`    | Splits a report into cited claims for the citation index and the eval            |
| `text.py`      | Words and sentences in any language, for ranking and quoting without a model     |
| `quality.py`   | Source quality: URL identity, authority, recency and rank                        |
| `sources.py`   | The user's site and date rules for one run                                       |
| `scholarly.py` | Key-free sources: arXiv, OpenAlex, Semantic Scholar and Wikipedia                |
| `web.py`       | Reading the web politely: identity, pacing, robots.txt and a cache               |
| `prompts.py`   | The prompts the stages share                                                     |

Research is turned on and off in the middle of a task, so a question may lean on any turn before
it. The stages see one question and no conversation: the router first writes it out in full, from
the words of the chat (never from its tool results), and only when it points back at something. The
task's own model does that; a separate worker model never sees the chat. What it writes is checked
against the user's words (`is_still_asked`), since a small model may answer or stray. The run keeps
both: what the user typed, and the question in full.

The tools research uses are in `../tools/research/`; search providers are in `../search/`.

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_research_engine.py backend/tests/test_research_pipeline.py
```

More tests: `test_research_depth.py` in `backend/tests/`.

[Up: backend/app](../README.md) · [Architecture: research](../../../docs/ARCHITECTURE.md#research)
