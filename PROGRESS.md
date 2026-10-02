# Progress — production overhaul

Spec: [docs/OVERHAUL_SPEC.md](docs/OVERHAUL_SPEC.md). Plan: [PLAN.md](PLAN.md). Issues: [AUDIT.md](AUDIT.md).
Decisions: [docs/DECISIONS.md](docs/DECISIONS.md). Branch: `overhaul/production` (local commits only, never pushed).

Read this file first after any break or context compaction.

## Current phase

**Phase 0 — Discovery and audit.** Ends with a stop: Phase 1 starts only after AUDIT.md and PLAN.md are approved.

## Phase 0 checklist

- [x] 0.1 Branch `overhaul/production`; deleted `.github/workflows/*` restored; secret scan (415 files) passed;
      baseline committed as `9f312a2` (backend), `9247900` (frontend), `fbb6dce` (desktop + docs).
- [x] 0.2 Spec saved once to `docs/OVERHAUL_SPEC.md` (the two copies in `PROMPT.md` are identical);
      previous plan archived to `docs/history/2.1-three-mode-plan.md`. `PROMPT.md` stays untracked.
- [ ] 0.3 Clean install from the README into a fresh clone; record every step and failure.
- [ ] 0.4 Run every existing check and record the results.
- [ ] 0.5 Playwright screenshot + console pass (360/768/1280/1920 × light/dark) and an Electron pass.
- [ ] 0.6 Graphify evaluation and benchmark (~100k LOC repo, incremental update, Python 3.14).
- [ ] 0.7 AUDIT.md, PLAN.md, docs/DECISIONS.md, questions → stop.

## Decisions so far

Recorded in full in docs/DECISIONS.md once written. Agreed during planning (2026-10-02):
keep CodeMirror 6 (no Monaco); should-haves in scope = chat web search/fetch, canvas, projects; MCP client deferred;
live verification with local Ollama and OpenRouter (your key, entered in Settings); everything else on recorded fixtures.

## Blockers

None.
