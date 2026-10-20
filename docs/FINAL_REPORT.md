# Flow — production overhaul: final report

Flow (formerly "open Friday", renamed in this overhaul — ADR-031) is a
local-first desktop workspace for chat, coding and research with your own
model providers. This report closes the overhaul specified in
[OVERHAUL_SPEC.md](OVERHAUL_SPEC.md): what was built and fixed, how it was
verified, the numbers measured, and what is left.

All work is in local commits on `overhaul/production` (58 commits from
`712c441`); nothing has been pushed, tagged or released. The version is still
2.1.3.

## 1. What changed

| Phase | Outcome | Commit |
| ----- | ------- | ------ |
| 0 Discovery | Audit of the existing app: 47 defects and the spec gaps, recorded in [AUDIT.md](../AUDIT.md) | `63aa1cd` |
| 1 Foundations | Fresh-checkout setup scripts; strict typing (mypy strict, TS strict); ESLint, Prettier, Ruff and pre-commit hooks; e2e harness with a scripted model; CI workflows; typed configuration; secret redaction in every log; typed errors end to end; structured rotating logs and diagnostics export; versioned migrations with automatic backups | `7911758`…`54cae2e` |
| 2 Shared core | Provider interface v2 (content parts, reasoning control, typed errors); native Anthropic adapter; OpenAI-compatible profiles; per-model capabilities; one retry policy; partial answers kept on stop/failure; scoped tool runtime with allow/ask/deny; real token counting and visible compaction; per-call usage and cost ledger | `2338bc5`…`a9c5fb8` |
| 3 Shell | Mode switcher with per-mode state, settings that save as you go, command palette and shortcut reference, design tokens and shared primitives, UI defect sweep | `fa7926c` |
| 4 Chat | Branching conversations, attachments (image, PDF, text), KaTeX and sandboxed Mermaid, full-text search, pin/rename/undoable delete, projects, canvas, export and import | `3662fd5` |
| 5 Code | Real terminal (PTY), permission modes, per-hunk diff review, checkpoints with atomic rollback, automatic verification, git/glob/ripgrep tools, project instructions | `7b635f8` |
| 6 Code graph | Own tree-sitter index for eight languages with a file watcher (replaces the graphify CLI, ADR-029); WebGL map with semantic zoom, path, impact, cycles, insights, exports; `graph_query` agent tool | `f8bc8e3` |
| 7 Research | Orchestrated pipeline: clarify, editable plan, parallel read-only workers, reflection, evidence-only writing, per-claim verification (ADR-030); presets and budgets, steering, resume; Exa, Brave and key-free scholarly sources; DOCX export | `5eb2b52` |
| 8 Hardening | Performance and accessibility suites, security gates, packaging (ripgrep, self-check, opt-in updates, notices), documentation | `5a63f10` |
| 9 Verification | Rename to Flow with a new icon; fresh-clone install; full suites; live provider runs; packaging; fixes for what they found | `937d609`, `1674478`, `b9bfd9e` |
| Final review | A pass over the whole codebase against the spec and every task's acceptance criteria: fixes B-060 – B-065 and the tests the criteria asked for (section 2.7) | final commit |
| Code map and research | A full-window code map that shows what each link carries; a repository map for the coding agent; research source rules, the user's files and links as sources, report styles, follow-ups and citation exports; B-083 – B-090 fixed (section 2.9) | `6193e55`…`39fa9e8` |
| Local inference | Two providers (Ollama, OpenRouter) and Perplexica removed; the local model started, loaded once and kept until Flow closes, read ahead and on the integrated GPU; a model chip, a waiting row and a Think toggle; research on a small local model; chat and code-map polish; B-091 – B-101 fixed (section 2.10) | `4f3e119`…`7a2ee43` |

## 2. Verification

### 2.1 Fresh clone (9.1)

A clone into a path containing spaces, set up with `scripts/setup.ps1` alone (7 min), passed the
README's boot check. The first boot surfaced B-054, a spurious storage error on every launch (fixed).

### 2.2 Checks (9.2)

| Check | Result |
| ----- | ------ |
| Backend tests (`pytest -W error`) | 1363 passed, 4 skipped (host-dependent cases such as symlink creation, which this Windows account cannot do) |
| Frontend tests (vitest) | 69 files, 512 tests, all pass |
| Desktop helper tests (`node --test`) | 23 pass |
| Ruff, Ruff format, strict mypy (172 modules), ESLint, Prettier, `tsc` | clean |
| Secret scan | 624 files, clean |
| npm audit (frontend, desktop, e2e), pip-audit | no known vulnerabilities (2026-10-17) |
| Playwright e2e, browser and Electron | 40 passed (24.4 min, 2026-10-17). Covers accessibility, acceptance (including a denied tool, allow-for-session and settings that survive a reload), audit guards, the console walk, the screenshot matrix at four widths in two themes (failing on content past the window edge), performance, smoke, streaming, and the Electron shell (boot, onboard, chat, diagnostics, clean stop) |
| Development build (`npm --prefix e2e run test:dev`) | 17 passed (2.3 min): the console walk, smoke, streaming, audit repros and acceptance specs against a React development build, with zero console errors or warnings |
| Accessibility (axe, WCAG 2.2 A/AA, 32 screens × light/dark) | 0 serious or critical findings |

`console-clean.spec.ts` walks every main flow and fails on any console error, warning, page error or
failed request, in the production build and in a development build, where React reports what
production hides.

### 2.3 Audit items (9.3)

[AUDIT.md](../AUDIT.md) lists 82 defects (B-001–B-082) and the spec gaps:

- **Defects:** every one is fixed, except two:
  - B-029, the LICENSE, is the owner's decision.
  - B-059 is open (see 2.4).
- **Final review finds:** B-060 to B-065, all fixed (section 2.7).
- **Second review finds:** B-066 to B-082, all fixed (section 2.8).
- **Phase 9 finds:** the run found B-053 to B-059 and fixed all but B-059:
  - OpenRouter rejected models that take no `temperature`;
  - a spurious storage error on every launch;
  - the eval labelled every run "limited";
  - no settings picker below 820px;
  - research overran its time budget during a stalled call;
  - Ollama reserved the model's maximum context.
- **Spec gaps:** every gap is implemented, except:
  - the MCP client (deferred by ADR-005);
  - live OpenRouter recordings (no credit);
  - hosted CI runs (need a push).

### 2.4 Acceptance scenarios (9.4)

**Scripted model.** [e2e/specs/acceptance.spec.ts](../e2e/specs/acceptance.spec.ts) covers:

- branching (edit, regenerate, ‹ n/m ›);
- PDF and image attachments;
- search, export and re-import;
- navigation between modes;
- the code graph on a copy of `backend/app`: search, node details, path, impact, and the watcher
  picking up an edit.

**Live models.** The OpenRouter account has no credit, so paid models answer HTTP 402. The
strong-model run the spec asks for was therefore not possible, and spend was US$0.00. The live runs
used the local Ollama `qwen3.5:2b` on CPU through
[scripts/live-acceptance.py](../scripts/live-acceptance.py), with an isolated copy of the settings.
A 2B model shows that the flows work end to end, but it cannot show answer quality.

| Scenario | Result |
| -------- | ------ |
| Code: fix a bug and add tests in a scratch project | The turn completed without errors: 14 tool calls (`list_dir`, `read_file`, `edit_file`, `run_tests`). Both edits went through diff review with the original and proposed text. The denied `git` tool was never called. The model's own tests failed (it forgot an import). Rolling back the turn restored every project file exactly. |
| Research, no search profile | Completed. Labelled "Limited sources" in the run and the report, marked "Model knowledge — not verified", and ended with "Limitations and confidence". |
| Research, local SearXNG | Completed through route → plan → research → reflect → synthesize, using `web_search` and `fetch_page`. The model saved no evidence notes, so the report says so honestly instead of citing anything. |
| Research resume | Stopping mid-research offered a resume, and resuming continued the pending sub-questions. Twice the resumed turn froze the backend's event loop for 44 minutes, right after a worker read a 1.1 MB page (B-059, open). The same sequence ran cleanly offline through the real server, so a stall watchdog now records the cause on the next occurrence. The owner is re-testing local runs. |

The research eval (pipeline against the old single loop) needs a live model and has not been run. See
section 4.

### 2.5 Packaging

`npm run dist:win` (2026-10-17, after the last code change) built:

- the NSIS installer `Flow Setup 2.1.3.exe` (178.2 MB);
- the portable `Flow-2.1.3-portable.exe` (177.9 MB).

Checks on the build:

- All 7 Electron fuses verified, and both artifacts match `SHA256SUMS-win32.txt`.
- The frozen backend's `--self-check` passes all 6 checks: page extraction, page metadata, DOCX and
  PDF export, tokenizer, and code grammars (9 languages). Ripgrep 15.2.0 is bundled with its
  checksum verified.
- `smoke:packaged` and `smoke:portable` both pass: backend, authenticated transport and renderer
  are ready. The packaged smoke had failed on the previous build, because the startup check created
  a probe conversation that needed a configured model (fixed in `desktop/electron/main.cjs`).
- The bundle is within budget: entry 71.9 KiB; largest lazy chunk 622.6 KiB (budgets 500 / 700).

### 2.6 Review (9.5)

The owner asked for a single agent, so the review was done by the implementing agent rather than an
independent reviewer. It covered:

- the full diff, against the spec checklist;
- every audit row;
- the security gates;
- the live runs, which found B-053 to B-059.

An independent review is still worth doing before a release.

### 2.7 Final review (2026-10-13)

A second pass went over the whole codebase against the spec, the "done when" criteria of all 81 tasks in
[remaining_work.md](../remaining_work.md), and every AUDIT row still marked "verify in 9". It found:

- **Defects, all fixed** (AUDIT B-060 – B-065):
  - the Anthropic price table overstated Sonnet 5.5 cache reads twofold and had no Haiku 5.5;
  - refusals for a tool set to Deny blamed "the 'None' capability";
  - eight error handlers dropped the error without logging it;
  - tool cards showed the audit code instead of the decision;
  - with a side panel closed, the panel sizes did not add up to 100, and React warned on every load of a
    development build (found by the new development-build console pass);
  - rule violations outside the app code: `# type: ignore` in tests, debug logging in an e2e spec,
    static inline styles, and 36 dependencies with `^` ranges (now pinned to their locked versions).
- **Acceptance criteria implemented but never tested:**
  - Task 2.7: every allow / ask / deny decision path, plus e2e checks that a denied tool never runs
    and that "Allow for this session" stops the same question.
  - Task 2.8: both compaction paths and the stored summary.
  - Task 2.9: the cost ledger.
  - Task 3.2: a setting survives closing Settings at once and a reload.
  - Tasks 3.7 and 9.2:
    - zero console errors and warnings on the main flows, in production and development builds
      (`console-clean.spec.ts`, `npm --prefix e2e run test:dev`, now part of the CI gate);
    - content past the window edge fails the screenshot matrix.

  All now have tests, and B-017, B-027, B-040, B-041, B-043 and B-044 have regression tests.
- **Not changed, by decision:**
  - the checklist tool is advertised as `plan` (`todo` dispatches to it);
  - the e2e watcher ignores Chromium's "GPU stall due to ReadPixels" note, which the browser writes when
    the code map finds the node under the pointer.

### 2.8 Second review (2026-10-17)

A third pass read the code itself rather than the checklist: the socket and agent loop, the tool runtime
and coding tools, the jail, sandbox and checkpoints, research, storage, the provider adapters, the
workspace endpoints, the desktop shell and the frontend store. Each runtime defect was reproduced in a
throwaway folder before it was fixed, and the provider defects were checked against Anthropic's live
documentation the same day. It found 17 defects (AUDIT B-066 – B-082), all fixed, each with a regression
test written to fail first:

- **Windows links (P1, data loss).** Python does not count a junction as a symlink, and `os.walk` walks into
  one regardless. Rolling back a turn that made a junction deleted the files behind it; deleting a junction
  in the explorer deleted the real folder; glob, the grep fallback and the code graph reached outside the
  workspace through one.
- **Files (P1).** Every write turned a CRLF file into an LF one (the agent's edits, your own saves, reverts),
  and `read_file`'s hash was refused by `edit_file` on such files. Through ripgrep, `grep` returned
  absolute paths (your profile path went to the model, and `read_file` refused them) and skipped
  `.gitignore` outside git.
- **Providers (P1).** The native Anthropic adapter failed every request on current Claude models: it sent a
  temperature they reject. It also hid thinking, read a safety refusal as an empty answer, and asked for
  titles in 24 tokens. Direct OpenAI had the same temperature problem.
- **Runtime (P2).** A malformed frame or a storage error closed the socket unexplained; a failed usage write
  failed the turn; the model was told to retry tools the user had refused; capability denials said
  "read-only mode"; repeated failures lost their error card.
- **Smaller:** the usage ledger's call purposes, a swallowed socket-handler error, dead code, a duplicated
  desktop comment.

Re-checked and unchanged: the price table (Sonnet 5.5 cache reads are $0.10, 0.05× input, on the live
pricing page), the SSRF guard, authentication, migration backups, import validation, attachments and the
desktop IPC guards. B-059 stays open: the page from the frozen run extracts in 3.9 s on its own, which
rules out the extractor and the other candidates; the watchdog's stack dump will name the cause.

`scripts/verify.py --browser` now also runs the development-build acceptance specs in CI, on Windows and
Linux. The Windows runs pass here; Linux has not been run.

### 2.9 Code map, coding extras and research features (2026-10-17 – 18)

The owner asked for a code map that makes a codebase understandable, for anything else that helps coding,
and for research features chosen from a survey of current tools (ChatGPT and Gemini deep research,
Perplexity, NotebookLM, STORM, GPT Researcher). The owner picked source controls, files as sources, and
report styles with follow-ups. Built in six commits (ADR-032 – ADR-034):

- **Code map.** Every import records what it brings in and every reference the lines that use it, so a
  link between two files can be opened to show the names, the calls and the code lines behind it. Calls
  resolve through each file's own imports. The map opens over the whole window with a folders level, a
  code preview, a call hierarchy, file outlines, churn and change colouring, and "Ask in chat".
- **Coding.** A repository map in the agent's instructions (about 1,500 tokens, switchable),
  `graph_query` imports/importers/hotspots, `/fix` `/review` `/explain` `/tour`, and desktop
  notifications for long runs.
- **Research.** Site and date rules applied by every engine and enforced on every result, page and paper;
  attached files and pasted links read first and cited as the user's own; `read_source` for long
  documents; five report styles; follow-up suggestions; BibTeX and RIS.

Eight defects were found on the way (AUDIT B-083 – B-090), each reproduced first:

- **Lost input (P1):** in every mode, Enter pressed while a file was uploading to a new conversation was
  ignored, and the typed question was then erased (B-089).
- **Research (P2):** a clarifying answer that began "No preference -- …" counted as "skip" (B-083); a
  follow-up that earlier evidence could not answer was answered from model knowledge (B-084).
- **Code graph (P2):** calls through a module linked to same-named functions anywhere, tests and other
  languages included (B-088); every map request copied the graph and recomputed its analyses (B-087).
- **Smaller:** attachment references in the research question's text (B-085), `lstrip("./")` (B-086),
  and three layout faults (B-090).

Verified on 2026-10-18, Windows 11 x64:

- **Suites:** backend 1483 passed, 4 skipped (the same four as before); frontend 71 files, 561 tests;
  desktop helpers 23/23.
- **Static checks:** Ruff, format, strict mypy, ESLint, Prettier, `tsc` and the secret scan are clean,
  and the API contracts regenerate unchanged.
- **Browser:** e2e 45 passed in 23.7 min, with the axe scan of the code map and the source rules; the
  development build passed 22 specs with no console errors or warnings.
- **Bundle:** entry 72.0 KiB; the code map is still in its lazy chunk.
- **Dependencies:** npm audit (3 packages) and pip-audit find no known vulnerabilities.
- **Packaging:** `dist:win` built the installer and the portable app with 7 fuses and checksums
  verified. Both pass their smoke tests, and the frozen backend's `--self-check` passes 6/6.

### 2.10 Local inference, two providers, chat and code-map polish (2026-10-19 – 20)

The owner asked for local answers as fast as Ollama allows: Ollama started when it is not running, the
model loaded first with a simple loading animation and kept in memory until Flow closes, a way to unload
it, and no more stall after sending. Also: no token-usage lines or top-bar meter, scrolling up while an
answer streams, a close button on the sidebar, accent swatches in their own colours, a clearer code map,
two providers only (Ollama and OpenRouter) with vLLM and Perplexica removed, and research that works.
Built in eight commits (ADR-035 – ADR-038):

- **Two providers (ADR-035).** Settings migration v12 archives profiles of any other kind, so their
  conversations still open and ask to be rebound, and deletes their stored keys.
- **Perplexica removed (ADR-037).** Migration v13 removes its profiles and columns; research searches
  with Tavily, Exa, Brave, SearXNG or the built-in DuckDuckGo.
- **Local inference (ADR-036).**
  - Flow starts `ollama serve` when nothing answers, with the integrated GPU.
  - It loads the selected model at startup and before a turn, keeps it loaded until Flow closes, then
    unloads it.
  - Every caller asks for the same context, so nothing reloads the model.
  - Prompts keep the model's cache: recollections and the plan travel with the newest message, and an
    opened conversation is read into the cache before you send.
  - Thinking is off by default, with a Think toggle.
- **Chat.**
  - A model chip in the top bar shows the model's state (loading, in memory, not loaded or offline), its
    memory, CPU or GPU and context, with Load and Unload.
  - A waiting row says what a reply is waiting for.
  - The composer's token lines and the top-bar meter are gone.
  - Scrolling up while an answer streams stays put.
  - The sidebar has its own close button, and the accent swatches show their own colours.
- **Code map.**
  - It fills its panel, and below 720 px its list and details fold into a sheet.
  - The display options sit in a popover.
  - A selected node's links are coloured by direction, with a key, and a card describes the node under the
    pointer.
- **Research on a small local model (ADR-038).** Run live on `qwen3.5:2b` with the built-in DuckDuckGo
  search and fixed until a run delivered a sourced report.

Eleven defects were found on the way (AUDIT B-091 – B-101), each with a test that failed first:

- **The stall (P1, B-091):** for up to a minute after sending, nothing showed while the model loaded and
  read the prompt.
- **The model's place in memory (P2):**
  - The connection test loaded the model at its 262k maximum context, and chat then reloaded it at 32k
    (B-092).
  - The model unloaded five minutes after each use (B-093).
  - A turn whose prompt took over 90 s to read was failed and retried (B-094).
- **Research (P1, P2):**
  - Workers read the right pages but saved no evidence, so the report fell back to model knowledge with
    wrong facts (B-098).
  - Workers on a local model ran three at once (B-097).
  - One page refused by its robots.txt announced that web verification was unavailable (B-099).
  - DuckDuckGo blocked the burst of queries, and every later search failed (B-100).
  - A worker ran one search five times without reading a result (B-101).
- **Smaller:** every accent swatch showed the active colour (B-095), and an Ollama 500 was given the broad
  error code (B-096).

Measured live on the owner's machine (Core Ultra 7 155H, Intel Arc iGPU, 15.5 GB RAM, Ollama 0.34.4),
with `qwen3.5:2b` and a temporary data dir:

| Measure | Before | After |
| ------- | ------ | ----- |
| First answer in a coding conversation | 49.5 s | 7.7 s: Flow's Ollama on the Arc, with the conversation read ahead |
| Follow-up | 30.5 s | 1.8 s, with 3,171 of 3,234 prompt tokens from the cache |
| Through the separately run Ollama app (CPU) | — | first answer 48.5 s (nothing yet to cache), follow-up 1.4 s |
| Prompt reading, writing | CPU: 80 and 21 tokens/s | Arc: 300 and 19 tokens/s |
| Start and quit | — | Model loaded 15.8 s after start. Quit in 1.7 s, with the model unloaded and no Ollama process left. A relaunch showed offline → starting → loading → ready |
| Research, Quick: "When did Canberra become the capital of Australia, and why was it chosen?" | A report from model knowledge (26 January 1927) | 7 of 7 cited claims supported, from the National Museum of Australia and Wikipedia (named 12 March 1913; Parliament from 9 May 1927) |

Verified on 2026-10-20, Windows 11 x64:

- **Suites:**
  - Backend: 1403 passed, 4 skipped (the same four). That is fewer than on 2026-10-18, because the suites
    of the removed adapters went with them: 103 test functions were removed and 65 added.
  - Frontend: 75 files, 589 tests. Desktop helpers: 23/23.
- **Static checks:** Ruff, format, strict mypy (173 modules), ESLint, Prettier, `tsc`, the secret scan
  (648 files) and the LF check are clean, and the API contracts regenerate unchanged.
- **Browser:**
  - e2e: 50 passed in 23.0 min, with no retries. That includes `local-model.spec.ts`:
    - a model out of memory loads with a visible step, then answers;
    - Unload and Load from the model chip;
    - scrolling up while an answer streams stays where the reader put it;
    - the sidebar's own close button;
    - every accent swatch in its own colour.
  - The axe scan found no serious or critical issue.
  - The development build passed 22 tests with no console errors or warnings.
- **Bundle:** entry 72.0 KiB, largest lazy chunk 622.6 KiB; the code map is still in its lazy chunk.
- **Dependencies:** npm audit (3 packages) and pip-audit find no known vulnerabilities.
- **Packaging:** `dist:win` built the installer `Flow Setup 2.1.3.exe` (178.2 MB) and the portable
  `Flow-2.1.3-portable.exe` (178.0 MB).
  - Its last step, packaging the Electron app, failed once on a passing Windows file lock (EPERM renaming
    the freshly unpacked folder, with no Flow process running). Run again on the same build, it passed.
  - All 7 fuses are verified, and both artifacts match `SHA256SUMS-win32.txt`. Ripgrep 15.2.0 is bundled,
    checked against its pinned SHA-256.
  - `smoke:packaged` and `smoke:portable` pass, and the packaged backend's `--self-check` passes 6/6.

## 3. Measured performance

| Measure | Result | How |
| ------- | ------ | --- |
| Startup (navigation → interactive) | 375 ms | `e2e/specs/performance.spec.ts`, production build, 2026-10-11 |
| Time to first token | 1.2 s | same, scripted model (network-free) |
| Open a 200-message conversation | 0.99 s; 11 rows mounted (virtualized) | same |
| Scroll it end to end | p50 16.7 ms, p95 33.4 ms per frame | same |
| JS heap after scrolling | 23.4 MB used | same |
| Code graph, this repository (434 files, 131k LOC) | cold build 13.9 s, warm 0.57 s, one changed file 90 ms; search 9 ms, impact 17 ms | Phase 6 measurement |
| Code map at its node cap (3,030 generated files, 6,001 symbols, 15,060 edges) | cold index 38.7 s; 1,500 nodes drawn; pan and zoom at a median 30 fps (frame p50 33.3 ms, p95 33.4 ms) | same suite, headless Chromium with software WebGL; a GPU-backed window should do at least as well |
| Code map view, this repository | first view 0.44 s, then 0.013 s (one frozen snapshot per graph version) | 2026-10-17, backend timing |
| Local model, first answer in a coding conversation | 7.7 s (49.5 s before) | live, `qwen3.5:2b` on Flow's Ollama with the Arc iGPU, the conversation read ahead, 2026-10-20 |
| Local model, follow-up | 1.8 s (30.5 s before); 3,171 of 3,234 prompt tokens from the cache | same |
| Local model, prompt reading and writing | Arc 300 and 19 tokens/s; CPU 80 and 21 | Ollama 0.34.4 at 32k context, 2026-10-19 |
| Bundle | entry 72.0 KiB; largest lazy chunk 622.6 KiB (budgets 500 / 700) | `check-bundle-size.mjs`, 2026-10-20 |

## 4. Known limitations and what is left

**Needs the owner**

- **License:** choose one (B-029). `THIRD_PARTY_NOTICES.txt` already covers bundled code.
- **Version:** still 2.1.3. 3.0.0 is proposed, because of the rename, schema migrations and
  protocol v2.
- **Code signing:** builds are unsigned until a certificate is provided (`CSC_LINK`,
  `CSC_KEY_PASSWORD`), so Windows SmartScreen will warn.
- **Hosted CI:** nothing has been pushed, so the GitHub Actions workflows (Windows and Ubuntu) have only
  been validated locally.
- **Updates:** off until a feed is configured (`FLOW_UPDATE_URL` or `app-update.yml`).

**Not run live**

- **Strong-model acceptance through OpenRouter.** The account has no credit. Once credit is added,
  run `python scripts/live-acceptance.py`, which keeps its own spend cap.
- **The research eval.** Run
  `python -m evals.research.score --profile <id> [--search-profile <id>] --preset quick` (add
  `--legacy` for the old loop), from `backend/`.
- **Live OpenRouter fixtures** (task 1.4). The native Anthropic and OpenAI-compatible adapters these
  checks covered were removed (ADR-035).
- **Recorded fixtures only, never live:** the Tavily, Exa and Brave search adapters, including the site
  and date filters research now sends them (checked against mocked transports and each API's
  documentation).
- **The Ubuntu build:** defined in CI, never built here.

**Known limitations**

- **B-059:** in two live Ollama runs, a resumed research turn froze the backend's event loop for 44
  minutes. It is open:
  - The same page and the same stop-and-resume sequence run cleanly offline through the real server.
  - Since this fix, any freeze of 30 s or more writes every thread's stack to `logs/stall-*.log`, so
    the next occurrence will name its cause.
- **Research time budget:**
  - It interrupts workers, including a model call in flight.
  - Orchestrator calls (route, plan, reflect, write) are bounded only by their token caps and the
    provider's timeouts.
- **Small local models:**
  - They run every flow. They rarely save evidence themselves; since ADR-038 the passages of the pages
    they read are kept for them, so a report rests on fetched text, but it reads more like quotations.
  - The built-in DuckDuckGo search blocks bursts of automated queries; a configured Tavily, Exa, Brave
    or SearXNG profile is more reliable.
  - Research quality still needs a stronger model.
- **Code map frame rates** were measured with software WebGL in headless Chromium.
- **Code map links** are resolved by name and import, not by type: a dynamic call or a re-assigned name
  can link to the wrong target or to none (ADR-032).
- **Research date rules** hold only for pages that state their date; undated pages are still read.
- **Checkpoints** skip ignored files and cache folders (`.pytest_cache` and the like) by design, so
  rollback leaves them in place.
- **MCP client:** deferred (ADR-005).
- **Local models stay in memory while Flow runs** by default (2.7 GB for `qwen3.5:2b`); Settings ›
  Local model can keep them for 30 or 5 minutes instead, and the model chip unloads one at once.
- **The integrated GPU** applies only to an Ollama that Flow starts; an Ollama started separately, such
  as the Ollama app, keeps its own settings.
