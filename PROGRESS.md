# Progress — production overhaul

Spec: [docs/OVERHAUL_SPEC.md](docs/OVERHAUL_SPEC.md). Plan: [PLAN.md](PLAN.md). Issues: [AUDIT.md](AUDIT.md).
Decisions: [docs/DECISIONS.md](docs/DECISIONS.md). Branch: `overhaul/production` (local commits only, never pushed).

Read this file first after any break or context compaction.

## Current phase

**Phase 0 — Discovery and audit: complete, waiting for approval.** Phase 1 starts only after AUDIT.md and
PLAN.md are approved.

## Phase 0 checklist

- [x] 0.1 Branch `overhaul/production`; deleted `.github/workflows/*` restored; secret scan (415 files) passed;
      baseline committed as `9f312a2` (backend), `9247900` (frontend), `fbb6dce` (desktop + docs).
- [x] 0.2 Spec saved once to `docs/OVERHAUL_SPEC.md` (the two copies in `PROMPT.md` are identical);
      previous plan archived to `docs/history/2.1-three-mode-plan.md`. `PROMPT.md` stays untracked.
- [x] 0.3 Clean install from the README in a fresh clone at a path with spaces: dependencies install
      (venv 17 s, pip 205 s, npm ci 47 s + 7 s); the clone URL is wrong (B-001) and `npm start` shows
      `{"detail":"Not Found"}` because nothing builds the frontend (B-002).
- [x] 0.4 Every CI check run locally (AUDIT.md section 3): tests green (backend 796/4 skipped, frontend 463);
      API contracts were stale (B-004, fixed in `355dc51`); dependency audits fail (B-005–B-008).
- [x] 0.5 Playwright harness in `e2e/` (scripted model + search fakes, per-run data dir). Screenshot + console
      pass: 272 captures (34 screens × 360/768/1280/1920 × light/dark), all reached, **0 console problems**;
      Electron pass green (boot, onboarding, chat, diagnostics, backend stops on quit); 5 reproductions
      confirm B-009/010/011/012/019. Harness needed bounded timeouts, independent per-size tests and a
      keep-awake request (Windows suspended one attempt mid-run).
- [x] 0.6 Graphify evaluated: Python 3.14 install OK; full index ~55 s for pydantic (178k LOC) and excalidraw
      (194k LOC); `update` 50–98 s; library `extract()` warm re-resolution ~133 s; all required languages parse.
      Recommendation: graphify per-file parsers + our own incremental index (ADR-003).
- [x] 0.7 AUDIT.md (47 defects: 3 P0, 8 P1, 22 P2, 14 P3; 81 gap rows), PLAN.md (ordered tasks with sizes,
      risks, recommendations), docs/DECISIONS.md (ADR-001 – ADR-009). **Stopped for approval.**

## Phase 0 result

Phase 0 is complete. Phase 1 starts when AUDIT.md and PLAN.md are approved.

## Hand-off

The remaining work (Phases 1–9, 81 tasks) is written up for execution in [remaining_work.md](remaining_work.md):
open decisions with safe defaults, rules, commands, environment gotchas, every task with acceptance criteria,
and the defect register.

## Next (after approval)

Phase 1 in PLAN.md order, starting with 1.0 — the security patch (Electron ≥ 43.5.0, pypdf ≥ 6.19.0,
urllib3 ≥ 2.8.0), because B-005–B-007 are P0.

## Decisions

Full records in [docs/DECISIONS.md](docs/DECISIONS.md):

- ADR-001 desktop only — *proposed*
- ADR-002 keep CodeMirror 6 — accepted
- ADR-003 hybrid graph engine (graphify per-file parsers + our incremental index) — *proposed*
- ADR-004 Sigma.js + graphology renderer — *proposed*
- ADR-005 should-haves in scope (chat web tools, canvas, projects; MCP deferred) — accepted
- ADR-006 live verification on Ollama + OpenRouter, fixtures for the rest — accepted
- ADR-007 Anthropic model defaults — *proposed*
- ADR-008 version control during the overhaul — accepted
- ADR-009 e2e harness — accepted

## Blockers

Waiting for your approval of AUDIT.md and PLAN.md (spec checkpoint after Phase 0), and answers to the
questions at the end of the Phase 0 checkpoint message.
