# PLAN — production overhaul

## Approved execution plan (2026-10-03)

### Owner strategy update (2026-10-05)

Apply implementation-first execution across **all nine phases**. Complete remaining implementation in
dependency order before the consolidated feature, integration, browser, performance, packaging and
acceptance testing phase. Retain lightweight syntax, typing, formatting, contract and secret checks
while coding. Necessary feasibility spikes and baseline measurements remain design inputs. This
supersedes the earlier failing-test-first and full per-task test gates; it does not remove acceptance
criteria. Record implemented work separately from verified completion and preserve existing evidence.

The owner approved **Complete CODE_CHAT for Windows production readiness** and requested implementation.
All 81 tasks and their acceptance criteria in [remaining_work.md](remaining_work.md) remain in scope;
cross-check that file before implementing and before marking each task complete. The phase/task inventory
below is retained for traceability. This section supersedes conflicting recommendations and ordering.

**Target:** verified Windows desktop, NSIS and portable artifacts. Public distribution remains blocked by
the undecided project license and signing certificate. Do not push, tag, add telemetry or implement MCP.
Preserve storage anchors, credentials, database IDs, user data and the untracked PROMPT.md.

**Order:** foundations 1.0–1.10; shared core 2.1–2.9; shell 3.1–3.8; Chat 4.1–4.12; Code 5.1–5.12;
Graph 6.0–6.7; Research 7.1–7.10; hardening 8.1–8.5; acceptance 9.1–9.6.
Dependency corrections: migration backups precede every new schema; 2.1 then shared retry 2.5 precede
new adapters; Code confinement/permissions and turn checkpoints precede autonomous verification;
Research evaluation baseline precedes changes, and evidence schema 7.3 precedes orchestrator 7.2.

**Security:** exact-pinned patched Electron in manifest, lock and builder configuration; audited Python
and npm chains; approved Tailwind 4 migration using its Vite plugin, preserving visual behavior and the
820/1100 px tiers. Do not hide advisories or force incompatible dependency downgrades.

**Architecture:** retain Electron/React/TypeScript/FastAPI/SQLite/CodeMirror. Incrementally extract
run lifecycle and Research from the large WebSocket handler. Keep one active socket with per-session
cached state and durable replay. Autosave coordination survives drawer unmount and orders writes.
Extend provider-neutral content parts/capabilities/errors; unknown usage remains unknown; persist
partial output with failed/cancelled outcomes. Regenerate typed API contracts for route/schema changes.

**Persistence and safety:** ordered SQLite migrations, backup API before upgrades, five retained backups,
forward-schema refusal. Tool decisions layer global → workspace → session without bypassing confinement,
execution profiles or structural denials. Serialize mutating turns per canonical workspace. Checkpoints
include command side effects, new/deleted/binary files and exclude user .git internals; rollback uses
conflict validation, journaling, staged replacement and recovery, not a claim of OS multi-file atomicity.
Restart resume is explicit and never automatically repeats side effects.

**Graph:** spike initial and incremental paths; background per-file graphify extraction and local directed
index, with our tree-sitter incremental path if the subsecond target fails. Compare initial extraction
strategies rather than assuming the slower library path meets the full-index target. Use lazy Sigma,
graphology and worker ForceAtlas2/dagre/radial layouts; label uncertain relationships; app-data output only.

**Research:** clarify → editable plan → bounded parallel workers (default at most three) → reflect →
evidence-only synthesis → claim verification → limitations/confidence. Persist evidence, stages, budgets
and actual source availability; retain SSRF protections for cache/robots/favicons. Include steering,
explicit resume, evidence reuse and table-preserving Markdown/PDF/DOCX exports.

**Verification:** failing regression first for behavior, per-task gate plus secret scan before commits;
record all task/defect evidence in PROGRESS/AUDIT. Final checks include 272 screenshots plus new flows,
zero serious/critical axe findings, keyboard review, clean app consoles, 200-message performance,
entry <500 KiB/lazy <700 KiB, graph incremental <1 s/full ~100k LOC <60 s, research 15-question before/after
evaluation, clean audits, frozen Windows smoke checks and README-only setup at a path with spaces.
Independent final review and FINAL_REPORT distinguish verified behavior from unavailable live/platform checks.

**Owner choices:** leave license undecided; prepare notices; US$5 total OpenRouter spend including workers,
titles, compaction and eval calls; keys only through Settings. Keep 2.1.3 until 8.5, then propose 3.0.0.
Signing, Linux build, hosted CI, NVIDIA-dependent vLLM and unavailable live-provider checks are reported
prerequisites, never invented passes.

Ordered work to take open Friday (CODE_CHAT) from its audited state ([AUDIT.md](AUDIT.md)) to the bar in
[docs/OVERHAUL_SPEC.md](docs/OVERHAUL_SPEC.md). Progress is tracked task by task in [PROGRESS.md](PROGRESS.md);
decisions are recorded in [docs/DECISIONS.md](docs/DECISIONS.md). The previous plan (three-mode
specialization, 2.1.x) is archived in [docs/history/](docs/history/2.1-three-mode-plan.md).

Sizes: **S** up to half a day of focused work, **M** one to two days, **L** three days or more.
Every task ends with the gate in [How a task is done](#how-a-task-is-done) and its own commit.

## Recommendations (spec Phase 0 step 6)

### (a) Desktop vs web vs both — **desktop (Electron) only; keep the browser path for development and tests**

- The product already is a hardened Electron app: sandboxed renderer, context isolation, seven production
  fuses, loopback-only backend with a per-launch token, signed-build hooks, NSIS and portable installers that
  boot in smoke tests. Rebuilding that on Tauri would be a rewrite with no requirement driving it.
- A web deployment would need real multi-user authentication, TLS, per-user secret storage and a different
  threat model for the code-execution tools. None of that is in the spec's feature list, and the spec says
  not to over-engineer. The Docker Compose deliverable in Phase 8 therefore does not apply (ADR-001).
- The backend already serves the built renderer to a browser on loopback; that path stays for development and
  for the Playwright suite, which is how the e2e tests run headless in CI.

### (b) Graphify engine — **hybrid: graphify's per-file parsers, our own incremental index**

Measured in Phase 0 (AUDIT.md section 7) on this laptop:

- graphify parses every language the spec requires and its full extraction meets the initial-index target:
  about 55 s for pydantic (178k LOC) and excalidraw (194k LOC), i.e. roughly 30 s per 100k LOC.
- Its incremental path does not come close to the target: `graphify update` after a one-line change takes
  50–70 s (98 s with nothing changed), because it re-resolves and rewrites the whole graph.
- Its graph lacks what the spec's graph model needs (node kind, line ranges, signature, docstring, LOC,
  directories, packages, test edges), and it is a separate CLI that the packaged app does not ship (B-003).

So neither pure option fits. Option (a) as the spec words it (consume `graph.json`) fails the incremental
target; option (b) (re-implement 25-language parsing and cross-file resolution) throws away the hardest,
best-tested part. The plan:

1. Pin `graphifyy==0.9.31` as a backend dependency and bundle it (Apache-2.0; ship its LICENSE and NOTICE).
2. **Initial build:** run graphify's library extraction in a background worker with its cache and output in
   `<DATA_DIR>/graphs/<workspace>/` (never in the repo unless the user opts in).
3. **Incremental:** a file watcher re-parses only changed files with graphify's per-file extractors, replaces
   their nodes and edges in our own SQLite-backed index, and re-resolves just the affected cross-file edges
   by name — target under 1 s. A debounced background full resolution later reconciles anything the fast path
   resolved approximately.
4. **Enrichment** (ours): node kind, end line, signature, docstring, LOC, language, git churn, last modified,
   directory and external-package nodes, test → code edges, via a tree-sitter outline pass using the grammars
   graphify already brings.

If the Phase 6 spike shows the per-file path cannot hit the target either, fall back to option (b) for
the incremental path only and record the change in DECISIONS.md (ADR-003).

### (c) Stack changes — **none**; additions only

Keep React/Vite/TS/Zustand, FastAPI/Python, SQLite, Qdrant + FastEmbed, Electron. Additions, each pinned to an
exact version checked against the registry when added:

| Need | Addition | Why this one |
| --- | --- | --- |
| WebGL graph | `sigma` 3 + `graphology` (+ ForceAtlas2, Louvain, metrics, shortest-path) | Smooth with thousands of nodes; layouts run in workers; MIT. Replaces the hand-written Canvas 2D renderer, whose O(n²) layout cannot reach the target size — a rewrite, justified here as the spec's rule 3 asks. |
| Hierarchical layout | `elkjs` (in a worker) | Layered dependency layout with ports. |
| Terminal | `@xterm/xterm` 6 + `pywinpty` (Windows) / stdlib `pty` (Linux) | Real PTY for `run_command` and an interactive terminal. |
| Diff review | `@codemirror/merge` | Unified and side-by-side views with per-chunk accept/reject on the editor we already ship. |
| Maths, diagrams | `katex`, `mermaid` (both lazy) | Spec rendering requirements. |
| Research | `trafilatura`, `python-docx` | Main-content extraction; DOCX export. |
| Quality gates | ESLint + typescript-eslint + react-hooks + jsx-a11y, Prettier, `mypy` (strict, pydantic plugin), `pre-commit`, `@playwright/test`, `@axe-core/playwright` | Spec Phase 1 and 8 gates. |

The research loop is also restructured into an orchestrator with parallel workers (spec Phase 7 pipeline);
that is a rewrite of `build_research_loop`'s shape, not of its tools.

## Scope decisions (confirmed during planning, 2026-10-02)

- Editor: **CodeMirror 6 stays** (no Monaco): it is integrated, tested and inside the bundle budget, and
  `@codemirror/merge` covers the per-hunk review requirement.
- Chat should-haves **in scope**: web search + fetch in chat, the canvas panel, projects.
- **Deferred:** MCP client support (Code mode should-have). Reason: chosen out of scope for this overhaul;
  revisit after Phase 9. Recorded so it is not mistaken for a gap that was missed.
- Live verification: local Ollama and OpenRouter (your key, entered in Settings). The native Anthropic
  adapter and the Tavily/Exa/Brave adapters are verified with recorded fixtures only and reported as not run
  live; the "search configured" research scenario runs against a local SearXNG container.

## Ordered tasks

Order inside a phase is the execution order. `→ B-nnn` / `→ G-n.n` point at the AUDIT.md items closed.

### Phase 1 — Foundations

| # | Task | Size | Closes |
| --- | --- | --- | --- |
| 1.0 | Security patch first: Electron ≥ 43.5.0, pypdf ≥ 6.19.0, urllib3 ≥ 2.8.0, refresh dev-tool advisories; re-run fuses + smoke | S | B-005–B-008 |
| 1.1 | README install path fixed and scripted (`scripts/setup.ps1`, `setup.sh`), verified from a fresh clone at a path with spaces | S | B-001, B-002, B-013, B-014, G-1.1 |
| 1.2 | Strict typing: type-check Vite/Vitest configs; mypy strict + pydantic plugin over `backend/app`, all errors fixed properly, the 4 `type: ignore`s removed | L | G-1.2 |
| 1.3 | Lint and format: ESLint flat config + Prettier (frontend, desktop, e2e), `[tool.ruff]` lint + format, one mechanical format commit, `.pre-commit-config.yaml` | M | G-1.3 |
| 1.4 | Test harness: e2e suite wired as `npm run e2e`; mock provider record/replay (real Ollama/OpenRouter streams → redacted JSON fixtures); coverage reports | M | G-1.4 |
| 1.5 | CI: update the restored build workflows and add `ci.yml` (Windows + Ubuntu: install, lint, typecheck, unit, integration, e2e on mocks, build); YAML validated locally | M | G-1.5 |
| 1.6 | One typed config with startup validation; `.env.example` in sync and tested; no silent mock fallback | M | G-1.6 |
| 1.7 | Redaction on every log path including backend stderr; no raw exception text in user messages; tests | S | B-022, G-1.7 |
| 1.8 | Errors: FastAPI catch-all with `{code, message, hint}` (and the CSP on every response); one error-code registry → OpenAPI → TS union; frontend `unhandledrejection`/`error` handlers and per-panel boundaries with retry; the 18 swallowed exceptions handled | M | B-015, B-020, B-021, G-1.8 |
| 1.9 | Structured JSON logging, rotating file in `<DATA_DIR>/logs`, correlation IDs; quiet client-disconnect noise; Export diagnostics (redacted zip) | M | B-030, G-1.9 |
| 1.10 | Migration runner with ledger for `code_chat.db`; SQLite-backup before any migration of either DB (keep 5); upgrade test from a v7 fixture | M | G-1.10 |

### Phase 2 — Shared core

| # | Task | Size | Closes |
| --- | --- | --- | --- |
| 2.1 | Provider interface v2: content parts (text/image/PDF), reasoning control, tool_choice, stop, cache hints, typed error taxonomy | M | G-2.1 |
| 2.2 | Anthropic adapter (httpx SSE under `http_limits`): tools, adaptive thinking + `output_config.effort`, Haiku `budget_tokens`, signed thinking blocks round-tripped, prompt caching, image + PDF blocks, Models API; recorded fixtures | L | G-2.2 |
| 2.3 | OpenAI-compatible provider kind (OpenAI, LM Studio, other servers), `max_completion_tokens`, model list; OpenRouter live check | M | G-2.3 |
| 2.4 | Capability flags per model drive the UI | M | G-2.4 |
| 2.5 | One retry policy (backoff + full jitter, retry-after, 429/5xx/529), timeouts, cancellation | S | G-2.5 |
| 2.6 | Streaming pipeline: per-block Markdown memoization; partial answers kept as incomplete messages; failed runs saved as failed with their error code | M | B-009, B-010, B-024, G-2.6 |
| 2.7 | Tool runtime: per-tool allow/ask/deny over capability presets; "allow for this session"; approval timeout; dispatch timeouts; full output kept + "View full output"; audit duration and decision | L | G-0.2, G-2.7 |
| 2.8 | Context management: real token counts, meter, model-written compaction (also within a turn) shown in the transcript | L | B-018, G-2.8 |
| 2.9 | Usage and cost ledger per call/message/run/session; price table (Anthropic dated, OpenRouter live, local free, overridable) | M | B-023, G-2.9 |

### Phase 3 — App shell, design system, UI sweep

| # | Task | Size | Closes |
| --- | --- | --- | --- |
| 3.1 | Global navigation (Home + Chat/Code/Research everywhere, consistent names); per-mode state kept (conversation, scroll, panels; runs continue) | M | B-040, G-0.5, G-3.1, G-3.2 |
| 3.2 | Settings save on change with "Saved" status; X/Esc return to the previous view; a section nav that works at 360 px | M | B-016, B-037, G-0.6, G-3.3 |
| 3.3 | Palette on every screen with navigation and actions; Ctrl+/ reference; global shortcut layer (fixes Ctrl+N) | M | B-012, G-3.4 |
| 3.4 | Tokens: shadow, z-index and motion scales; replace raw values; guard test | M | G-3.5 |
| 3.5 | Shared primitives (Button, IconButton, Dialog, Menu, Toast with actions, Tooltip, Tabs, Skeleton, Empty/Error states) and migration onto them | L | G-3.7 |
| 3.6 | Explicit async states on every surface | M | G-3.8 |
| 3.7 | UI sweep: every UI item in AUDIT.md + the spec checklist (narrow-width panels and top bar, paste/drop, overflow, flicker, stale state, modals, console zero, timestamps via one `Intl` helper, theme toggle, React Query removal, one `/runs` poller) | L | B-027, B-028, B-033–B-036, B-038+, G-3.6, G-3.9 |
| 3.8 | Re-run the screenshot audit (`AUDIT_LABEL=after-phase3`) and record before/after | S | — |

### Phase 4 — Chat mode

| # | Task | Size | Closes |
| --- | --- | --- | --- |
| 4.1 | Message tree (migration: parent + active leaf, backfill); regenerate; edit → branch; ‹ n/m › | L | G-4.1 |
| 4.2 | Markdown: language-less fences, wrap toggle, KaTeX, Mermaid (strict, rendered as an image) | M | B-011, G-4.2 |
| 4.3 | Thinking stored with its message (migration) so it survives reloads; verified with Anthropic (fixtures) and OpenRouter reasoning (live) | S | B-041, G-4.3 |
| 4.4 | Attachments: images, PDFs, text/code by picker, drop and paste; previews; size/type errors; sent as content parts or extracted text | L | G-4.4 |
| 4.5 | Conversation list: model titles, pin, soft delete with Undo, FTS5 search with snippets | M | G-4.5 |
| 4.6 | Per-conversation model/effort/system prompt; presets; global custom instructions | M | G-4.6 |
| 4.7 | Usage and cost per message and conversation | S | G-4.7 |
| 4.8 | Export Markdown/JSON; import JSON | S | G-4.8 |
| 4.9 | Shortcuts: Ctrl+N, Esc, Up, Ctrl+Shift+C | S | G-4.9 |
| 4.10 | Web search + fetch in chat with citations (when a search source is configured) | M | G-4.10 |
| 4.11 | Canvas panel: copy, download, versions | M | G-4.11 |
| 4.12 | Projects: grouping, shared instructions, project-scoped library | L | G-4.12 |

### Phase 5 — Code mode

| # | Task | Size | Closes |
| --- | --- | --- | --- |
| 5.1 | Recent workspaces; workspace always in header; permission-mode selector in the conversation | S | G-5.1 |
| 5.2 | Confinement hardening (junctions, case, long paths, resolve→write race); `.gitignore` without ripgrep; binary detection | M | G-5.2, G-5.3 |
| 5.3 | AGENTS.md/CLAUDE.md nearest-first incl. subfolders, size-capped; README on demand only | S | G-5.4 |
| 5.4 | Tools: glob, git, web; bundled ripgrep `grep`; real-PTY `run_command`; `todo` and `graph_query` names; per-tool permissions | L | G-5.6 |
| 5.5 | Agent loop: automatic verification after edits, failures fed back, turn + cost budget, consistent cancel | M | G-5.5 |
| 5.6 | Permission modes Plan / Ask / Auto-edit / Full auto; editable allowlist + built-in denylist; remembered approvals | M | G-5.7 |
| 5.7 | Diff review with per-hunk accept/reject + accept-all (approval dialog and Changes panel) | L | G-5.8 |
| 5.8 | Turn checkpoints (incl. command side effects, new/deleted files), atomic server-side rollback, independent of retention | L | G-5.9 |
| 5.9 | Trace: server timings, approval decision, full output | S | B-017, G-5.10 |
| 5.10 | Workbench: interactive xterm terminal (user shell on a PTY), more CodeMirror languages, layout persistence verified | L | G-5.11 |
| 5.11 | @-mention chips with combobox semantics | S | G-5.12 |
| 5.12 | Session history per workspace with resume | S | G-5.13 |

### Phase 6 — Graphify

| # | Task | Size | Closes |
| --- | --- | --- | --- |
| 6.0 | Spike: per-file extractor + name-based re-resolution on pydantic/excalidraw; confirm < 1 s or switch the incremental path (ADR-003) | S | G-6.1 |
| 6.1 | Engine: pinned + bundled graphify; app-data cache; watcher; background builds with real progress | L | B-003, B-019, G-6.4 |
| 6.2 | Enrichment + graph model (kinds, metadata, directories, packages, test edges) | L | G-6.2 |
| 6.3 | Graph services: search, metrics, communities, cycles, entry points, hubs, orphans, path, impact, N-hop, module summary | M | G-6.6 |
| 6.4 | Sigma/graphology renderer, worker layouts (ForceAtlas2, ELK, radial), semantic zoom, colour/size modes, minimap, breadcrumb, legend, fit, keyboard | L | G-6.5 |
| 6.5 | Interactions: search, details, open at line, hover, filters, focus N-hop, path, impact, insights, export PNG/SVG/JSON/GraphML | L | G-6.6 |
| 6.6 | Integration: show in graph, `graph_query` tool, live agent highlights, diff nodes, architecture overview (+ opt-in LLM summary with cost estimate) | M | G-6.7 |
| 6.7 | Measure and record: initial index, one-file incremental, FPS with thousands of nodes | S | — |

### Phase 7 — Research

| # | Task | Size | Closes |
| --- | --- | --- | --- |
| 7.1 | Eval set (15 questions) + scorer; baseline on the current pipeline | M | G-7.9 |
| 7.2 | Orchestrator: clarify, editable plan, parallel workers, reflect loop, synthesis from evidence, claim verification, limitations | L | B-026, B-031, G-7.1 |
| 7.3 | Evidence model migration (claim, excerpt, URL, title, publisher, author, date, locator); hash dedupe | M | G-7.2 |
| 7.4 | Sources: Exa, Brave; arXiv, OpenAlex, Semantic Scholar, Wikipedia; library documents incl. DOCX + URL ingest | L | G-0.3, G-7.3, G-7.4 |
| 7.5 | Fetching: trafilatura (keeps headings), persistent cache, per-domain rate limits, robots.txt | M | B-032, G-7.5 |
| 7.6 | Source quality ranking, dates shown | S | G-7.6 |
| 7.7 | "Limited sources" labelling in UI and report, stored per run so it survives reopening; uncited model-knowledge claims marked | S | B-044, G-0.3 |
| 7.8 | Prompt-injection tests; workers read-only | S | G-7.7 |
| 7.9 | UI: presets + budgets + live cost; trace with favicons; steer; hover excerpts; follow-ups; MD/PDF/DOCX with tables; resume | L | B-025, G-7.8 |
| 7.10 | Re-run the eval; record before/after | S | — |

### Phase 8 — Hardening

| # | Task | Size | Closes |
| --- | --- | --- | --- |
| 8.1 | Performance: virtualized lists, measured startup / time to first token / memory after 200 messages | M | G-8.1 |
| 8.2 | Accessibility: axe on every screen in e2e (zero serious/critical), keyboard, focus, contrast, reduced motion | M | G-8.2 |
| 8.3 | Security review and dependency audits | M | G-8.3 |
| 8.4 | Packaging: signing hook, auto-update hook (off without a feed), LICENSE (your choice) + THIRD_PARTY_NOTICES, bundled graphify + ripgrep; build + smoke | M | B-029, G-8.4 |
| 8.5 | Docs: README, docs/ARCHITECTURE.md, CONTRIBUTING, CHANGELOG, .env.example | M | G-8.5 |

### Phase 9 — Final verification

| # | Task | Size |
| --- | --- | --- |
| 9.1 | Fresh clone → install → run from the README only | S |
| 9.2 | All checks green; zero console errors on main flows | S |
| 9.3 | Every AUDIT item resolved or deferred with a reason | S |
| 9.4 | Acceptance scenarios (Chat, Code, Graphify, Research, Navigation), recorded | M |
| 9.5 | Independent review by a fresh subagent; fix findings | M |
| 9.6 | Final report with measured numbers, eval results, limitations, next steps | S |

## How a task is done

1. Re-read the spec section and PROGRESS.md.
2. Failing test first for any behaviour change (unit, integration or e2e as fits).
3. Implement; never silence errors with `any`, `@ts-ignore`, `# type: ignore`, bare `except` or skipped tests.
4. Gate: backend `pytest -W error`, ruff, mypy (from 1.2); frontend tsc, ESLint (from 1.3), vitest, build with
   bundle budget; e2e for touched flows; a real-app check; screenshots for UI changes.
5. Update AUDIT.md status, PROGRESS.md, DECISIONS.md.
6. Secret scan, then one conventional commit. No push, tag or force operation.

## Risks

| Risk | Likelihood | Mitigation |
| --- | --- | --- |
| Total scope is many weeks of work | Certain | Phase checkpoints; must-haves before should-haves; PROGRESS.md always current |
| mypy strict over 23k lines surfaces hundreds of errors | High | Fix module by module; no blanket ignores; L-sized task |
| graphify internals (per-file extractors) change between versions | Medium | Exact pin; adapter layer with tests on recorded outputs; ADR-003 fallback |
| PTY on Windows inside PyInstaller (ConPTY via pywinpty) | Medium | Spike early in 5.4; pipe fallback keeps commands working |
| Schema migrations (message tree, FTS5, evidence) | Medium | Automatic backup (1.10), ledger, forward fence, upgrade tests from a v7 fixture |
| Live-only behaviour of providers not covered by fixtures | Medium | OpenRouter + Ollama live checks; native Anthropic reported as not run live |
| Bundle budget (graph, Mermaid, KaTeX, xterm, merge view) | Medium | Lazy chunks; budget enforced by the build |
| Haiku 4.5 retirement from 2026-10-15 | Certain | Cheap-model default chosen from the live Models API, with a Sonnet fallback |
| CI cannot run without a push; no signing certificate | Certain | YAML validated locally and the same commands run locally; reported in the final report |

## Questions for you (blocking only)

See the Phase 0 checkpoint message; the answers will be recorded here.
