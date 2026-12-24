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

The tools research uses are in `../tools/research/`; search providers are in `../search/`.
