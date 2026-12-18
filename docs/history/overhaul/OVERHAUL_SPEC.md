# CODE_CHAT: Production Overhaul Spec

## Context and mission

You are working in `C:\Users\Gowtham\Documents\APP\Projects\CODE_CHAT` on Windows (PowerShell). CODE_CHAT is one app with three modes:

| Mode     | What it must feel like                                                                                                                                                                  |
| -------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Chat     | A polished general assistant, on par with Claude.ai / ChatGPT                                                                                                                           |
| Code     | An autonomous coding agent scoped to a user-selected folder, on par with Claude Code / Codex, plus an interactive codebase graph ("Graphify") for understanding and navigating the repo |
| Research | A multi-step research agent that plans, searches, reads, verifies and writes cited reports, on par with leading deep-research products                                                  |

Your mission is to take the existing codebase to production quality: fix every functional and UI bug, close the feature gaps in this spec, and leave a project that a new user can install from the README, configure, and rely on daily.

An earlier spec proposed React + TypeScript + Vite + Tailwind on the frontend, a Python FastAPI backend, and SQLite + Chroma for storage. The actual code may differ. Trust the code, not that description.

This spec is saved at `docs/OVERHAUL_SPEC.md`. This is a long task and your context will be compacted along the way, so re-read the relevant section before starting each phase and keep `PROGRESS.md` current.

### Requirements carried over from earlier work (must still hold)

- Coding mode requires a workspace folder selector. This is the single most important coding feature. The selected folder is always visible, and every file tool is confined to it.
- Every agent tool can be individually set to allow, ask or deny.
- Research mode works with no search API key configured (no Tavily or similar). It falls back to key-free sources plus model knowledge, and the UI clearly labels the run as limited.
- Research uses a real agentic tool-calling loop, never a single prompt-and-answer.
- The user can always navigate back from any mode to home / the mode selector.
- Settings has a visible close control (X button and Esc) that returns the user to exactly where they were.

---

## Working rules

1. **Read before you write.** Don't assume the stack or architecture. Confirm it from the code, the configs, and by running the app.
2. **Version control.** Work on a branch named `overhaul/production`. If the folder isn't a git repo, run `git init` and commit the current state before changing anything. Make small, logical commits with conventional commit messages. Never force-push, rewrite history, or commit secrets.
3. **Fix before you rewrite.** Keep the existing stack unless it actively blocks a requirement. If a module is cheaper to rewrite than to fix, say so and why in `PLAN.md` before doing it.
4. **Ask first** before: changing framework or language, deleting files whose purpose is unclear, data or schema changes without a migration path, adding paid services or telemetry. Everything else inside this spec, proceed without asking.
5. **Verify, don't assume.** A task is done only when you have run it: build, lint, typecheck, tests, and the real app flow. Don't silence errors with `any`, `@ts-ignore`, `# type: ignore`, bare `except`, or skipped tests. Don't special-case code to make tests pass.
6. **Check current docs.** For libraries, APIs and model IDs, look up current documentation and the latest stable versions instead of relying on memory. Pin versions.
7. **Keep state in files.**
   - `PROGRESS.md`: current phase, done, in progress, next, blockers, decisions. Update it at the end of every task. If you resume after a break or compaction, read it first.
   - `AUDIT.md`: every issue found, with an ID, severity (P0 crash / data loss / security, P1 broken feature, P2 degraded UX, P3 polish), repro steps, and status.
   - `docs/DECISIONS.md`: short ADR-style notes for each significant choice.
8. **Use subagents well.** Use parallel subagents for read-only exploration and for auditing separate areas. At the end, use a fresh subagent that didn't write the code to review it (Phase 9).
9. **Windows-first, cross-platform-correct.** Use path libraries, never string-concatenated paths. Handle drive letters, backslashes, case-insensitive filesystems, spaces in paths, long paths, and CRLF line endings (preserve a file's existing line endings when editing). Use PowerShell-compatible commands.
10. **Don't over-engineer.** Build what this spec asks for, cleanly. No speculative abstractions and no features beyond the spec without asking.

### Checkpoints

- After Phase 0, stop and wait for my approval of `AUDIT.md` and `PLAN.md`.
- After each later phase, post a short checkpoint (what changed, what you verified and how, open issues), then continue to the next phase unless something needs my decision.

---

## Phase order

```
Phase 0  Discovery & audit  ──►  STOP for approval
Phase 1  Foundations (build, types, tests, CI, secrets, errors)
Phase 2  Shared core (providers, streaming, storage, tool runtime)
Phase 3  App shell, design system, navigation, full UI bug sweep
Phase 4  Chat mode
Phase 5  Code mode (coding agent)
Phase 6  Graphify (codebase graph)
Phase 7  Research mode (research agent)
Phase 8  Hardening (performance, accessibility, security, packaging, docs)
Phase 9  Final verification + independent review
```

Foundations and the shared core come first because every later phase depends on them being testable.

---

## Phase 0: Discovery and audit

1. Map the codebase: stack, entry points, folder structure, data flow for each mode, how the LLM is called, where state and data live, desktop vs web, how it is built and run.
2. Get it running locally. Record the exact steps and every failure.
3. Run every existing check (lint, typecheck, tests, build) and record the results.
4. Click through every screen and flow in the running app. Drive it with Playwright and take screenshots at widths 360, 768, 1280 and 1920 px, in light and dark themes. Check the devtools console on every screen. Log every bug in `AUDIT.md` with repro steps.
5. Compare the current state against every section of this spec and list the gaps.
6. Write:
   - `AUDIT.md`: architecture map, how to run, check results, bug list with severity, gap list.
   - `PLAN.md`: ordered task list per phase, risks, size estimates (S/M/L), and your recommendation with reasoning on: (a) desktop (Tauri/Electron) vs web vs both; (b) Graphify engine: integrate the open-source graphify project vs build a native indexer (see Phase 6, Indexing engine); (c) any stack changes.
   - Up to 5 questions for me, only ones that block the plan.

Then stop.

---

## Phase 1: Foundations

- Clean install from scratch works with documented commands on Windows.
- Strict typing on (TypeScript `strict`; mypy or pyright for any Python). Fix the resulting errors properly.
- Linter and formatter configured and passing, with a pre-commit hook.
- Test harness for unit and integration tests, and Playwright for e2e. Add a mock LLM provider with recorded fixtures so agent loops can be tested deterministically without API calls.
- CI (GitHub Actions): install, lint, typecheck, test and build on Windows and Linux.
- Config: one typed config module, `.env.example`, and validation on startup with clear error messages.
- Secrets: API keys live in the OS credential store (Windows Credential Manager via keyring, keytar or the Tauri equivalent). Never in plaintext files, localStorage or logs. Redact keys in all logs and error reports.
- Errors: global error boundary in the UI, global handlers for unhandled rejections and exceptions, typed errors across the frontend/backend boundary, and user-facing messages that say what happened and what to do next.
- Logging: structured, leveled, rotating log file in the app data directory, plus an "Export diagnostics" action in settings.
- Persistence: SQLite with versioned migrations, stored in the OS app data directory, with an automatic backup before each migration.

---

## Phase 2: Shared core

### Provider layer

- One interface for all model providers covering streaming, tool use, vision, extended thinking, cancellation and usage reporting.
- Anthropic is first-class: streaming, tool use, extended thinking / effort, prompt caching, vision and PDF input. Fetch the model list from the API and confirm current model IDs at https://docs.claude.com rather than hard-coding from memory. Suggested defaults to confirm: Opus 5.5 (`claude-opus-5-5`) for agent orchestration, Sonnet 5.5 (`claude-sonnet-5-5`) for chat and sub-workers, Haiku 4.5 for titles, summaries and cheap extraction. All of these are user-configurable per mode.
- An OpenAI-compatible adapter with a custom base URL, which covers OpenAI, OpenRouter and local servers such as Ollama, LM Studio and vLLM.
- Capability flags per model (tools, vision, thinking, context size) drive the UI, so unsupported options are hidden instead of failing at request time.
- Reliability: retries with exponential backoff and jitter on 429, 5xx and overloaded errors; respect `retry-after`; request timeouts; clean cancellation that aborts the request and leaves state consistent.

### Streaming engine

One streaming pipeline used by all three modes. Batch UI updates (requestAnimationFrame) so long streams stay smooth, and preserve partial content when a stream fails.

### Tool runtime

A shared registry for agent tools with: input schema validation, per-tool permission (allow / ask / deny), approval prompts, timeouts, output truncation with a "view full output" option, and an audit log of every call (inputs, outputs, duration, approval decision).

### Context management

Token counting, a context-window meter, and automatic compaction (summarizing older turns) when nearing the limit, with the summary visible to the user.

---

## Phase 3: App shell, design system, navigation, UI bug sweep

### Navigation

- A Chat / Code / Research switcher visible from everywhere (sidebar or top tabs), plus home.
- Switching modes preserves each mode's state: open conversation, scroll position, and running tasks keep running.
- Settings opens as a panel or modal with X and Esc to close, returning to the previous view. Changes save immediately and persist across restarts.
- Command palette (Ctrl+K) for navigation and actions, and a keyboard-shortcut reference (Ctrl+/).

### Design system

- Tokens for color, spacing, type scale, radius, shadow and motion. No ad-hoc values in components.
- Light, dark and system themes, with no flash of the wrong theme on load.
- Shared components (buttons, inputs, menus, dialogs, toasts, tooltips, tabs, skeletons) used consistently.
- Every async surface has explicit states: idle, loading, streaming, success, empty, error, cancelled.

### UI bug sweep

Fix every UI item in `AUDIT.md`, and specifically check for these common defects:

- Auto-scroll fighting the user during streaming. It should follow only when the user is already at the bottom, and otherwise show a "jump to latest" button.
- Composer: autosize with a max height, Enter sends and Shift+Enter adds a newline, IME composition never sends, no double-submit, draft persisted per conversation, pasting images and files works.
- Horizontal overflow from code blocks, tables, long URLs or long unbroken strings.
- Flicker, or the whole message list re-rendering on each token.
- Stale state after switching conversations or modes.
- Modals without focus trap, Esc, focus return or scroll lock. Dropdowns and tooltips clipped or rendered behind other layers.
- Sidebar collapse state and resizable panes not persisting.
- Missing empty, loading or error states.
- Any console errors or warnings: React key warnings, unhandled promise rejections, leaked listeners, EventSources or timers. Target is zero.
- Inconsistent spacing, icon sizes, alignment, text truncation, and hover / focus / active states.
- Timestamps not in the local time zone or without sensible relative formatting.

After the sweep, re-run the Phase 0 screenshot pass and compare before/after.

---

## Phase 4: Chat mode

### Must have

- Streaming with stop, regenerate and copy. Edit any earlier user message and resend, which creates a branch; navigate branches (‹ 2/3 ›).
- Rendering: GFM markdown, syntax-highlighted code blocks (language label, copy, wrap toggle), LaTeX (KaTeX), Mermaid and tables. All model output is sanitized; raw HTML never executes.
- Collapsible thinking display when extended thinking is on.
- Attachments: images, PDFs and text/code files via picker, drag-and-drop and paste, with previews and clear size/type errors.
- Conversation list grouped by date, with auto-generated titles, rename, pin, delete with undo, and full-text search over titles and content (SQLite FTS5).
- Per-conversation model, thinking/effort and system prompt; reusable presets; global custom instructions.
- Usage: tokens and estimated cost per message and per conversation.
- Export a conversation as Markdown and JSON; import JSON.
- Shortcuts: Ctrl+N new chat, Esc stop, Up arrow edits the last message, Ctrl+Shift+C copies the last response.

### Should have (after the must-haves; confirm scope in PLAN.md)

- Tools in chat: web search and URL fetch when configured, with visible citations.
- A side panel ("canvas") for long code or documents the model produces, with copy, download and versions.
- Projects that group conversations with shared instructions and files.

---

## Phase 5: Code mode (coding agent)

### Workspace

- Native folder picker, a recent-workspaces list, and the current workspace always visible in the header.
- All file tools confined to the workspace: resolve real paths, block `..` traversal and symlink escapes, refuse anything outside the root.
- Respect `.gitignore`; skip binary and very large files sensibly.
- Read project instructions from `AGENTS.md` or `CLAUDE.md` in the workspace when present.

### Agent loop

- Iterative: understand → plan (visible todo list) → act → verify (run tests / lint / typecheck) → iterate, until done or the turn or cost budget is reached. Never single-shot.
- Cancel at any point, leaving files consistent.
- After edits, run the project's checks and feed any errors back to the agent.

### Tools

`list_dir`, `glob`, `grep` (ripgrep), `read_file` (line ranges), `edit_file` (exact-match replace that fails clearly when the match isn't unique), `write_file`, `run_command` (real PTY, streamed output, timeout, cancel, working directory = workspace), `git` (status, diff, log, branch, commit), `graph_query` (see Phase 6), `todo`, and web fetch/search when configured. Each tool is individually allow / ask / deny.

### Permission modes

- **Plan**: read-only.
- **Ask**: approve each edit and command.
- **Auto-edit**: edits apply automatically; commands still ask.
- **Full auto**: with a user-editable command allowlist and a built-in denylist for destructive commands (recursive deletes outside the workspace, disk formatting, credential access and similar).

Approvals can be remembered for the rest of the session.

### Review and safety

- Every edit shown as a diff (unified and side-by-side) with per-hunk accept/reject and accept-all.
- Automatic checkpoint before each agent turn, with one-click rollback of any turn, independent of the user's own git history.
- A tool-call trace in the UI: each call, its inputs, collapsible output, duration and approval decision.

### Workbench UI

- File tree, Monaco editor with tabs, integrated terminal (xterm.js), agent conversation panel, diff review panel and the graph view, in resizable panes with the layout persisted.
- @-mentions for files and symbols in the prompt.
- Session history per workspace, with resume.

### Should have

MCP client support so users can add MCP servers as extra tools.

---

## Phase 6: Graphify (interactive codebase graph)

Purpose: let the user, and the agent, understand an unfamiliar codebase and navigate it by structure instead of by grep.

### Indexing engine (decide in Phase 0)

There is an open-source project called graphify (search GitHub for "graphify", e.g. safishamsi/graphify and Graphify-Labs/Graphify) that parses code locally with tree-sitter plus a call-graph pass, detects communities, and writes a `graph.json`. Evaluate it against our needs: license compatibility, Windows support, speed on a large repo, incremental updates, language coverage, and the cost of bundling it (it is Python). Then choose one:

- **(a)** Use graphify's local code-parsing path as the indexing backend and consume its `graph.json`, or
- **(b)** Build a native tree-sitter indexer in our own stack.

Either way, the visualization and agent integration below are ours, built natively into the app. Don't just embed a static HTML export. Any LLM-based extraction (docs, images, natural-language summaries) is opt-in and shows an estimated cost first, because it spends tokens. Code parsing stays local and token-free.

### Graph model

- **Nodes:** directory, file, module, class, interface/type, function/method, exported constant, external package.
- **Edges:** contains, imports, calls, extends/implements, references, tests (test → code under test).
- **Node metadata:** path, line range, language, signature, docstring, LOC, git churn, last modified.
- **Languages:** at minimum TS/JS/TSX/JSX, Python, Rust, Go, Java and C/C++. Other languages fall back to file-level import edges.
- **Incremental:** content hash per file and a file watcher; re-index only changed files in a background worker with visible progress, never blocking the UI. Cache each workspace's graph in the app data directory, not inside the user's repo unless they opt in.

### Visualization

- A WebGL renderer that stays smooth with thousands of nodes (for example Sigma.js + graphology; justify the choice in `docs/DECISIONS.md`). Layout computation runs in a web worker.
- Semantic zoom: open at the module/directory level as clusters, expand into files, then into symbols. Any cluster can be collapsed or expanded.
- Layouts: force-directed (ForceAtlas2), hierarchical (ELK or dagre) for dependency flow, and a radial ego-graph around a selected node.
- Color by community (Louvain/Leiden), directory or language. Size by degree, PageRank or LOC.
- Minimap, breadcrumb of the current focus, legend, fit-to-screen and keyboard navigation.

### Interactions

- Fuzzy search for files and symbols that jumps to and highlights the result.
- Click a node for a details panel (signature, docstring, callers, callees, imports, imported-by, tests). Double-click to open it in the editor at the right line.
- Hover highlights direct neighbors and dims everything else.
- Filters by edge type, node type, language and directory, plus one-click hiding of tests, vendored and generated code.
- Focus mode showing the N-hop neighborhood of a node.
- Path finding: the shortest dependency or call path between two nodes, highlighted hop by hop.
- Impact analysis: everything that transitively depends on a node ("blast radius"), with a count.
- Insights panel: entry points, hub nodes, import cycles (highlighted on the graph), orphan or possibly dead code, and the largest communities with their key files.
- Export as PNG, SVG, JSON and GraphML.

### Integration

- Editor ↔ graph: "Show in graph" from any file or symbol; selecting a node opens the code.
- Agent ↔ graph: the `graph_query` tool (find symbol, callers, callees, path, impact, module summary) so the agent navigates by structure before grepping. Files the agent reads or edits are highlighted live in the graph, and a diff's affected nodes can be highlighted.
- Onboarding: an "Architecture overview" view generated from the graph (modules, layers, key flows). The structure is computed locally; the optional prose summary uses the LLM and is opt-in.

### Performance targets

Measure and report real numbers rather than asserting them: initial index of a ~100k-LOC repo well under a minute on a typical laptop; an incremental update for one changed file under one second; smooth pan and zoom with a few thousand visible nodes, relying on clustering beyond that.

---

## Phase 7: Research mode (research agent)

### Pipeline

```
Question
   │
   ▼
Clarify (optional, at most 3 questions, skippable)
   │
   ▼
Plan: research brief + sub-questions ──► shown to user, editable
   │
   ▼
Parallel workers (one per sub-question, each with its own context)
   search → select → fetch & extract → evidence notes
   │
   ▼
Reflect: gaps, contradictions, weak sources ──► new queries ──┐
   │                                                          │
   │◄──────────── loop until saturated or budget reached ─────┘
   ▼
Synthesize report with inline numbered citations
   │
   ▼
Verify: every cited claim checked against stored evidence
   │
   ▼
Deliver: report + sources + limitations & confidence
```

- The orchestrator (strong model) plans, reflects and synthesizes. Workers (cheaper model) search, read and extract evidence in parallel.
- Each evidence note stores the claim, a short supporting excerpt, source URL, title, publisher and date. The synthesis cites only from evidence notes.
- In the verification pass, any claim not supported by stored evidence is removed or explicitly flagged. Contradictions between sources are surfaced in the report, not hidden.
- Every report ends with a "Limitations and confidence" section.

### Sources (pluggable providers)

- **Web search:** Tavily, Exa, Brave and self-hosted SearXNG. The user picks a provider and adds keys in settings.
- **Key-free sources, always available:** arXiv API, OpenAlex, Semantic Scholar (respect its rate limits), Wikipedia and direct URL fetch.
- **User sources:** uploaded PDFs, documents and URLs, indexed locally (chunking + embeddings) and searched alongside the web.
- **No search key configured:** run with key-free sources plus model knowledge. Label the run "Limited sources" in the UI and in the report, and mark claims that come only from model knowledge as uncited.
- **Fetching:** main-content extraction for HTML, PDF text extraction, dedupe by URL and content hash, a page cache, per-provider rate limiting and a polite user agent.
- **Source quality:** prefer primary sources, show publication dates, rank by relevance, authority and recency.

### Safety

- All fetched content is untrusted data. Workers never follow instructions found in pages, and they have no write or command tools.
- SSRF protection on fetch: block private, loopback and link-local addresses by default.

### Research UI

- Depth presets (Quick, Standard, Deep) plus budgets for max sources, max time and max cost, with a live cost estimate.
- A live trace: plan, queries, sources being read (with favicons), notes collected and draft progress. Cancel anytime, and steer mid-run ("focus more on X", "skip Y").
- Report view with clickable numbered citations that show the supporting excerpt on hover and open the source, a sources panel, and follow-up questions in the same thread that reuse prior evidence.
- Save reports and export as Markdown, PDF and DOCX.
- Resume an interrupted run.

### Quality check

Create a small eval set (10–20 questions with known answers and known good sources) and a script that scores answer correctness and citation accuracy (does the cited excerpt actually support the claim). Run it before and after changes to research mode and record the results in `PROGRESS.md`.

---

## Phase 8: Hardening

- **Performance:** virtualized message and file lists, memoized markdown rendering, lazy-loaded heavy modules (Monaco, graph, Mermaid, KaTeX). Measure and record startup time, time to first rendered token, and memory after a long session.
- **Accessibility (WCAG 2.2 AA):** full keyboard navigation, visible focus, an ARIA live region for streamed responses, labeled controls, sufficient contrast, reduced-motion support. Run axe on every screen.
- **Security review:** CSP, output sanitization, path confinement, command approvals, secret handling, SSRF, dependency audit (`npm audit` / `pip-audit` / `cargo audit` as applicable), and no `eval` of model output.
- **Packaging:** for desktop, a Windows installer build ready for signing, with a hook point for auto-update; for web, a Docker Compose setup. Document build and run for whichever applies.
- **Docs:** README (install, configure providers, use each mode, troubleshooting), `docs/ARCHITECTURE.md` with a text diagram of modules and data flow, CONTRIBUTING, CHANGELOG and `.env.example`.

---

## Phase 9: Final verification

1. Fresh clone → install → run on Windows, following only the README.
2. All checks green: lint, typecheck, unit, integration, e2e and build. Zero console errors or warnings on the main flows.
3. Every `AUDIT.md` item resolved, or deferred with a written reason.
4. Walk through these acceptance scenarios and record the results:
   - **Chat:** a 200-message conversation scrolls and streams smoothly; editing an early message creates a navigable branch; a PDF and an image attach and work; search finds an old message; export works.
   - **Code:** select a real repo and ask the agent to add a small feature with a test. It plans, edits with diffs I can accept per hunk, runs the tests, and iterates to green. Rolling back a turn restores files exactly. A denied tool is never called.
   - **Graphify:** index a real repo of meaningful size; open at module level; search a function and open it in the editor; show its callers; find a path between two symbols; run impact analysis; see an import cycle highlighted; watch the graph update after editing a file; see the files the agent touched highlighted.
   - **Research:** with no keys, a run completes in limited-sources mode and is clearly labeled. With a search key, a Deep run produces a report in which every citation's excerpt supports its claim. Cancel and resume both work.
   - **Navigation:** move between home, all three modes and settings in every direction; closing settings returns to the previous view; each mode's state is preserved.
5. Independent review: spawn a fresh subagent that didn't write the code, give it this spec and the full diff, and ask it to find bugs, security issues and spec gaps. Fix what it finds.
6. Final report: what was fixed, what was built, measured performance numbers, eval results, known limitations and recommended next steps.

---

Start with Phase 0.
