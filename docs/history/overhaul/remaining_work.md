# Remaining work — CODE_CHAT (Flow) production overhaul

> **Strategy update (2026-10-05):** The owner requests implementation first across all nine phases,
> followed by consolidated testing. Keep incremental syntax/types/contracts/formatting/secret checks
> and required design measurements. All 81 task criteria remain authoritative. PROGRESS.md separates
> implemented work awaiting verification from checked, evidence-backed completion.

> **Execution update (2026-10-03):** The owner approved the complete Windows production-readiness plan
> and requested implementation with per-task cross-checks against this file. PLAN.md's approved execution
> section controls dependency ordering; the 81 task IDs and acceptance criteria below remain authoritative.
> PROGRESS.md records current verification, and AUDIT.md records defect closure. The old Phase 0 approval
> checkpoint is satisfied. Tailwind 4 migration is approved as part of 1.0. License remains undecided;
> no push is authorized; the US$5 total OpenRouter cap remains in force.

Verified execution checkpoints (details and commands in PROGRESS.md):

Implementation awaiting final verification: **2.7 tool runtime** and **2.8 context management**. Each acceptance checkbox remains
unchecked until the decision, safety, persistence and UI scenarios pass in the consolidated test phase.

- [x] **1.0** — security patch, audits, Windows artifacts/fuses/smokes and renderer screenshot audit (7911758).
- [x] **1.10** — migration ledger/backups, WAL recovery, retention, future-version refusal and failure rollback.
- [x] **1.1** — fresh setup with spaces, automatic missing-renderer build and real Electron flow verified.
- [x] **1.2** — strict mypy on 121 app modules (Windows/Linux paths), TS app/config checks and regressions pass.
- [x] **1.3** — separate mechanical commit, full lint/format/types, all seven installed hooks,
  809 backend tests, 463 frontend tests, real Electron flow and dependency audits pass.
- [ ] **1.4** — local record/replay, five live Ollama/five synthetic OpenRouter fixtures,
  network-denied replay and coverage reports verified; live OpenRouter capture remains pending.
  Latest full gate: backend 819/4 existing privilege skips; frontend 463; details in PROGRESS.md.
- [x] **1.5** — CI definitions and local Windows verification (2026-10-04): actionlint,
  shared source/isolated-release gates, scripted Chat/Code browser tests, separate Electron
  project, audits and Windows package rebuild/checksums/fuses/boot smokes pass. Hosted
  CI execution and native Linux remain explicit unverified prerequisites; no push or tag.
- [x] **1.6** — frozen typed configuration, startup validation and complete environment template;
  implicit mock fallback removed. 42 new Python and three native regressions pass; full
  gate 861 backend/4 existing skips, 463 frontend, browser and real Electron acceptance pass.
- [x] **1.7** — existing logging, REST/WS errors, health/operation failures and audit
  exports redact planted credentials; native/vLLM chunk boundaries are covered.
  Backend 876/4 existing skips, frontend 463, types/build/contracts/browser/Electron pass.
  Additional ZIP/native save redaction is verified under 1.9 below.
- [x] **1.8** — structured REST errors/request IDs/security headers, generated error-code
  registry, specific provider wire codes, observed cleanup failures and isolated renderer
  recovery verified. Backend 886/4 existing skips, frontend 470, browser and Electron pass.
  A draft-to-session remount regression was caught and fixed before final acceptance.
- [x] **1.9** — correlated rotating JSON logs, exact Proactor reset filtering and
  bounded redacted diagnostics ZIP/native save verified. Backend 894/4 existing skips,
  frontend 472, 18 native helpers, browser and actual Electron export pass. ZIP records
  remain valid JSON; the planted native-log credential is absent. Source acceptance
  passes; final frozen package integration remains task 8.4.
- [x] **2.1** — typed text/image/PDF parts, reasoning/tool/stop/cache controls,
  typed redacted failures and backed-up schema v9 verified. Old IDs/literal text
  and multipart content survive upgrades and corrupt/downgraded stamp repair.
  Missing/malformed usage stays unknown at the adapter seam; cache counts retain
  reported zero. 936 backend/4 existing skips, 473 frontend, 18 native helpers,
  Windows/Linux typing, full source gate and browser persistence (20.5 s) pass.
  Public attachment resolution/UI, capability gating and cumulative accounting
  retain their own 4.4/2.4/2.9 acceptance gates.

- [x] **2.5** — shared full-jitter retry policy, exact status classification,
  capped seconds/date/millisecond headers, permanent-error guards and cancellation
  verified. 124 new cases; full gate 1,060 backend/4 existing skips, 473 frontend,
  Windows/Linux typing and both browser scenarios pass. Retry-card UI remains 3.7.

- [x] **2.2** — native Anthropic SSE, signed/redacted thinking tool continuation,
  image/PDF input, cache usage/breakpoints, bounded model pagination and counting;
  Settings/onboarding/credential/headless integration verified offline. Full gate:
  1,104 backend/4 existing skips, 477 frontend, browser and real Electron acceptance
  pass with zero recorded application console problems. Live Anthropic: not run,
  no key. Model capability persistence/control gating remains 2.4.

- [ ] **2.3** — generic compatible endpoints locally verified; required live OpenRouter
      check remains unavailable. Archived profiles retain their state. Details in PROGRESS.md.
- [x] **2.4** — endpoint/model-scoped capabilities, discovered limits, safe pricing and
      reasoning defaults persist through backed-up settings v11. Unknown controls remain hidden;
      known unsupported inputs fail before inference. Final source gate: 1,163 backend tests / four
      existing skips, 481 frontend tests and browser acceptance pass; details in PROGRESS.md.

- [x] **2.6** — partial text survives Stop/failure/reload and remains in follow-up context;
  typed failures stay failed. Backed-up transcript v10, memoized Markdown blocks, debounced
  highlighting and ID subscriptions verified. Final gate: 1,179 backend / four existing skips,
  488 frontend, five browser scenarios and real Windows Electron acceptance pass. Synthetic
  provider-reported 20k-token final measurement: 39.3 FPS average, p95 33.4 ms. Details in PROGRESS.md.

This is the hand-off for the coding agent that finishes the production overhaul. It is self-contained: read it
top to bottom once, then work task by task. Everything here is derived from the Phase 0 audit carried out on
2026-10-02 and recorded in the repository.

- **Repository:** `C:\Users\Gowtham\Documents\APP\Projects\CODE_CHAT` (Windows 11, PowerShell 5.1).
- **Remote:** `origin` = `https://github.com/GowthamScamp/Orion-Studio.git`.
- **Branch:** `overhaul/production`. Phase 0 finished at commit `712c441`.
- **Product name in the UI:** "Flow", version 2.1.3. The folder is CODE_CHAT; the repo is Orion-Studio.

---

## 1. Status

| Phase | Name | State | Tasks |
| ----- | ---------------------------------- | -------------------------------------------------------------------------- | ----- |
| 0 | Discovery & audit | **Done** (`712c441`) | — |
| 1 | Foundations | **Done**; 1.4 live OpenRouter recordings need credit (owner) | 11 |
| 2 | Shared core | **Done**; 2.3 live OpenRouter check needs credit (owner) | 9 |
| 3 | App shell, design system, UI sweep | **Done** | 8 |
| 4 | Chat mode | **Done** | 12 |
| 5 | Code mode | **Done** (MCP client deferred, ADR-005) | 12 |
| 6 | Graphify (code graph) | **Done** | 8 |
| 7 | Research mode | **Done**; 7.1/7.10 eval runs need a live model (owner) | 10 |
| 8 | Hardening | **Done**; LICENSE is the owner's decision (B-029) | 5 |
| 9 | Final verification | **Done** (2026-10-11; final review 2026-10-13) | 6 |

**Status (2026-10-13): every task is implemented and its acceptance criteria are tested,** except the items
that need the owner: a LICENSE, live OpenRouter and research-eval runs (no credit), a push for hosted CI, and a
signing certificate. See [docs/FINAL_REPORT.md](FINAL_REPORT.md). The rest of this file is the original
execution brief, kept as written; [AUDIT.md](../../../AUDIT.md) is the live defect register (B-001 – B-065).

### Read these first (all in the repo)

| File | What it gives you |
| ----------------------- | ----------------------------------------------------------------------------------------------------------------- |
| `docs/OVERHAUL_SPEC.md` | The full product spec (the source of truth for every requirement). |
| `AUDIT.md` | Architecture map, check results, 47 defects with repro and evidence, 81-row spec gap list, graphify measurements. |
| `PLAN.md` | The same task list as below with sizes, risks and the three architecture recommendations. |
| `PROGRESS.md` | The running checklist. **Update it at the end of every task.** |
| `docs/DECISIONS.md` | ADR-001 … ADR-009. Add an ADR for every significant new choice. |
| `e2e/README.md` | How the Playwright harness works. |
| `ARCHITECTURE.md` | Existing subsystem description (moves to `docs/ARCHITECTURE.md` in task 8.5). |

`PROMPT.md` (the original spec text, pasted twice) is intentionally **untracked**. Leave it alone.

---

## 2. Open decisions — ask the owner, use the safe default until answered

| # | Question | Safe default until answered |
| --- | ----------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| D1 | Proposed ADRs (ADR-001 desktop only, ADR-003 hybrid graph engine, ADR-004 Sigma renderer, ADR-007 Anthropic defaults) | Proceed with them as written; record any owner objection as a superseding ADR. |
| D2 | May the branch be pushed to GitHub so the CI workflows actually run? | **Do not push.** Validate workflows locally (actionlint, plus running the same commands locally). |
| D3 | Project LICENSE (MIT / Apache-2.0 / proprietary)? The repo has none (B-029) and the packaged app will bundle graphify (Apache-2.0). | **Do not choose a license.** Prepare THIRD_PARTY_NOTICES anyway; leave B-029 open. |
| D4 | OpenRouter spending cap for live testing | **US$5 total** for the whole overhaul. Cheapest suitable model for routine checks; a strong model only for Phase 9 acceptance runs. Log spend in PROGRESS.md. The owner enters the key in Settings → Providers (stored in Windows Credential Manager); never ask for it in chat, never write it to a file. |
| D5 | Version number for the release that ships this work | Keep 2.1.3 until task 8.5, then propose 3.0.0 to the owner. |

Live verification policy (ADR-006, agreed): local **Ollama** and **OpenRouter** are tested live. The native
**Anthropic** adapter and **Tavily/Exa/Brave** are verified only with recorded fixtures and reported as
"not run live". The "web search configured" research scenario runs against a local **SearXNG** Docker
container (real results, no key).

---

## 3. Non-negotiable rules

1. **Git.** Work on `overhaul/production`. One conventional commit per task (`fix:`, `feat:`, `chore:`,
   `docs:`, `test:`, `refactor:`), small and logical. Never force-push, rewrite history, tag or push (see D2).
   Run the secret scan before every commit.
2. **Storage anchors never change:** `%APPDATA%\code-chat` (Electron userData), credential service name
   `CODE_CHAT`, database file `code_chat.db`, recovery prefix `.code-chat-recovery-`.
3. **js-yaml stays on 4.x.** The `overrides` in `frontend/package.json` and `desktop/package.json` pin
   `js-yaml: 4.3.2`; `generate:api` breaks on 5.x.
4. **Bundle budget** (enforced by `frontend/scripts/check-bundle-size.mjs`, run by `npm run build`): entry chunk
   < 500 KiB, every lazy chunk < 700 KiB. Heavy modules (graph, Mermaid, KaTeX, xterm, merge view) must be lazy.
5. **CSS breakpoints:** only 820 px and 1100 px media queries are allowed
   (`frontend/src/styles/breakpoints.test.ts`). Container queries are fine.
6. **Line endings:** LF only (`.gitattributes` has `* text=auto eol=lf`; CI fails on any CRLF). Preserve a file's
   existing endings. `frontend/src/test/encoding.test.ts` fails on double-encoded UTF-8 — do not write files with
   PowerShell `Set-Content`/`Out-File` default encodings.
7. **Never silence errors:** no `any`, `@ts-ignore`, `# type: ignore`, bare `except`, `except …: pass`, or skipped
   tests to make something pass. Do not special-case code for tests.
8. **Failing test first** for every behaviour change (unit, integration or e2e as fits).
9. **Generated API contracts:** after any backend route or schema change run `npm --prefix frontend run
   generate:api` and commit `frontend/src/api/openapi.generated.json` and `frontend/src/api/generated.ts`
   (CI fails if they are stale).
10. **No secrets** in files, logs, fixtures, screenshots or commits. Recorded provider fixtures must be redacted.
    The owner's email must never be sent to any external service (e.g. do not put it in OpenAlex `mailto`).
11. **Pin versions exactly** for every new dependency, after checking the current release on the registry.
    Python lockfiles (`backend/requirements.lock`, `requirements-dev.lock`, `requirements-ubuntu.txt`) are
    hand-curated ("regenerate deliberately; do not pip freeze blindly") — add/raise individual pins and run
    `pip check` and `pip-audit`.
12. **Ask the owner first** before: changing framework or language, deleting files whose purpose is unclear, any
    schema change without a migration path, adding paid services or telemetry.
13. **Windows-first, cross-platform-correct:** path libraries only (no string-concatenated paths); handle drive
    letters, backslashes, case-insensitivity, spaces in paths, long paths.
14. **Keep state in files:** PROGRESS.md after every task; AUDIT.md statuses (`Open` → `Fixed <commit>`); ADRs.

---

## 4. Environment and commands

### One-time setup (Windows PowerShell, repo root)

```powershell
cd backend; python -m venv .venv; .\.venv\Scripts\python.exe -m pip install -r requirements-dev.lock; cd ..
npm --prefix frontend ci
npm --prefix desktop ci
npm --prefix frontend run build          # required before `npm start` and before e2e (see B-002)
npm --prefix e2e ci
cd e2e; npx playwright install chromium; cd ..
```

Tool versions used in Phase 0: Python 3.14.6, Node 24.18.1 locally (CI pins Node 22.16 and Python 3.14 on
Windows, 3.12 on Ubuntu), ripgrep 15.2 on PATH, Docker Desktop installed (often stopped), graphify CLI
(graphifyy 0.9.31) installed in the user's global Python 3.13 — **not** in `backend/.venv`.

### The gate — run before every commit

```powershell
# Backend
backend\.venv\Scripts\python.exe -m pytest backend\tests -q -p no:cacheprovider -W error
backend\.venv\Scripts\python.exe -m ruff check backend/app backend/scripts backend/tests backend/live_tests scripts
backend\.venv\Scripts\python.exe -m ruff format --check backend/app backend/scripts backend/tests backend/live_tests scripts
backend\.venv\Scripts\python.exe -m compileall -q backend/app backend/scripts backend/tests backend/live_tests
backend\.venv\Scripts\python.exe -m pip check
backend\.venv\Scripts\python.exe backend/scripts/check-secrets.py
backend\.venv\Scripts\python.exe -m mypy --config-file backend/pyproject.toml backend/app

# Frontend
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run lint
npm --prefix frontend run format:check
npm --prefix frontend run check:lint-toolchain
npm --prefix frontend run build                     # includes the bundle-size check
npm --prefix frontend run generate:api; git diff --exit-code -- frontend/src/api   # contract freshness

# Hygiene
git diff --check
git ls-files --eol | Select-String 'crlf'          # must print nothing
```

Phase 0 baseline: backend **796 passed, 4 skipped** (Windows symlink privilege) in ~90 s; frontend **463
passed** in 54 files; build entry 127.9 KiB, largest lazy chunk 622.6 KiB.

Periodic / release checks:

```powershell
npm --prefix frontend audit --audit-level=moderate
npm --prefix desktop audit --audit-level=moderate
# Run the Python lock audit from backend/ so its editable-project path resolves:
# python -m pip_audit --skip-editable -r requirements-dev.lock       # pip-audit 2.10.1
npm --prefix desktop run dist:win            # ~10 min; NSIS + portable + fuses + checksums
npm --prefix desktop run smoke:packaged
npm --prefix desktop run smoke:portable
npm --prefix desktop run smoke:local-rag:packaged
```

### End-to-end harness (`e2e/`)

- `npx playwright test <spec>` from `e2e/`. Each invocation starts three loopback servers — backend `:8930`,
  scripted model `:8931` (`e2e/fakes/fake_llm.py`), stand-in SearXNG/Perplexica `:8932`
  (`e2e/fakes/fake_search.py`) — with a fresh data dir and a copy of `e2e/fixtures/workspace` under
  `e2e/.runs/<timestamp>/` (gitignored). Auth token: `e2e-token`. The renderer gets it through an injected
  `window.flowDesktop` bridge (`e2e/support/app.ts` `openApp`).
- Scripted-model keywords (in the latest user message): `slow` long slow stream, `think` reasoning first,
  `edit` (code mode) edit_file on `hello.py`, `note` (code mode) writes a new file → always needs approval,
  `doc` (chat) calls search_documents, `fail` HTTP 500. Tool set decides the mode script (coding: list_dir,
  read_file, …; research: web_search → fetch_page `https://example.com` (real network) → save_note → synthesize).
- Specs:
  - `specs/audit-screens.spec.ts` — the screenshot + console audit: 34 screens × 360/768/1280/1920 × light/dark
    → `qa-artifacts/<AUDIT_LABEL>/<width>-<scheme>/*.png` + `report.json` (gitignored). **Run it alone**: it
    captures onboarding first and needs a fresh backend; the repro spec seeds settings.
    `$env:AUDIT_LABEL="after-phase3"; npx playwright test specs/audit-screens.spec.ts`
  - `specs/audit-repros.spec.ts` — **characterization tests** that assert today's _defective_ behaviour for
    B-009, B-010, B-011, B-012, B-019. When you fix one of those bugs, first rewrite its test to assert the
    correct behaviour (it then fails), fix, and move it into the suite that guards that area.
  - `specs/electron-shell.spec.ts` — boots the real Electron shell (isolated user data), onboards against the
    scripted model, chats, collects diagnostics, verifies the backend stops on quit.
- Phase 0 result: 272 captures, 0 unreachable screens, **0 console errors/warnings, page errors, failed
  requests or HTTP ≥ 400**; Electron pass green; 5/5 reproductions confirmed. Note: this was the production
  build, where React dev-only warnings are compiled out — task 3.7 adds a dev-mode console pass.

### Environment gotchas learned in Phase 0

- **`ELECTRON_RUN_AS_NODE=1` is set in this machine's environment.** Anything that launches Electron must delete
  it (`desktop/scripts/dev.mjs` and the e2e Electron spec already do), or Electron runs as plain Node.
- **Electron 43 downloads its binary lazily** on the first `require('electron')` (writes
  `desktop/node_modules/electron/path.txt`). `npm ci` alone does not download it.
- **Windows can suspend during long runs**; Chromium then reports `net::ERR_NETWORK_IO_SUSPENDED` and tests hang
  for minutes. For long runs hold a keep-awake request from the runner process:
  `Add-Type -Namespace Win32 -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint f);'; [Win32.Power]::SetThreadExecutionState([uint32]"0x80000001")`
  (released automatically when the process exits; changes no settings).
- **Playwright clicks wait forever by default** if something covers the element. `e2e/playwright.config.ts` now
  sets `actionTimeout: 15_000` and `navigationTimeout: 30_000` — keep them.
- **PowerShell 5.1 breaks `git commit -m` messages that contain double quotes.** Write the message to a file and
  use `git commit -F <file>`.
- `Invoke-RestMethod` in PowerShell 5.1 mis-decodes UTF-8 JSON (cosmetic in your terminal only).
- The backend loads a repo-root `.env` (`backend/app/config.py` `load_dotenv`). Never create one with real keys.
- The backend's code graph uses the `graphify` found on PATH (`backend/app/graph/runtime.py` `resolve_binary`).
- First use of vector memory downloads the FastEmbed model (network, ~1–3 min).
- Docker Desktop must be running for the `docker` execution profile and for a SearXNG container.
- The research flow's scripted excerpt must be verbatim in the text the app extracts from example.com
  (currently "This domain is for use in documentation examples"); the extractor drops headings (B-032).

---

## 5. How to do a task (the loop)

1. Re-read the relevant spec section in `docs/OVERHAUL_SPEC.md` and the task's AUDIT items (section 8 below).
2. Write the failing test(s). For B-009/010/011/012/019 flip the characterization test first.
3. Implement the smallest clean change. Reuse existing modules (listed per task).
4. Run the gate (section 4) plus the e2e specs for the flows you touched, and check the real app
   (`npm --prefix frontend run build`, then `cd desktop; npm start`, or the e2e harness). Take screenshots for UI
   changes.
5. If the backend API changed: regenerate contracts. If a schema changed: migration + backup (task 1.10) +
   upgrade test.
6. Update `AUDIT.md` (status → `Fixed <sha>`), `PROGRESS.md` (tick the task), `docs/DECISIONS.md` (new ADR if
   a significant choice was made).
7. Secret scan, `git diff --check`, commit with a conventional message.
8. At the end of each phase: full gate + full e2e + (for UI phases) a screenshot pass, then a short checkpoint in
   PROGRESS.md: what changed, how verified, open issues.

---

## 6. Facts you will need

### Anthropic (checked on platform.claude.com, 2026-10-02 — re-check before implementing 2.2)

| Model | API ID | Price per MTok in/out | Thinking | Default effort | Context / max out |
| ----------------- | --------------------------- | --------------------- | ----------------------------------------------------------------------------- | -------------- | ----------------- |
| Claude Fable 5.1 | `claude-fable-5-1` | $10 / $50 | adaptive, always on | high | 1M / 128K |
| Claude Opus 5.5 | `claude-opus-5-5` | $4 / $20 | adaptive, always on (`thinking:{type:"disabled"}` → 400) | **medium** | 1M / 128K |
| Claude Sonnet 5.5 | `claude-sonnet-5-5` | $2 / $10 | adaptive; lowest setting `thinking:{type:"between_tools"}` (not at xhigh/max) | high | 1M / 128K |
| Claude Haiku 4.5 | `claude-haiku-4-5-20251001` | $1 / $5 | extended: `thinking:{type:"enabled", budget_tokens}`; no effort | — | 200K / 64K |

- Effort: top-level `output_config: {"effort": "low"|"medium"|"high"|"xhigh"|"max"}` (no beta header).
  Per-message effort is beta (`mid-conversation-output-config-2026-07-01`) — do not depend on it.
- Prompt-cache reads cost 10 % of input (5 % on Opus 5.5, 2.5 % on Fable 5.1). Batch API −50 % (not needed).
- Models API `GET /v1/models` returns `max_input_tokens`, `max_tokens` and `capabilities` — drive capability
  flags from it, never from a hard-coded table.
- **Haiku 4.5 retirement may start 2026-10-15.** Choose the cheap "titles/summaries" model from the live Models
  list; fall back to Sonnet 5.5 at `low` effort (ADR-007).
- Defaults (all user-configurable per mode): orchestration Opus 5.5; chat and research workers Sonnet 5.5;
  titles/summaries the cheapest listed model.

### graphify (measured 2026-10-02, 22 logical CPUs; details in AUDIT.md §7)

- Package `graphifyy==0.9.31`, Apache-2.0 (ships LICENSE, LICENSE-MIT, NOTICE). Installs on Python 3.14 in 62 s.
  Depends on 25 tree-sitter grammars + networkx, numpy, rapidfuzz.
- Full `extract --code-only`: pydantic (178k non-blank LOC) 54.9 s, peak 1.04 GB; excalidraw (194k LOC)
  56.4 s, peak 0.87 GB. ≈30 s per 100k LOC — meets the initial-index target.
- `graphify update` after one changed file: 50–70 s; with nothing changed 53–98 s. Library
  `graphify.extract.extract(paths, cache_root, root=…)`: cold 113.6 s, warm 132.9–134.2 s — whole-repo
  cross-file resolution dominates. **Misses the < 1 s incremental target.**
- Per-file extractor `graphify.extract.extract_python(path)` on `pydantic/fields.py`: **0.135 s**. Other
  per-file extractors: `extract_js` (JS/TS/TSX/JSX), `extract_java`, `extract_c`, `extract_cpp`,
  `extract_csharp`, `extract_kotlin`, `extract_scala`, `extract_php`, `extract_ruby`, `extract_lua`,
  `extract_swift`, … plus `collect_files(target)`.
- Output can be kept out of the repo with `GRAPHIFY_OUT=<absolute dir>` or `extract --out DIR` (verified).
- Raw graph: node-link JSON, `"directed": false`; nodes have `id, label, file_type, source_file,
  source_location ("L<start>"), community, community_name`; edges `relation` ∈ calls, contains, imports,
  imports_from, method, inherits, implements, extends, references, re_exports, uses, indirect_call,
  rationale_for, cites, defines; **no** kind, end line, signature, docstring, LOC, language.
  Code-only builds name communities "Community N". Raw `--no-cluster` output uses the key `edges`, clustered
  output `links`.

### Library versions checked 2026-10-02 (re-check and pin exactly when adding)

sigma 3.0.3 · graphology 0.26.0 · graphology-layout-forceatlas2 0.10.1 · graphology-communities-louvain 2.0.2 ·
graphology-metrics 2.4.2 · graphology-shortest-path 2.1.0 · elkjs 0.12.0 (likely too large for the 700 KiB lazy
budget — prefer `@dagrejs/dagre`) · @xterm/xterm 6.0.0 · @xterm/addon-fit 0.11.0 · katex 0.19.0 · mermaid 12.1.0 ·
react-virtuoso 4.18.16 (the app already uses @tanstack/react-virtual 3.x — prefer it) · @axe-core/playwright
4.13.0 · @playwright/test 1.63.0 (installed in e2e) · eslint 10.11.0 · prettier 3.9.9 · electron-updater 6.8.9 ·
pywinpty 3.0.5 · python-docx 1.2.0 · trafilatura 2.2.0 · mypy 2.4.0 · pre-commit 4.6.2 · watchfiles 1.3.0 ·
tiktoken 0.14.0 · pip-audit 2.10.1. CodeMirror diff: `@codemirror/merge` (check current).

### Existing code you will touch most

- Backend: `app/llm/{base,registry,select,openai_compatible_client,ollama_client,mock_client,scenarios,http_limits,reasoning}.py`,
  `app/agent/{loop,context,budget,events,factory}.py`, `app/tools/{registry,base,validate}.py`,
  `app/tools/code/*` (policy, gate, run_command, run_tests, search_code, code_graph, …),
  `app/tools/research/*` (fetch_page, extract, save_note, notes, synthesize, web_search),
  `app/tools/chat/*`, `app/search/*`, `app/graph/{runtime,view}.py`, `app/memory/{db,vector}.py`, `app/rag/*`,
  `app/settings/{models,store,service,secrets}.py`, `app/sandbox/*`, `app/prompts/*`, `app/ws.py` (≈2,500 lines,
  the run engine), `app/api_v1.py`, `app/main.py` (CSP, SPA), `app/server.py`, `app/config.py`, `app/audit.py`,
  `app/protocol.py`, `app/realtime/schemas.py`, `app/reports.py`.
- Frontend: `src/store/{session,app,composer,theme}.ts`, `src/components/{Workbench,Conversation,Composer,MarkdownMessage,ThinkingCard,ToolCallCard,SessionList,SessionSidebar,TopBar,ModeHome,WorkflowLanding,SettingsView,SettingsDrawer,CommandPalette,ApprovalDialog,DiffView,CodeWorkspace,CodeEditor,CheckpointWorkspace,RuntimePanel,ResearchWorkspace,SourceCard,GraphPanel,ArtifactPanel,TaskCenter,LibraryPanel}.tsx`,
  `src/components/graph/*`, `src/components/settings/*`, `src/lib/{shortcuts,syntaxHighlight,researchCapability}.ts`,
  `src/ws/events.ts`, `src/api/{client,types}.ts`, `src/styles/*.css`, `src/app/{AppProviders,ErrorBoundary,navigation}.tsx`.
- Desktop: `desktop/electron/{main,preload}.cjs`, `desktop/electron-builder.yml`, `desktop/scripts/*`,
  `backend/flow-server.spec` (PyInstaller).

---

## 7. The tasks

Format: **What** to build · **Where** · **Notes** · **Done when** (acceptance, all must be verified by running) ·
**Closes** (AUDIT IDs). Sizes: S ≤ ½ day, M 1–2 days, L 3+ days.

### Phase 1 — Foundations

**1.0 Security patch first (S) — closes B-005, B-006, B-007, B-008**

- Electron → latest 43.x ≥ 43.5.0 (exact pin) in `desktop/package.json` + lock. pypdf ≥ 6.19.0 and urllib3 ≥
  2.8.0 in `backend/requirements.lock`, `requirements-dev.lock`, `requirements-ubuntu.txt`. Build-tool advisories:
  raise the `brace-expansion` override in `frontend/package.json` (≥ 2.1.7) and add/raise overrides for
  `brace-expansion`, `fast-uri`, `undici`, minimatch chain in `desktop/package.json`; keep `js-yaml` 4.3.2.
- Done when: both `npm audit --audit-level=moderate` and `pip-audit` are clean; backend + frontend gates green;
  `e2e/specs/electron-shell.spec.ts` passes; `dist:win` + `verify:fuses:win` + both smoke tests pass.

**1.1 Install path that works from the README (S) — closes B-001, B-002, B-013, B-014; G-1.1**

- Fix the clone URL to `https://github.com/GowthamScamp/Orion-Studio.git` (and the `cd` folder). Make
  `desktop/scripts/dev.mjs` build the frontend when `frontend/dist/index.html` is missing (or document the step
  and make the window show a clear "run npm --prefix frontend run build" message instead of a JSON 404). Rename
  `readme.md` → `README.md` in git (two-step `git mv` for a case-only rename on Windows). Fix stale README text
  (three modes; what `npm start` does). Add `scripts/setup.ps1` and `scripts/setup.sh` (venv, pip, `npm ci` ×3,
  frontend build, optional e2e browser).
- Done when: a fresh `git clone` of the branch into a path **with spaces**, following only the README, ends with a
  working window showing onboarding (verify with the Electron spec pattern or a screenshot).

**1.2 Strict typing (L) — closes G-1.2**

- TS: add `tsconfig.node.json` (or include) so `vite.config.ts` and `vitest.config.ts` are type-checked; keep
  `strict`. Python: add pinned `mypy` (+ `pydantic.mypy` plugin) to `requirements-dev.lock`; `[tool.mypy]` in
  `backend/pyproject.toml` with `strict = true` over `app/`; per-module `ignore_missing_imports` only for
  third-party packages without stubs. Fix every error properly; remove the four `# type: ignore` in `app/`
  (`graph/view.py` 248 and 384, `search/select.py` 45, `tools/registry.py` 76).
- Done when: `mypy` clean on `backend/app`; `tsc -b` clean including configs; gate green. Add mypy to the gate.

**1.3 Lint, format, pre-commit (M) — closes G-1.3**

- ESLint 10 flat config (typescript-eslint, eslint-plugin-react-hooks, eslint-plugin-jsx-a11y) + Prettier for
  `frontend/`, `desktop/`, `e2e/`; remove the three dead `eslint-disable` comments. `[tool.ruff]` in
  `backend/pyproject.toml` (lint: E, F, W, B, ASYNC, UP, I, SIM, RUF; plus `ruff format`). One mechanical
  formatting commit, separate from logic. `.pre-commit-config.yaml` (local hooks: ruff, ruff-format, mypy, eslint,
  prettier, secret scan, LF/whitespace); `pre-commit install`.
- Done when: all linters/formatters clean; pre-commit runs on a sample commit; documented in CONTRIBUTING (8.5).

**1.4 Test harness completion (M) — closes G-1.4**

- Wire `npm run e2e` (root script or documented `npm --prefix e2e test`). Extend `backend/app/llm/mock_client.py`
  with **record/replay**: a recorder wrapping a real adapter that saves the provider-neutral stream events to
  `backend/tests/fixtures/llm/<name>.json` (strip/redact keys, auth headers, account ids), and a replay client.
  Record real Ollama and OpenRouter streams (OpenRouter key from Settings; respect D4) for: plain chat, reasoning,
  tool calls (coding), research tool loop, provider error. Add coverage reporting (pytest-cov, vitest v8).
- Done when: agent-loop tests run deterministically on recordings with no network; coverage reports generated.

**1.5 CI (M) — closes G-1.5**

- Update the restored `.github/workflows/build-windows.yml` and `build-ubuntu.yml`; add `ci.yml` (matrix
  windows-2025 + ubuntu-24.04): install, lint, format check, mypy, tsc, pytest, vitest, contract freshness,
  frontend build, e2e on the scripted model (Electron spec only on Windows, as a separate Playwright project —
  not a skip), audits. Validate YAML locally (actionlint). Do not push (D2).
- Done when: actionlint clean; every CI command has been run locally and passes.

**1.6 One typed config with startup validation (M) — closes G-1.6**

- Single typed config (pydantic, already a dependency) in `backend/app/config.py` that reads **every** env var:
  WORKSPACE_DIR, DATA_DIR, LLM_PROVIDER, OLLAMA__, OPENROUTER__, VLLM__, LLM_TEMPERATURE, TAVILY_API_KEY,
  FRONTEND_DIR, SANDBOX, ALLOW_HOST_EXECUTION, SEARXNG_URL, FASTEMBED_CACHE_PATH, FLOW_AUTH_TOKEN,
  FLOW_ALLOW_NO_AUTH, QDRANT__, CODECHAT_RUN_LIVE_* (live tests). Replace the scattered `os.getenv` in
  `auth.py`, `main.py`, `ws.py`, `sandbox/select.py`, `search/select.py`, `memory/vector.py`. Invalid values fail
  at startup with a message naming the variable and the fix (server.py prints it; Electron shows it). Remove the
  silent `MockLLMClient` fallback in `llm/select.py` when `LLM_PROVIDER` is unset. Rewrite `.env.example` and add a
  test that compares it with the variables the config reads.
- Done when: tests cover each invalid value; `.env.example` test passes; app boots unchanged.

**1.7 Redaction everywhere (S) — closes B-022; G-1.7**

- A logging filter applying `audit.redact_sensitive` patterns to every backend log record; redact backend stderr
  lines in `desktop/electron/main.cjs` `log()` (Bearer tokens, `sk-or-…`, `sk-ant-…`, `api_key=…`,
  Authorization headers). Replace raw exception text sent to users (`ws.py` `fail_run(f"turn failed: {exc}")`,
  `_send_soft_error`) with an error code + friendly message; log the exception server-side.
- Done when: tests prove a planted key never appears in logs, diagnostics export, WS errors or REST errors.

**1.8 Errors (M) — closes B-015, B-020, B-021; G-1.8**

- FastAPI catch-all `@app.exception_handler(Exception)` → JSON `{code, message, hint, request_id}`; normalize
  `HTTPException` details. One error-code registry (`backend/app/errors.py`: code → default message + hint)
  exposed in OpenAPI so the generated TS has a union type. Keep specific WS error codes (rate_limited, auth_failed,
  overloaded, context_length, network, …) instead of the generic `run_error`. CSP and security headers on **every**
  response (middleware), not just the shell. Frontend: `window` `unhandledrejection`/`error` handlers → toast +
  backend log; per-panel error boundaries with Retry; retry/reload for failed lazy-chunk imports. Replace the 18
  silent `except Exception: pass` blocks (ws.py ×9, api_v1.py ×2, fetch_page.py ×2, runtime.py, vector.py,
  docker_sandbox.py, search_documents.py, search_code.py) with narrow exceptions + logging.
- Done when: unit tests for the handler and codes; an injected component error shows a panel fallback, not a
  blank app; no `except …: pass` remains (grep gate).

**1.9 Structured logging + Export diagnostics (M) — closes B-030; G-1.9**

- `backend/app/logging_setup.py`: JSON formatter, `RotatingFileHandler` at `<DATA_DIR>/logs/backend.log`
  (10 MB × 5), level from config, contextvars for request/run/session ids, uvicorn loggers routed through it.
  Filter the Windows Proactor `ConnectionResetError [WinError 10054]` "Exception in callback
  _ProactorBasePipeTransport._call_connection_lost" noise with a loop exception handler. Export diagnostics:
  `GET /api/v1/diagnostics/export` → zip (redacted logs, versions, settings without secrets, health, recent run
  summary); button in Settings → Diagnostics; Electron save dialog through the preload bridge.
- Done when: log rotation test; export zip contains no secrets (test); button works in the Electron spec.

**1.10 Versioned migrations with automatic backup (M) — closes G-1.10**

- `code_chat.db` (`memory/db.py`, `_SCHEMA_VERSION = 7`, ad-hoc column checks today): ordered migration list + a
  ledger table; treat the current schema as the v7 baseline. Before applying any pending migration to
  `code_chat.db` **or** `settings.db` (`settings/store.py` already has ordered migrations 1→10 + ledger), take a
  SQLite backup-API copy to `<DATA_DIR>/backups/<db>-v<from>-<timestamp>.db`, keep the newest 5. Keep
  `_reject_newer_schema`.
- Done when: an upgrade test from a v7 database (built in the test from the v7 schema) passes; a backup is
  created exactly when a migration is pending; a newer-schema DB is still refused.

### Phase 2 — Shared core

**2.1 Provider interface v2 (M) — closes G-2.1**

- `llm/base.py` `CompletionRequest`: message content as text or a list of parts (text, image {media_type,
  data/path}, document/PDF); `reasoning` (effort or thinking budget); `tool_choice`; `stop`; cache hints. `Usage`
  gains cache_read/cache_write tokens; keep `reasoning_tokens` (None = unknown). Typed `ProviderError(kind=
  rate_limited|overloaded|auth|invalid_request|context_length|network|timeout|cancelled|server,
  retry_after, provider_message)`. `agent/events.py ChatMessage.content` and `to_openai_messages` handle parts.
- Done when: all existing adapters compile against v2 and their tests pass; new unit tests for parts and errors.

**2.2 Anthropic adapter (L) — closes G-2.2**

- `llm/anthropic_client.py` on httpx SSE inside `http_limits` (no SDK, consistent with the existing adapters):
  `POST https://api.anthropic.com/v1/messages` with `x-api-key`, `anthropic-version: 2023-06-01`, `stream: true`.
  Parse `message_start`, `content_block_start` (text / tool_use / thinking / redacted_thinking),
  `content_block_delta` (text_delta, input_json_delta, thinking_delta, signature_delta), `content_block_stop`,
  `message_delta` (stop_reason, usage), `message_stop`, `ping`, `error` (529 overloaded). System as top-level
  `system` blocks; tools `{name, description, input_schema}`; tool results as `tool_result` blocks; **pass thinking
  blocks back unmodified with signatures** within tool loops; effort via `output_config.effort`; Haiku 4.5 via
  `thinking.budget_tokens`; prompt caching with `cache_control: {"type":"ephemeral"}` on system, last tool, last
  user block (≤ 4 breakpoints); image blocks (base64) and PDF `document` blocks; `GET /v1/models` (paginated) for
  models and capabilities; `POST /v1/messages/count_tokens` for counting. Register kind `anthropic` (today a
  legacy read-only enum value: make it active in `settings/models.py` ACTIVE_PROVIDER_KINDS, registry, select,
  provider service, onboarding + ProviderSettings UI with key field and model picker). Key in the credential store.
- Done when: replay tests on hand-built SSE fixtures (from the docs) cover text, tool loop with thinking
  signatures, caching usage, image + PDF input, errors 429/529/401/400; reported "not run live" (no key).

**2.3 OpenAI-compatible provider kind (M) — closes G-2.3**

- Local verification (2026-10-04): 38 new fixtures; full source gate 1,142 backend / four existing
  skips and 478 frontend tests, browser acceptance and actual Electron smoke pass. Live OpenRouter
  remains unavailable and unpassed (US$0 / US$5); this task stays unchecked until that prerequisite.
- Make `openai_compatible` an active kind (careful: archived rows may use it): custom base URL (https anywhere;
  http only for loopback/private), optional key, `max_completion_tokens` where the endpoint requires it (official
  OpenAI) vs `max_tokens`, `GET /models`. Reuse `llm/openai_compatible_client.py` (today registered only as vLLM).
- Done when: fixture tests; OpenRouter live check with a cheap model (OpenRouter keeps its own kind).

**2.4 Capability flags per model drive the UI (M) — closes G-2.4**

- Per-model flags (tools, vision, pdf, thinking + effort levels, context window, max output) from: Anthropic
  Models API, OpenRouter `/models` (supported parameters, input modalities, context length, pricing), Ollama
  `/api/show` capabilities, vLLM = user-set. Persist with the profile/model; expose to the frontend; hide
  unsupported controls (image attach without vision, effort without thinking, …).
- Done when: UI tests show controls hidden/shown per flags; discovered context window stored (today discarded).

**2.5 One retry policy (S) — closes G-2.5 (with B-045 UI part in 3.7)**

- `llm/retry.py` used by every adapter: exponential backoff with full jitter (base ~0.5 s, cap 30 s), honour
  `retry-after` / `retry-after-ms` (cap 60 s), retry 408/425/429/500/502/503/504/529 + connection errors **before
  the first token only**; connect 10 s / idle read 90 s timeouts; cancellation aborts the HTTP request. Ollama
  must honour retry-after (today it doesn't).
- Done when: fake-server tests for each status, jitter bounds, retry-after, cancel mid-backoff.

**2.6 Streaming pipeline: partial answers, run status, smooth rendering (M) — closes B-009, B-010, B-024; G-2.6**

- Backend: on Stop or provider failure, persist the streamed text as an assistant message marked incomplete
  (migration adds the flag) and keep it in the next model context; save the run as `failed` with the specific
  `error_code` (from `ProviderError.kind`) — never `completed/success`. Frontend: split the streaming message into
  completed Markdown blocks (memoized) and a live tail; only the tail re-renders; debounce Shiki on the tail;
  `Conversation` subscribes to item ids, not the whole timeline.
- Done when: flipped B-009/B-010 repros pass; a 20k-token streamed answer keeps a steady frame rate (measure).

**2.7 Tool runtime (L) — closes G-0.2, G-2.7**

- Per-tool allow/ask/deny overrides layered over the capability presets (global → workspace → session); a tool
  table in Settings → Permissions. Approvals: "Allow for this session" (per session + tool, + command pattern for
  `run_command`); approval timeout (default 10 min → auto-reject with a message). Default per-tool timeout at
  dispatch. Full tool output stored under `<DATA_DIR>/tool-output/<run>/<call>` (retention follows the privacy
  setting) + `GET /api/v1/runs/{run}/tool-calls/{call}/output` + "View full output" in the trace. Cap `read_file`
  per call (e.g. 2,000 lines / 200 KB, ranges supported). Audit records gain `duration_ms` and `decision`
  (policy_allow | approved | approved_session | rejected | timed_out | denied) and who decided.
- Done when: unit tests per decision path; e2e: a denied tool is never executed; "remember" skips the second prompt.

**2.8 Context management (L) — closes B-018; G-2.8**

- Token counting: Anthropic `count_tokens`; tiktoken (`o200k_base`) for OpenAI-compatible models — **vendor the
  encoding file** so it works offline and inside PyInstaller; a calibrated heuristic for Ollama/others. Count
  system prompt + tool schemas + output reserve (`agent/budget.py estimate_tokens` is chars/4 today). Fix B-018:
  fall back to the estimate when usage is empty (adapters start from a truthy empty `Usage()`). Context meter in the
  composer. Model-written compaction (cheap model) at ~80 % of the window, also **within** a long turn (old tool
  outputs summarized); the summary is a persisted, expandable "Earlier messages summarized" item in the transcript.
- Done when: tests for counting and both compaction paths; the summary is visible after reload.

**2.9 Usage and cost ledger (M) — closes B-023; G-2.9**

- Ledger table per model call (run, model, prompt, completion, reasoning, cache read/write, cost); totals per
  message, run, session. Price sources: Anthropic table dated 2026-10-02 (section 6), OpenRouter `/models`
  pricing, local providers $0, user overrides in Settings. Stop overwriting `_last_usage` in `ws.py`; the renderer
  stops discarding the `usage` event (`store/session.ts`).
- Done when: multi-round tool runs sum correctly (test); cost appears in run details.

### Phase 3 — App shell, design system, UI sweep

**3.1 Global navigation and per-mode state (M) — closes B-040; G-0.5, G-3.1, G-3.2**

- A Home + Chat/Code/Research switcher visible on every screen (landing, mode homes, workbench, settings
  overlay), not only in the workbench sidebar (`SessionSidebar.tsx`). Switching modes returns to that mode's last
  open conversation, scroll position and panels (today `Workbench.onSelectMode` → `startConversation()` wipes the
  single session store); running tasks keep running. Consistent names: the chooser is not a "workspace" (B-040).
- Done when: e2e moves home ↔ each mode ↔ settings in every direction with state preserved.

**3.2 Settings save on change (M) — closes B-016, B-037; G-0.6, G-3.3**

- Every section auto-saves (debounced) with Saving…/Saved/error state; remove "Save changes"/"Save defaults";
  inline validation. X and Esc keep returning to the previous view. Below 820 px the section nav becomes a usable
  vertical list or a select (today a clipped horizontal row).
- Done when: a changed value survives close and an app restart (e2e).

**3.3 Keyboard layer and palette (M) — closes B-012, B-047; G-3.4**

- One global shortcut layer at the app root: Mod+K palette (on every screen), Mod+N new conversation in the current
  mode — **also while typing**, Mod+/ shortcut reference dialog, Esc stops a running reply when no dialog is open,
  Up edits the last user message when the composer is empty, Mod+Shift+C copies the last response. Palette gains
  navigation (Home, modes, settings sections) and shows the right Ctrl+N hint (B-047).
- Done when: flipped B-012 repro passes; e2e for every shortcut.

**3.4 Design tokens (M) — closes G-3.5**

- Add shadow, z-index (base, dropdown, sticky, overlay, modal, toast, tooltip) and motion scales to
  `styles/tokens.css`; replace the 763 raw `px` values, 10 ad-hoc hex colours and 19 distinct `z-index` literals in
  component CSS; a guard test like `breakpoints.test.ts` that rejects new raw hex/z-index values outside the token
  files.

**3.5 Shared primitives (L) — closes G-3.7**

- `components/ui/`: Button, IconButton (label required), Dialog (Radix: focus trap, Esc, focus return, scroll
  lock), Menu (role=menu, arrow keys), Toast API with actions (for Undo), Tooltip (portal, collision-aware), Tabs,
  Skeleton, EmptyState, ErrorState. Migrate existing components onto them.

**3.6 Explicit async states (M) — closes G-3.8**

- Idle/loading/streaming/success/empty/error (with Retry)/cancelled on every async surface: session lists, mode
  home recents, library, file tree, graph, sources, report, provider model lists, audit log, task center.

**3.7 UI bug sweep (L) — closes B-017 (UI), B-027, B-028, B-033 – B-036, B-038, B-039, B-042, B-045 (UI), B-046;
G-3.6, G-3.9**

- Below 820 px the context panel must never cover the composer or Stop: open it as a dismissible sheet, do not
  auto-open on narrow screens, close it when switching conversations (B-033, B-034). Top bar fits 360 px (overflow
  menu) (B-035). Task Center button doesn't cover content (B-036). Approval footer wraps cleanly (B-038). Mode homes
  fit 360 px (B-039). Plural helper ("1 message") (B-042). Search-profile health updates on successful use and
  untruncated descriptions (B-046). Errors: one status line for retries, friendly message + next step (B-045).
  Three-way theme toggle (B-027). Remove the unused React Query dependency and provider; one shared `/runs` poller
  for the session list and Task Center (B-028). Long URLs/unbroken strings wrap (`overflow-wrap:anywhere` in
  Markdown). Timestamps via one `Intl.RelativeTimeFormat` helper with absolute local time on hover; message
  timestamps. Paste/drop of files lands with 4.4 (coordinate). Dev-mode console pass: run the audit against the Vite
  dev server (or a dev build) to catch React warnings and leaks; target zero.
- Done when: every listed bug fixed with tests/screenshots; dev-mode console clean.

**3.8 Re-run the screenshot audit (S)**

- `AUDIT_LABEL=after-phase3` audit; compare with `qa-artifacts/before`; record differences and the console result
  in AUDIT.md.

### Phase 4 — Chat mode

**4.1 Message tree: regenerate, edit → branch, ‹ n/m › (L) — closes G-4.1**

- Migration: `messages.parent_id`, `sessions.active_leaf_id`; backfill existing conversations as single chains by
  `seq`. History for the model = path from active leaf to root. New WS client messages `regenerate`,
  `edit_and_resend`, `select_branch` (`realtime/schemas.py`, `protocol.py`, `frontend/src/ws/events.ts`). UI:
  Edit on user messages, Regenerate on answers, sibling switcher ‹ 2/3 ›.
- Done when: e2e edits an early message, gets a branch, navigates both ways, reload keeps the active branch.

**4.2 Markdown completeness (M) — closes B-011; G-4.2**

- Any `pre > code` renders as a CodeBlock (language "text" when untagged) with Copy and a wrap toggle. KaTeX via
  remark-math + rehype-katex (lazy; extend the rehype-sanitize schema for KaTeX output; no innerHTML). Mermaid:
  lazy `mermaid.render` with `securityLevel: "strict"`, show the SVG as `<img src="data:image/svg+xml,...">` so no
  markup executes (CSP already allows `img-src 'self' data:`), fall back to the code on errors.
- Done when: flipped B-011 repro passes; tests for math, diagrams, tables, sanitization (no script executes).

**4.3 Thinking persisted (S) — closes B-041; G-4.3**

- Store reasoning with its message (column or side table; never replayed to the model except Anthropic signed
  thinking blocks inside the same tool loop). Collapsed thinking card after reload. Verify with OpenRouter
  reasoning (live) and Anthropic fixtures.

**4.4 Attachments (L) — closes G-4.4**

- Picker (accept filters), drag-and-drop, paste (images and files); previews (thumbnail, PDF page count, text
  snippet); size/type limits with clear errors (e.g. images ≤ 5 MB for Anthropic; PDFs ≤ 32 MB / 100 pages);
  `POST /api/v1/attachments` (stored under `<DATA_DIR>/attachments/<session>/`, hashed); prompts reference
  attachment ids; backend builds content parts by capability: image part if vision, PDF document part (Anthropic)
  or extracted text (`rag/ingest.py` PDF path) otherwise, text/code as text. Persist and show in the transcript;
  include in export.
- Done when: e2e attaches a PDF and an image and the model receives them (fixture/OpenRouter vision model live).

**4.5 Conversation list (M) — closes G-4.5**

- Model-written titles (cheap model, background, fallback = first line); pin (`sessions.pinned_at`); soft delete
  (`sessions.deleted_at`) with an Undo toast and a later purge; full-text search with SQLite **FTS5** over titles
  and message content (virtual table + triggers + backfill), `GET /api/v1/search?q=` returning snippets; the
  sidebar uses it. Date groups exist.

**4.6 Per-conversation settings, presets, custom instructions (M) — closes G-4.6**

- Per-conversation model (provider + model), effort/thinking and system prompt; presets table (CRUD UI); global
  custom instructions in AppSettings appended to every mode's system prompt.

**4.7 Usage UI (S) — closes G-4.7** — tokens and estimated cost per message (hover/footer) and per conversation
(header), from the 2.9 ledger.

**4.8 Export / import (S) — closes G-4.8** — `GET /sessions/{id}/export?format=md|json` (versioned JSON including
the tree and attachment metadata), `POST /sessions/import` (validated, new ids, tree preserved); UI entries.

**4.9 Shortcuts (S) — closes G-4.9** — verify Ctrl+N new chat (in chat), Esc stop, Up edit last, Ctrl+Shift+C
copy last response end-to-end (built in 3.3).

**4.10 Web search + fetch in chat (M) — closes G-4.10** — register the research read-only tools in chat runs when
a search profile is configured and permissions allow; citations as source chips; same network approval UX.

**4.11 Canvas panel (M) — closes G-4.11** — a "Canvas" artifact for long code/documents (model tool or "Open in
canvas" on a code block), versions with diff, copy, download; persisted in `artifacts`.

**4.12 Projects (L) — closes G-4.12** — `projects` table (name, instructions), `sessions.project_id`,
project-scoped library documents; sidebar grouping; project instructions injected into the system prompt.

### Phase 5 — Code mode

**5.1 Workspace UX (S) — closes G-5.1, G-0.1** — recent workspaces (MRU), workspace + branch always in the
header, permission-mode selector in the conversation header (`PATCH /sessions/{id}` already accepts
`permission_mode`).

**5.2 Confinement hardening (M) — closes G-5.2, G-5.3** — `sandbox/jail.py resolve_in_jail`: Windows junctions
(create with `mklink /J`, no admin needed, in tests), case-insensitive comparison (`normcase`), long paths,
spaces; close the resolve→write race (re-check the real path after opening). `.gitignore` respected without
ripgrep (pathspec, pinned); binary detection (NUL in the first 8 KB); size caps.

**5.3 Project instructions (S) — closes G-5.4** — AGENTS.md/CLAUDE.md at the root and nearest to the files being
worked on, size-capped (~16 KB total); stop auto-injecting README (up to 128k characters today in
`prompts/coding.py discover_workspace_guidance`).

**5.4 Tools (L) — closes G-5.6**

- New `glob`; `grep` (rename of `search_code`, alias kept) using a **bundled ripgrep** with the Python fallback;
  `git` (status, diff, log, branch, commit — branch/commit ask by default); `run_command` on a **real PTY**
  (pywinpty/ConPTY on Windows, stdlib `pty` on Linux) with streaming, timeout, cancel (kill the tree), cwd =
  workspace — spike PyInstaller packaging of pywinpty early; `todo` (expose the plan tool under this name);
  `graph_query` (Phase 6); web tools when configured. Every tool appears in the per-tool permission table. Explain
  in the UI how to enable command execution (default execution profile is `no_exec`).

**5.5 Agent loop that verifies (M) — closes G-5.5** — detect project checks (package.json scripts, pyproject
pytest/ruff/mypy, Makefile; overridable per workspace); after a turn with edits run them and feed failures back;
iterate until green or the turn/cost budget (2.9) is used; cancellation leaves files consistent.

**5.6 Permission modes (M) — closes G-5.7** — Plan (read-only), Ask (approve edits and commands), Auto-edit (edits
apply, commands ask), Full auto (user-editable command allowlist + built-in denylist: recursive deletes outside the
workspace, disk/partition tools, registry deletes, credential stores such as cmdkey/keychain, piping downloads to a
shell…). Map the existing strict/supervised/full presets onto these (migration).

**5.7 Diff review with per-hunk decisions (L) — closes G-5.8** — `@codemirror/merge` unified + side-by-side; per-hunk
accept/reject + accept-all in the approval dialog (send the resulting content as the approved edit; backend keeps
its hash check) and in the Changes panel (per-hunk revert of applied edits). Real old/new line numbers.

**5.8 Turn checkpoints and atomic rollback (L) — closes G-5.9** — snapshot before each agent turn covering edits,
**command side effects, new and deleted files**, independent of the user's git and of history retention. Suggested
design (record as an ADR): a shadow git repository in app data (`git --git-dir=<DATA_DIR>/checkpoints/<ws>.git
--work-tree=<workspace>`), fall back to file copies when git is absent. Server-side atomic
`POST /sessions/{id}/turns/{turn}/rollback` (today the UI loops over per-file reverts).

**5.9 Trace (S) — closes B-017; G-5.10** — server timestamps → durations; approval decision on each tool card; "View
full output" (2.7).

**5.10 Workbench (L) — closes G-5.11** — interactive terminal: xterm.js panel bound to a user-shell PTY (a
`terminal_input` WS client message already exists in `realtime/schemas.py`); more CodeMirror languages (Rust, Go,
Java, C/C++, SQL, YAML, XML…) lazily; pane layout persistence verified.

**5.11 @-mention chips (S) — closes G-5.12** — chips with combobox semantics (role=combobox,
aria-activedescendant).

**5.12 History per workspace + resume (S) — closes G-5.13** — filter history by workspace; "Resume" for runs
interrupted by a restart.

(MCP client support is **deferred** by decision — ADR-005. Do not build it.)

### Phase 6 — Graphify

**6.0 Spike (S) — confirms ADR-003** — on pydantic and excalidraw (shallow clones), re-parse one changed file with
the per-file extractor, replace its nodes/edges in an index, re-resolve only edges touching changed symbols by
name, persist, notify. Target **< 1 s end to end**. If missed, switch the incremental path to our own tree-sitter
queries (option b) and supersede ADR-003.

**6.1 Engine (L) — closes B-003, B-019; G-6.4** — add `graphifyy==0.9.31` to the backend locks and the PyInstaller
spec (tree_sitter_* hidden imports/data); drive the library from a background worker (Windows spawn-safe,
`freeze_support` in the frozen app); cache and output in `<DATA_DIR>/graphs/<workspace-id>/` (repo only by opt-in
setting); file watcher (watchfiles, ~300–500 ms debounce, gitignore-aware); real progress events; never block the
event loop. Remove the "add graphify-out/ to .gitignore" hint. Flip the B-019 repro.

**6.2 Enrichment and graph model (L) — closes B-043; G-6.2** — our SQLite index: nodes (directory, file, module,
class, interface/type, function/method, exported constant, external package) with path, start/end line, language,
signature, docstring, LOC, git churn (`git log --numstat`, cached), last modified; edges contains, imports, calls,
extends/implements, references, tests (test files by naming conventions → code they import/call). A tree-sitter
outline pass per language (Python, TS/TSX/JS/JSX, Rust, Go, Java, C/C++) using the grammars graphify already
installs; others fall back to file-level import edges. Cluster names from dominant directories/files.

**6.3 Graph services (M) — closes G-6.6 (backend)** — fuzzy search (rapidfuzz), degree, PageRank (networkx),
Louvain communities, import cycles (SCCs), entry points, hubs, orphans/possibly-dead code, shortest path, impact
(reverse closure with count), N-hop neighbourhood, module summary; bounded REST payloads.

**6.4 Renderer (L) — closes G-6.5** — Sigma + graphology in its own lazy chunk (rewrite of
`components/graph/GraphView.tsx` and its O(n²) worker layout); ForceAtlas2 in a worker; hierarchical layout with
dagre in a worker (ELK only if it fits the 700 KiB budget); radial ego layout; semantic zoom (clusters → files →
symbols, expand/collapse); colour by community/directory/language; size by degree/PageRank/LOC; minimap, breadcrumb,
legend, fit, keyboard navigation; reduced motion; WebGL-unavailable fallback.

**6.5 Interactions (L) — closes G-6.6** — fuzzy search jump+highlight; details panel (signature, docstring,
callers, callees, imports, imported-by, tests); double-click opens the editor at the line; hover dims all but
neighbours; filters (edge type, node type, language, directory) + one-click hide tests/vendored/generated; focus
N-hop; path finding highlighted hop by hop; impact with count; insights panel (entry points, hubs, cycles
highlighted, orphans, largest communities); export PNG, SVG, JSON, GraphML.

**6.6 Integration (M) — closes G-6.7** — "Show in graph" from the file tree and editor; agent tool `graph_query`
(find_symbol, callers, callees, path, impact, module_summary) replacing `code_graph` (alias kept) with updated
graph-first guidance in `prompts/coding.py`; live highlight of files the agent reads/edits; diff-affected nodes;
Architecture overview computed locally + optional LLM prose summary that shows a cost estimate first.

**6.7 Measure and record (S)** — initial index of a ~100k-LOC repo, one-file incremental update, FPS with a few
thousand visible nodes; write the numbers to PROGRESS.md and AUDIT.md.

### Phase 7 — Research

**7.1 Eval set first (M) — closes G-7.9** — `backend/evals/research/questions.jsonl` (15 questions: expected key
facts, known good sources) + `score.py` (runs the pipeline headless with a configured provider within D4; scores
answer correctness and, per citation, whether the excerpt supports the claim, using a judge model + lexical checks).
Record the **baseline** before changing research, in PROGRESS.md.

**7.2 Orchestrated pipeline (L) — closes B-026, B-031; G-7.1** — `backend/app/research/pipeline.py`: clarify (≤ 3
questions, skippable) → plan (brief + sub-questions, shown and editable before workers start) → parallel workers
(one per sub-question, own context, cheaper model, read-only tools: search, fetch, save_note) → reflect loop (gaps,
contradictions, weak sources → new queries) until saturation or budget → synthesize **only from evidence notes**
with numbered citations → verify every cited claim against its excerpt (unsupported removed or flagged;
contradictions surfaced) → deliver with a code-enforced "Limitations and confidence" section. A run with no stored
evidence must not complete as a cited success (B-031); stop stamping `citations_validated: true` without checks
(B-026). Persist stage state for resume.

**7.3 Evidence model (M) — closes G-7.2** — migration: notes gain claim, publisher, author, published date, locator;
sources gain publisher/date; dedupe by normalized URL **and** content hash.

**7.4 Sources (L) — closes G-0.3, G-7.3, G-7.4, B-046 (health)** — search providers Exa and Brave (check current
APIs) beside Tavily, SearXNG, Perplexica, DuckDuckGo; key-free arXiv (Atom API), OpenAlex (no `mailto` with the
owner's email), Semantic Scholar (≤ 1 request/s unauthenticated), Wikipedia (REST), direct URL fetch; user sources:
library documents searched alongside the web, plus DOCX (python-docx) and URL ingest into the library.

**7.5 Fetching (M) — closes B-032; G-7.5** — trafilatura main-content extraction that keeps headings (fallback to
the current extractor); persistent page cache (TTL); per-domain rate limiting; robots.txt; one honest user agent
(the DuckDuckGo provider currently fakes a Chrome UA — revisit); SSRF guard unchanged and still tested.

**7.6 Source quality (S) — closes G-7.6** — rank by relevance, authority (primary sources, standards, journals,
official docs) and recency; show publication dates.

**7.7 Limited-sources labelling (S) — closes B-044; G-0.3** — "Limited sources" in the run header and the report
when no web search provider ran; the basis is stored per run/report and restored on reopen (today it resets to
"model knowledge"); claims from model knowledge alone are marked uncited.

**7.8 Safety (S) — closes G-7.7** — fetched content fenced as untrusted data in worker prompts; tests with pages that
contain injected instructions prove no write/command tool is ever called; workers have only read tools.

**7.9 Research UI (L) — closes B-025; G-7.8** — Quick/Standard/Deep presets; budgets (max sources, time, cost) with a
live cost estimate; live trace (plan, queries, sources with favicons fetched and cached by the backend and served
from `'self'` because the CSP blocks remote images, notes, draft progress); cancel; **steer mid-run** (composer
stays enabled; a `steer` message is consumed by the orchestrator between stages; today prompts get `session_busy`);
report with clickable [n] citations showing the excerpt on hover and opening the source; sources panel; follow-ups
reuse prior evidence; save reports; export Markdown, PDF and **DOCX** with tables (fix `backend/app/reports.py`);
resume interrupted runs.

**7.10 Re-run the eval (S)** — record before/after in PROGRESS.md.

### Phase 8 — Hardening

**8.1 Performance (M) — closes G-8.1** — virtualize long lists (sessions, file tree, sources); confirm lazy loading
of graph, Mermaid, KaTeX, xterm, merge view; measure startup (launch → renderer ready), time to first token (scripted
model and OpenRouter), memory after a 200-message conversation; record numbers.

**8.2 Accessibility (M) — closes G-8.2** — `@axe-core/playwright` on every audited screen (zero serious/critical),
keyboard-only walkthrough e2e, visible focus, contrast, reduced motion, ARIA live region for streaming (exists).

**8.3 Security review (M) — closes G-8.3** — CSP on all responses, sanitization (incl. KaTeX/Mermaid paths), no
`eval`/`innerHTML`/`dangerouslySetInnerHTML` (grep gate), path confinement, approvals, secrets and redaction, SSRF,
Electron fuses, all audits clean; write the findings into AUDIT.md.

**8.4 Packaging (M) — closes B-029 (license decision), G-8.4** — Windows NSIS + portable ready for signing
(`CSC_LINK`/`CSC_KEY_PASSWORD` hook exists; no certificate is available — report it); `electron-updater` wired but
disabled unless a feed URL is configured; THIRD_PARTY_NOTICES (npm + Python licenses, graphify NOTICE); LICENSE per
D3; bundle graphify (6.1), ripgrep (pinned release, checksum-verified in the prepare script) and tiktoken encodings;
`dist:win` + all smoke tests. The Ubuntu AppImage/deb must be built on Linux (`desktop/scripts/build-ubuntu.sh`).

**8.5 Docs (M) — closes G-8.5** — README (install, configure Ollama/OpenRouter/Anthropic/OpenAI-compatible/SearXNG,
using each mode, troubleshooting), move `ARCHITECTURE.md` → `docs/ARCHITECTURE.md` with text diagrams of modules
and data flow (update links), CONTRIBUTING (setup, gate, e2e, commit style), CHANGELOG, `.env.example` (from 1.6).
Propose the version bump (D5); `desktop/scripts/verify-release-version.mjs` lists every place the version lives.

### Phase 9 — Final verification

**9.1** Fresh clone → install → run on Windows following only the README.
**9.2** All checks green (lint, format, types, unit, integration, e2e, build, audits); zero console errors or
warnings on the main flows (production and dev mode).
**9.3** Every AUDIT.md item `Fixed` or `Deferred` with a written reason.
**9.4** Acceptance scenarios, recorded with evidence in PROGRESS.md / a final report:

- **Chat:** a 200-message conversation scrolls and streams smoothly; editing an early message creates a navigable
  branch; a PDF and an image attach and work; search finds an old message; export works.
- **Code:** select a real repo, ask for a small feature with a test (strong model via OpenRouter within D4): it
  plans, edits with per-hunk diffs, runs the tests, iterates to green; rolling back a turn restores files exactly;
  a denied tool is never called.
- **Graphify:** index a real repo of meaningful size; open at module level; search a function and open it in the
  editor; show callers; path between two symbols; impact analysis; an import cycle highlighted; the graph updates
  after a file edit; files the agent touched highlighted.
- **Research:** with no keys a run completes labelled "Limited sources"; with SearXNG a Deep run produces a report
  whose every citation excerpt supports its claim (eval scorer); cancel and resume both work.
- **Navigation:** home ↔ all modes ↔ settings in every direction; closing settings returns to the previous view;
  each mode's state is preserved.
**9.5** Independent review by a fresh agent that did not write the code: give it `docs/OVERHAUL_SPEC.md` and the
full diff (`git diff 712c441..HEAD`); fix what it finds.
**9.6** Final report (`docs/FINAL_REPORT.md`): what was fixed and built, measured performance numbers, eval
results, known limitations (not run live: native Anthropic, Tavily/Exa/Brave, code signing, Ubuntu build, GitHub
Actions unless D2 allows a push; managed vLLM needs an NVIDIA GPU), recommended next steps.

---

## 8. Defect register (as of Phase 0)

This is the Phase 0 register, kept for reference. The current register, with every status and the defects found
later (B-048 – B-065), is [AUDIT.md](../../../AUDIT.md) §5.

Severity: P0 crash/data loss/security · P1 broken feature · P2 degraded UX · P3 polish. Repro steps and evidence for
each are in AUDIT.md §5.

| ID | Sev | Defect | Task |
| ----- | --- | -------------------------------------------------------------------------------------- | ------------------- |
| B-001 | P1 | README clone URL wrong (`open Friday-Studio.git`; repo is Orion-Studio) | 1.1 |
| B-002 | P1 | README-only install: `npm start` shows `{"detail":"Not Found"}` (frontend never built) | 1.1 |
| B-003 | P1 | Packaged app has no code graph unless graphify is on PATH (not bundled/pinned) | 6.1, 8.4 |
| B-004 | P2 | Stale generated API contracts | **Fixed `355dc51`** |
| B-005 | P0 | Shipped Electron 43.2.0: 4 high advisories (fixed in 43.5.0) | 1.0 |
| B-006 | P0 | pypdf 6.17.0: 7 advisories (fixed in 6.19.0); parses untrusted PDFs | 1.0 |
| B-007 | P0 | urllib3 2.7.0: 3 advisories (fixed in 2.8.0) | 1.0 |
| B-008 | P2 | Build-tool npm advisories (brace-expansion, minimatch, fast-uri, undici) | 1.0 |
| B-009 | P1 | Provider failure saved as completed/success; error code flattened to `run_error` | 2.6 |
| B-010 | P1 | Stop/failure discards streamed text from transcript and model context | 2.6 |
| B-011 | P1 | Fenced code without a language renders as one-line inline code | 4.2 |
| B-012 | P1 | Ctrl+N does nothing while the composer has focus | 3.3 |
| B-013 | P3 | README tracked as `readme.md` | 1.1 |
| B-014 | P3 | README text stale (two modes; npm start "builds the frontend") | 1.1 |
| B-015 | P3 | Non-shell responses carry no CSP (Electron insecure-CSP warning on 404) | 1.8 |
| B-016 | P2 | Closing Settings silently discards unsaved edits | 3.2 |
| B-017 | P2 | Tool durations timed in the browser; approval decision not shown | 5.9 |
| B-018 | P2 | Context meter shows 0 when a provider omits usage | 2.8 |
| B-019 | P2 | Code graph written into the user's repo (`graphify-out/`) in every mode | 6.1 |
| B-020 | P2 | Unhandled REST errors return plain-text 500 | 1.8 |
| B-021 | P2 | 18 `except Exception: pass` blocks | 1.8 |
| B-022 | P2 | Backend stderr unredacted in `desktop.log`; raw exception text shown to users | 1.7 |
| B-023 | P2 | Run usage = last model call only; renderer discards usage | 2.9 |
| B-024 | P2 | Whole message re-parsed/re-highlighted every frame while streaming | 2.6 |
| B-025 | P2 | HTML/PDF report export drops tables | 7.9 |
| B-026 | P2 | Reports stamped `citations_validated: true` without checking claims | 7.2 |
| B-027 | P3 | Compact theme toggle cannot return to System | 3.7 |
| B-028 | P3 | Unused React Query; `/runs` polled twice | 3.7 |
| B-029 | P3 | No project LICENSE | 8.4 (owner, D3) |
| B-030 | P3 | Windows `ConnectionResetError [WinError 10054]` traceback noise | 1.9 |
| B-031 | P1 | Research run succeeds with a cited report and zero stored evidence | 7.2 |
| B-032 | P2 | HTML extractor drops headings | 7.5 |
| B-033 | P2 | < 820 px: context panel covers the conversation; sticky across conversations | 3.7 |
| B-034 | P2 | < 820 px: open panel covers the composer and Stop | 3.7 |
| B-035 | P2 | 360 px: top bar overflows | 3.7 |
| B-036 | P3 | 360 px: Task Center button overlaps the landing card link | 3.7 |
| B-037 | P2 | < 820 px: settings section nav clipped, active section off-screen | 3.2 |
| B-038 | P3 | 360 px: approval dialog footer overflows (Reject clipped) | 3.7 |
| B-039 | P2 | 360 px: mode homes overflow horizontally | 3.7 |
| B-040 | P3 | Mode chooser called "Workspaces" (conflicts with code workspaces) | 3.1 |
| B-041 | P2 | Reasoning not stored; thinking disappears on reopen | 4.3 |
| B-042 | P3 | "1 messages" | 3.7 |
| B-043 | P3 | Graph clusters named "Community N"; cramped map | 6.2, 6.4 |
| B-044 | P2 | Reopened web-verified research labelled "Model knowledge" | 7.7 |
| B-045 | P2 | Raw provider error text; one transcript card per retry | 1.8, 2.5, 3.7 |
| B-046 | P3 | Search profile health stays "Unknown" after use; truncated description | 3.7, 7.4 |
| B-047 | P3 | Palette shows Ctrl+N beside "New code conversation" in every mode | 3.3 |

Spec gaps: 81 rows in AUDIT.md §6 (5 present, 59 partial, 16 missing, 1 decision); each row names the task above
that closes it.

---

## 9. Definition of done for "production"

- Every task above done and verified by running it; every B- and G- item closed or deferred with a written reason.
- The gate in section 4 green, plus mypy, ESLint/Prettier, ruff format, e2e (all specs), axe, audits.
- `dist:win` artifacts build and pass all smoke tests; packaged app includes graphify, ripgrep and tiktoken data.
- README-only fresh install works at a path with spaces.
- The Phase 9 acceptance scenarios recorded with evidence; eval before/after recorded; performance numbers recorded.
- PROGRESS.md, AUDIT.md, docs/DECISIONS.md, docs/ARCHITECTURE.md, CHANGELOG, CONTRIBUTING current.
- Not achievable on this machine without the owner (report, don't fake): code signing (no certificate), GitHub
  Actions runs (no push unless D2), Ubuntu packaging (needs Linux), managed vLLM (needs an NVIDIA GPU), live
  Anthropic/Tavily/Exa/Brave (no keys).
