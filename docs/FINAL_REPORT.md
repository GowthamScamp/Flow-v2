# Flow — production overhaul: final report

Flow (formerly "open Friday", renamed in this overhaul — ADR-031) is a
local-first desktop workspace for chat, coding and research with your own
model providers. This report closes the overhaul specified in
[OVERHAUL_SPEC.md](OVERHAUL_SPEC.md): what was built and fixed, how it was
verified, the numbers measured, and what is left.

All work is in local commits on `overhaul/production` (92 commits from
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
| Final review | A pass over the whole codebase against the spec and every task's acceptance criteria: fixes B-060 – B-065 and the tests the criteria asked for (section 2.7) | `6169b9a` |
| Second review | A read of the code itself: Windows links, line endings, grep paths, provider requests, socket and ledger faults; B-066 – B-082 fixed (section 2.8) | `650d8c4`…`0dcf2eb` |
| Code map and research | A full-window code map that shows what each link carries; a repository map for the coding agent; research source rules, the user's files and links as sources, report styles, follow-ups and citation exports; B-083 – B-090 fixed (section 2.9) | `6193e55`…`39fa9e8` |
| Local inference | Two providers (Ollama, OpenRouter) and Perplexica removed; the local model started, loaded once and kept until Flow closes, read ahead and on the integrated GPU; a model chip, a waiting row and a Think toggle; research on a small local model; chat and code-map polish; B-091 – B-101 fixed (section 2.10) | `4f3e119`…`7a2ee43` |
| Final production review | The last round's code and every document read against the code; the local model's speed measured; the message box aligned; B-102 – B-111 fixed and everything re-verified and re-packaged (section 2.11) | `05a591d`…`66a92c6` |
| Last verification | The local model on computers with a discrete GPU; dependency advisories; the coding top bar in a small window; the run log; a question sent with a first file; B-112 – B-118 fixed, then every gate and the packages again (section 2.11) | `851bf6f`…`7a6dd41` |
| Owner's review | One Claude-style composer in every mode; Think without reconnecting; Settings → Usage by mode, Ollama and API apart, with usage and cost gone from the conversation; a code map cut to what explains code; read-before-write and five more harness guards; a faster first local reply; B-119 – B-130 fixed (section 2.12) | `607b2e6`…`766dd48` |
| Owner's review "Changes in the flow application" | One activity block per reply and a 45-second chat web budget; a structured composer; projects in every mode's sidebar; research as a staged engine with two timed modes, Standard ≤ 60 s and Deep ≤ 180 s, and Claude-style menus; live runs with the owner's Tavily key; a sooner first token; B-131 – B-145 fixed (section 2.13) | `ab09452`…`5e0b589` |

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
  - Backend: 1403 passed, 4 skipped (the same four). That is fewer than the 1483 of 2026-10-18, because
    the suites of the removed adapters went with them: 103 test functions were removed and 65 added, and
    with their parametrized cases that is 80 fewer tests.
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

### 2.11 Final production review (2026-10-21 – 22)

The owner asked for one last verification for production, with any mistake fixed, and added two requests:
local inference as fast as possible, and the message box properly aligned in chat, research and coding.
The code of the 2026-10-19 – 20 round (about 5,000 lines) and every current document were read against the
code. Ten defects were found (AUDIT B-102 – B-111), each code defect reproduced first by a failing test:

- **Security (P2, B-102):** an Ollama that Flow starts was given the backend's whole environment, the launch
  token and any provider key included. It now gets the credential-scrubbed environment every other
  subprocess gets.
- **Robustness (P2, B-106):** since the read-ahead shares the first turn's setup, a repository map that
  failed to build failed every later turn of the conversation. The map is optional again.
- **Smaller (P3):**
  - a slow-starting Ollama was started twice and the first outlived Flow (B-103);
  - an IPv6 loopback address could not start Ollama (B-104);
  - stopping Flow's Ollama could outlast the desktop's wait on Linux and macOS (B-105);
  - the repeat-search guard outlived its turn in conversations (B-107);
  - a worker could keep five quotes against the documented four (B-108);
  - Settings and the "no graph" chip still told users about graphify, and the Linux package named vLLM (B-109);
  - the research options under the message box wrapped apart at every width, and the attach icon sat off
    the text's edge (B-111).
- **Documents (B-110):** ARCHITECTURE.md, workflow.md, UBUNTU.md and README's run status still described
  vLLM, Perplexica, graphify, three providers, the old research loop and the 2026-09-26 run, and this report
  had a placeholder commit and a missing row. All were corrected against the code.

**Inference speed.** Measured on the Arc (a temporary Ollama on port 11435, `qwen3.5:2b`, 32k context,
~3,000-token uncached prompts): flash attention is already on (Ollama 0.40.6 enables it itself on this GPU),
a q8_0 KV cache saved 0.2 GB and nothing else, and a bigger prompt batch was slower (414 tokens/s at the
default 512, 390 at 1024, 375 at 2048). Flow's settings are already the fastest of these here and were left
as they are: the integrated GPU on, the model kept loaded with one context, the prompt cache kept, the
conversation read ahead, and thinking off by default.

**Last verification (2026-10-24).** Re-auditing before the final packaging, checking that local
inference is fast on other computers than this one, and reading the logs of every suite found seven more:

- **Other computers (B-112):** the integrated-GPU flag measured here was never tried beside a discrete
  GPU. Ollama gives a model to the GPU reporting the most free memory, and an integrated GPU reports the
  RAM it shares, so on a laptop with an NVIDIA or AMD card the model could land on the slower device
  (Ollama issue #16667: about 9× slower than CUDA). Flow now reads Ollama's own device list and, when it
  holds a discrete GPU as well, starts Ollama again as it runs by default. A turn sent during that start
  waits for it. Checked with stand-in servers and live: the real `ollama serve` was stopped and started
  again on the same port, and nothing was left running.
- **Dependencies (B-113, B-114):** advisories published since the review, among them DOMPurify (critical,
  in the renderer), Zod and Electron (high), and pypdf, which parses PDFs from the web. All are updated
  except Pillow, whose only fix (13.0) fastembed does not yet allow; no user's image reaches Pillow, and
  the audit lists each of its advisories as a reviewed exception. The WebSocket decoder moved to Zod 4's
  API.
- **Notices (B-115):** pywinpty, shipped in the Windows backend, was missing from
  `THIRD_PARTY_NOTICES.txt`.
- **A small window (B-116):** from 900 to 1100 px, the desktop window's smallest sizes, the coding top
  bar cut the workspace name to a letter and wrapped "no git" and the search key onto two lines.
  Measured in the e2e harness at 900 – 1180 px: nothing wraps now, and every control stays in the bar.
- **The run log (B-117):** the e2e logs held one `FOREIGN KEY constraint failed` per run. A code-graph
  update sent between a turn reserving its run ID and writing its row could not be stored, and
  code-graph events, which describe the workspace, were stored with runs at all. They are connection
  events now, and a run's events are stored only once its row exists.
- **A question sent with a first file (B-118):** the development-build e2e run failed once, on a cold
  start. Attaching a file to a new chat creates the conversation, and the message box moved to it
  empty, getting the typed question back a frame later; an Enter in between sent nothing and said
  nothing. The draft now moves in the same render. The test then passed 15 of 15 from a cold start.

**Verified on the final code (`7a6dd41`), 2026-10-24:**

- **CI gate.** `scripts/verify.py` passed:
  - Ruff and format (309 files) and strict mypy (173 files);
  - the secret scan (648 files) and the desktop suite (23);
  - Vitest (595), the production build and bundle sizes (entry 72.0 KiB);
  - API freshness and backend pytest: 1416 passed, 4 skipped, warnings as errors.
- **Shipped dependency set.** The same backend suite on `.release-venv`: 1416 passed, 4 skipped;
  `pip check` clean.
- **Browser.** The full e2e suite 50/50 (axe clean, no console problems, and no error, foreign-key
  failure or best-effort failure in the backend's log); the development build 22/22.
- **Audits.** `npm audit` 0 in frontend, desktop and e2e. pip-audit clean apart from Pillow's 37
  reviewed advisories.
- **Packages.**
  - `dist:win` built the installer and the portable on Electron 43.8.3, with 7 fuses and both
    checksums verified.
  - `smoke:packaged` and `smoke:portable` PASS; `flow-server.exe --self-check` 6/6;
    `verify:release-version` agrees.
  - Every executable reports `NotSigned`, as expected without a certificate.
  - SHA-256: installer `6e4ad794…f1f9bec`, portable `b817d6ca…f7ca4c3` (full values in
    `desktop/release/SHA256SUMS-win32.txt` and README).
- **Live.**
  - The FastEmbed gate passed both directly and through the frozen backend, from an empty cache.
  - Flow started Ollama 0.40.6 on port 11436 with a temporary data folder. It loaded `qwen3.5:2b`
    entirely on the Arc (2.75 GB, 32k context) and answered, and the repository's live Ollama gate
    passed against it.
  - That machine has only an integrated GPU, so the server started once, as B-112 intends. It
    stopped in under a second, and nothing was left running.
- **A quirk found on the way.** On Windows, `ollama list` with no server running starts the Ollama
  app, which then serves port 11434. A command run during this check did that; the app was left
  running, since Flow never stops the owner's Ollama.
- **Known log noise.** At exit, stopping a server that holds a loaded model logs "taskkill exited
  with code 255; used direct kill fallback". The model's runner exits after the unload while
  taskkill walks the tree. It was seen in the 2026-10-20 runs as well, and nothing is ever left
  running.

### 2.12 Owner's review (2026-10-25)

The owner reviewed the app with screenshots and asked for:

- the chat home's layout fixed;
- one composer like Claude's in chat, coding and research;
- no screen shift when Think is toggled;
- usage and cost moved out of the conversation into Settings → Usage, split by mode, with Ollama and
  API kept apart;
- a code map with only the features that help a developer read code;
- a coding and research harness as robust as Claude Code's;
- inference as fast as possible with and without a GPU.

The plan was approved first, and each code defect was reproduced by a failing test:

- **Layout (B-119, B-120):**
  - The home's Projects section had no width, so it spanned the window. It is now a card on the
    home's own column.
  - `.secondary-action` was used by eight buttons and defined nowhere, so each rendered as a bare
    browser button.
  - A new test fails when a static class name in a component has no CSS rule. It found five more:
    - two now have rules;
    - one was dead and was removed;
    - two are state hooks for tests.
- **Composer:**
  - One rounded box holds the editing banner, chips, attachments, the text and a toolbar.
  - The toolbar has Attach and Think on the left. On the right, a round Send becomes Stop or Steer.
  - Research's options are compact pills in the same toolbar, and Sources and Limits open as popovers.
  - The keyboard hint is the text field's accessible description instead of a visible line.
- **Think (B-121):**
  - The toggle used to save and then reconnect, so the transcript replayed on every click.
  - The choice now rides on each prompt and applies to that turn.
  - A toggle in the middle of a conversation moves nothing and keeps the same socket.
- **Usage:**
  - Usage and cost readouts are gone from the conversation, the Plan tab and research.
  - Research keeps its Max cost cap, hidden for a local model.
  - Settings → Usage shows Ollama and API separately, for 7 days, 30 days or all time. Each shows:
    - the share of tokens used by chat, coding and research;
    - tokens and requests;
    - US$ for the API.
  - Each model call now records its provider. Older calls are attributed through the provider
    profiles.
- **Code map:**
  - Removed:
    - export;
    - the Display popover (layout and colour now follow the level);
    - the minimap and the edge toggles;
    - "Path from here" and its endpoint;
    - churn colouring.
  - The filters are two toggles: Tests and External packages.
  - The tabs are Map and Overview. Overview covers:
    - where to start reading;
    - the main areas and most-used files;
    - dependencies and import cycles;
    - the languages.
  - A live run on this repository found that a jump to a search result left the map blank: Sigma's
    zero-length camera animation produced a NaN state. It is fixed, and the e2e suite checks it.
- **Harness (B-122 – B-127):**
  - Overwriting or editing a file needs a current read of it, so the user's edits are not lost.
  - A third identical tool call with nothing changed in between is not run.
  - An answer cut off at the output limit is continued, up to twice, in the same message.
  - An empty reply is asked for once more, then the turn ends with a stated reason.
  - Tool arguments in a code fence, with a trailing comma or double-encoded are accepted.
  - A misspelled tool name gets the closest valid name suggested.
  - A crash in one research worker fails only that worker, not the run.
- **Found by re-reading this round's code before release (B-128 – B-130),** each with a failing test
  first:
  - With Think on, a continued answer showed the second request's thinking between its two halves,
    though it is saved as one message. A continuation no longer forwards thinking.
  - Two quick Think clicks sent both saves at once, so the server could keep the first. Saves now go
    in click order, and a failed earlier save no longer undoes a later choice.
  - Custom pricing, now under Usage, offered Ollama models, which cost nothing, and its "Use catalog
    prices" button had no style. It now offers only API models.
- **Speed:** measured with the new `scripts/bench-local-inference.py` (ADR-036 amendment):
  - The model load now also runs one token, so the GPU's one-time setup no longer lands on the first
    message. The first chat reply went from 10.0 s to 3.1 s on the Arc.
  - A conversation created a moment ago skips one request before its socket opens.
  - On a CPU-only computer, a 16k context was no faster than 32k, so the default is unchanged.
- **The first full e2e run** failed two tests, both in the tests:
  - the code-graph acceptance test still asked for the removed path endpoint;
  - the screen audit measured the settings drawer on the first frame of its slide-in, 18 px past the
    edge, while the page was busy. It now measures after animations finish, and it covers the Chat
    and Usage settings, which it had missed.

**Verified on the final code (`766dd48`), 2026-10-25 – 26:**

- **CI gate.** `scripts/verify.py` passed:
  - Ruff and format (313 files) and strict mypy (173 files);
  - the secret scan (656 files) and the desktop suite (23);
  - Vitest (611), the production build and bundle sizes (entry 69.9 KiB);
  - API freshness and backend pytest: 1437 passed, 4 skipped, warnings as errors.
- **Shipped dependency set.** The same backend suite on `.release-venv`: 1437 passed, 4 skipped;
  `pip check` clean.
- **Browser.**
  - The full e2e suite passed 51/51: axe clean, no console problems, and no errors in the backend's
    log.
  - The screen audit's 35 screens were clean at 360, 768, 1280 and 1920 px in both themes.
  - The development build passed 22/22.
- **Audits.** `npm audit` 0 in frontend, desktop and e2e. pip-audit clean apart from Pillow's 37
  reviewed advisories.
- **Packages.**
  - `dist:win` built the installer and the portable on Electron 43.8.3, with 7 fuses and both
    checksums verified.
  - `smoke:packaged`, `smoke:portable` and the packaged local-RAG smoke PASS;
    `flow-server.exe --self-check` 6/6; `verify:release-version` agrees.
  - Both executables report `NotSigned`, as expected without a certificate.
  - SHA-256: installer `27f2b48c…f80c04e`, portable `eb340b98…fcb7e24` (full values in
    `desktop/release/SHA256SUMS-win32.txt` and README).
- **Live.**
  - Through Flow's own runtime on port 11436 with a temporary data folder, `qwen3.5:2b` loaded
    entirely on the Arc (2.75 GB). The first chat reply took 3.1 s, and a new coding conversation's
    3,061-token prefix took 8.8 s cold and 1.9 s cached.
  - The repository's live Ollama and FastEmbed gates passed against a separate `ollama serve` on
    11436.
  - Port 11434 was never touched, and nothing was left running on either port.

### 2.13 Owner's review "Changes in the flow application" (2026-10-30 – 31)

The owner's document asked for:

- **Chat:**
  - one collapsible activity block per reply, with a shortcut;
  - web search finished within about 45 s;
  - no "Earlier messages summarized" panel;
  - a properly structured composer;
  - projects in the sidebar of Chat, Research and Code, each row ending with the mode it was made
    in, with search.
- **Research:**
  - Claude-style menus;
  - no Sources or Budgets sections;
  - exactly two modes on the owner's stage plan: Standard (S0–S6) within 60 s and Deep (D0–D10)
    within 180 s;
  - no arXiv key;
  - the answer in the chat or as a detailed report, by the chosen format;
  - the best local research harness.
- **Production level,** with Tavily and OpenRouter keys.

What was built, from the approved plan:

- **Chat (ADR-042):**
  - Thinking, searches and pages read form one block per reply. It is open while the reply runs and
    collapses when the answer starts. `Mod+Shift+E` opens or closes every block.
  - Web search stops at 45 s and four pages, and the model then answers with what it found. Searches
    return passages, pages time out at 8 s, video and social sites are skipped, and read-only calls
    run side by side.
  - The summary panel is gone. The composer holds the model picker beside Send, and "Jump to latest"
    is centred over the conversation.
- **Projects (ADR-041):**
  - A Projects section in every mode's sidebar, with search over projects and conversations.
  - Each project row ends with a Chat, Research or Code badge.
  - Each conversation can be moved to a project or removed from one.
- **Research (ADR-040):** a staged engine in which every stage has its own deadline and a result
  made by code, so a slow model gives a thinner answer, never a late one.
  - **Search:** Tavily search and extract within per-run credit caps (Standard 4, Deep 25).
  - **Ranking:** a gate (tiers, freshness, two pages per site) and the FastEmbed cross-encoder.
  - **Evidence:** numbered sentences, so every quote is the source's own words.
  - **Checks:** of each citation, number and date.
  - **Deep:** reading lanes, a BM25 index, a reflection step and a second search wave.
  - **Interface:** the Mode and Format menus are Claude-style. Progress shows in the run's block
    under the question. The Sources and Budgets sections are gone.
  - **Paper search:** OpenAlex and arXiv, with no key.

**Live runs with the owner's keys (2026-10-31):**

- **Keys:** the live harness (`backend/live_tests/research_timeline.py`) read them from the owner's
  `credits.env`.
  - They were never printed, logged or written. `credits.env` is in `.gitignore`, and the secret scan
    passed on every commit.
  - The keys were used for these tests only.
- **The owner's testing limits:** 750 Tavily credits and 750 OpenRouter requests in all, and US$2. The
  harness kept a ledger across runs and started a question only if its worst case still fit. Used: 221
  credits (one of them the live Tavily gate's), about 100 requests, US$0.
- **Local `qwen3.5:2b`**, on a CPU-only `ollama serve` on port 11436 with a temporary data folder:

  | Mode | Questions | First token | Total | Limit | Sources | Credits |
  | ---- | --------- | ----------- | ----- | ----- | ------- | ------- |
  | Standard | 10 (factual, news, scholarly, comparison, how-to) | 11.5–20.7 s, median 15.4 s | 26.4–44.0 s, median 38.0 s | 60 s | 7–8 each | 3 each |
  | Deep | 4 (energy storage, microplastics, RAG, carbon capture) | 6.0–25.8 s | 129.6–150.0 s | 180 s | 6–16 each | 6–11 each |

  Every citation resolved to a listed source, and no `[E#]` tag reached an answer. Standard was
  measured on `15b3f78` and Deep on `58f8cce`. After `320f433`, two Deep questions gave their first
  token at 9.9 and 13.2 s and finished at 150.0 and 129.6 s.
- **OpenRouter's free `nvidia/nemotron-3.5-super-vl:free`:** Standard took 3.4–34.7 s and Deep
  15.7–21.3 s, all within their limits. The free model answered HTTP 429 to most calls, so most
  Standard answers had no written text and, before B-137, no source either. The owner is testing
  OpenRouter themselves.
- **Found by these runs, or while reading the code for them, and fixed with tests (B-137 – B-144):**
  - **A false "No source could be read".** When the writer returned nothing but evidence was in, the
    answer said this. It is now the sources' own sentences, cited.
  - **A doubled Summary heading** in a Deep report that had no written section.
  - **Page Markdown, menus and titles in quotes.**
  - **"Latest" read as "this week" on a local model.** The gate then dropped every result, and the
    answer had no source.
  - **A late first token for local Deep, at 130–140 s.** The plan, triage and evidence calls ran to
    their deadlines, and the summary came last. Those steps now come from code on a local model, and
    the summary streams first.
  - **An untagged local report labelled model knowledge.** It is now counted as "mixed", with the
    sources' own words after it.
  - **"[4][4]"** across streamed chunks.
  - **A pasted link read for a fixed 12 s,** past Standard's search deadline.
- **Speed work:** time to first token, as the owner asked, not only the whole answer.
  - On a local model, Standard asks the model only to write. The route is the heuristic one and the
    evidence is the deterministic floor, because on a CPU both model calls ran out their windows
    anyway.
  - The writer's instructions are read into Ollama's prompt cache while the web is searched. Prompt
    reading on this CPU was measured at about 79 tokens a second, so the local ledger keeps one
    sentence a source.
  - On an API model, the question is searched while the route is decided.
- **Found while preparing the gates:**
  - `evals/research/score.py` still passed the removed plan-review and clarify options, so every
    eval question failed.
  - `scripts/live-acceptance.py` waited for a plan to confirm, and stopped on an update the engine no
    longer sends.
  - Both now run the two timed modes, and a test builds the eval's run.
- **Dependency advisories published since 2026-10-25 (B-145)**, found by the audits:
  - `pypdf` 6.21.2 had seven crafted-PDF hangs and memory blow-ups. Flow parses PDFs from the web
    and from the user, though in a bounded, killable subprocess. It is now 6.21.4, in the lock and as
    the security floor, and the 22 PDF tests pass on it.
  - Two Pillow decoder advisories are fixed only in Pillow 13. They join B-114's reviewed list, since
    no Flow module decodes an image.
  - `minimatch` below 11.0.1 is in the lint, API-type and desktop build tooling only, and has no
    fixed release on the lines those tools use. No tool raises the `optimizationLevel` the advisory
    needs. The new `scripts/audit-node.mjs`, which CI now runs, reviews it by ID: it fails on any
    other advisory, and on this one if it ever reaches a shipped dependency.
  - Stopping a stale Windows build midway had left the release environment half-installed. It was
    rebuilt cleanly by `prepare:backend` before the gates ran again.
- **The development-build e2e run** failed once. A Deep run on the scripted model now ends within a
  second, because on a local model only the writing is the model's. So the Deep acceptance test
  looked for the live "Researching · Deep" header after the run had already delivered, with its
  answer, report and citation correct. The scripted model now takes 1.5 s to begin a research
  answer, as a model would (`5e0b589`).

**Verified on the final code, 2026-10-31.** The app is at `38b975e`; the browser suites ran at
`5e0b589`, which changes only the e2e scripted model.

- **CI gate.** `scripts/verify.py` passed:
  - Ruff and format (324 files) and strict mypy (180 files);
  - the secret scan (680 files) and the desktop suite (23);
  - Vitest (622 in 84 files), the production build and bundle sizes (entry 68.4 KiB);
  - API freshness and backend pytest: 1457 passed, 4 skipped, warnings as errors.
- **Shipped dependency set.** `.release-venv` was rebuilt clean from the locks. The same backend
  suite, with warnings as errors, passed 1457 with 4 skipped, and `pip check` is clean.
- **Browser.**
  - The full e2e suite passed 51/51 (28.0 min). axe was clean, and there were no console problems
    and no errors in the backend's log.
  - The screen audit's 35 screens were clean at 360, 768, 1280 and 1920 px in both themes. Its 292
    screenshots are in `qa-artifacts/owner-review-2026-10-31/`.
  - The development build passed 22/22 (3.0 min).
- **Audits.**
  - `scripts/audit-node.mjs` passed: the one advisory, `minimatch`, is reviewed and in development
    tooling only.
  - `scripts/audit-python.py`: no known vulnerabilities, with 39 reviewed Pillow IDs.
- **Packages.**
  - `dist:win` built the installer and the portable on Electron 43.8.3, with 7 fuses and both
    checksums verified.
  - `smoke:packaged`, `smoke:portable` and the packaged local-RAG smoke PASS;
    `flow-server.exe --self-check` 6/6; `verify:release-version` agrees.
  - Both executables report `NotSigned`, as expected without a certificate.
  - SHA-256: installer `71c00df7…315ce16a3`, portable `df6735c4…bfa75cd3` (full values in
    `desktop/release/SHA256SUMS-win32.txt` and README).
- **Live gates.**
  - Ollama 0.40.6 on port 11436, with model discovery and a streamed answer from `qwen3.5:2b`.
  - Tavily search; this is its first live pass.
  - FastEmbed with embedded Qdrant, from a clean cache.
  - OpenRouter was skipped, since the owner is testing it, and so was remote Qdrant, since none is
    set up.
  - Port 11436 was stopped afterwards, and 11434 was never touched.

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
| Local model on the Arc, warm, uncached ~3,000-token prompt | reading 414 tokens/s (median of 3), writing 21–22 tokens/s; flash attention on (Ollama's own default) | temporary server, 2026-10-22 |
| Local model, cold start through Flow's own Ollama | ready 27.3 s after the start (server started, model loaded on the Arc); first token 4.4 s later; stopped in 0.9 s | live, Ollama 0.40.6, `qwen3.5:2b`, 2.0 GB free RAM, temporary data folder, 2026-10-24 |
| Local model, first chat reply after the load | 3.1 s (10.0 s before; prompt reading 0.9 s, was 7.9 s) | `scripts/bench-local-inference.py`, Flow's runtime on port 11436, `qwen3.5:2b` on the Arc, 2026-10-25 |
| Local model, a new coding conversation's first reply (~3,060-token prefix) | Arc 8.6 s cold, 2.2 s with the prefix cached; CPU only 40.2 s cold, 14 s cached | same, GPU and CPU only |
| Local model, CPU only, 16k against 32k context | 76 prompt tokens/s and about 20 output tokens/s either way; 16k saves 230 MB | same |
| Research, Standard, local model (10 questions) | first token 11.5–20.7 s (median 15.4 s); answer 26.4–44.0 s (median 38.0 s) of 60 s; 7–8 sources and 3 Tavily credits each | live, `qwen3.5:2b` on a CPU-only `ollama serve` (port 11436), Tavily, `research_timeline.py`, 2026-10-31 |
| Research, Deep, local model (4 questions) | first token 6.0–25.8 s (was 130–140 s before `58f8cce`); report 129.6–150.0 s of 180 s; 6–16 sources and 6–11 credits each | same |
| Research, OpenRouter's free `nvidia/nemotron-3.5-super-vl:free` | Standard 3.4–34.7 s, Deep 15.7–21.3 s, all within their limits; the model answered HTTP 429 to most calls | same harness, 2026-10-31 |
| Local model, CPU prompt reading | about 79 tokens a second (`qwen3.5:2b`), which is why a local run's prompt is kept short | measured for the research prompts, 2026-10-31 |
| Bundle | entry 68.4 KiB; largest lazy chunk 622.6 KiB (budgets 500 / 700) | `check-bundle-size.mjs`, 2026-10-31 |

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

- **Research on OpenRouter with a paid model.** One live run used the free
  `nvidia/nemotron-3.5-super-vl:free` with Tavily, and every answer kept to its time limit. That
  model answered HTTP 429 to most calls, though, so the answers were mostly the sources' own words
  (B-137). The owner is testing OpenRouter themselves. `python scripts/live-acceptance.py`, updated for
  the staged engine, keeps its own spend cap.
- **The research eval.** Run
  `python -m evals.research.score --profile <id> [--search-profile <id>] --preset standard` (or
  `deep`; add `--legacy` for the old single loop), from `backend/`.
- **Live OpenRouter fixtures** (task 1.4): the OpenRouter recordings are still made offline, because
  recording them live needs credit. The live OpenAI-compatible check (task 2.3) no longer applies: that
  adapter was removed with the native Anthropic one (ADR-035).
- **Recorded fixtures only, never live:** the Exa and Brave search adapters, including the site and
  date filters research sends them (checked against mocked transports and each API's documentation).
  Tavily's search and extract ran live in this round's research runs (section 2.13).
- **The Ubuntu build:** defined in CI, never built here.

**Known limitations**

- **B-059:** in two live Ollama runs, a resumed research turn froze the backend's event loop for 44
  minutes. It is open:
  - The same page and the same stop-and-resume sequence run cleanly offline through the real server.
  - Since this fix, any freeze of 30 s or more writes every thread's stack to `logs/stall-*.log`, so
    the next occurrence will name its cause.
- **Research deadlines** (ADR-040): every stage has its own deadline and a result made by code if it
  runs out, so a slow model gives a thinner answer, never a late one. A provider that ignores a
  cancelled request may still bill for it.
- **Small local models:**
  - On `qwen3.5:2b`, Standard and Deep keep to their 60 s and 180 s (section 2.13). On a local model
    the route, the Deep plan, the choice of pages and the evidence come from code, so the model only
    writes.
  - A Deep report from such a model sometimes names no source for its sentences. Those sentences are
    then counted as unverified (the basis is "mixed"), and the sources' own words follow them, cited.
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
- **Local models stay in memory while Flow runs** by default (2.7 GB for `qwen3.5:2b`). Settings ›
  Providers & models › Local model (Ollama) can instead keep them until you unload them, or for 30 or 5
  minutes after their last use, and the model chip unloads one at once.
- **The integrated GPU** applies only to an Ollama that Flow starts, and only on a computer without a
  discrete GPU; an Ollama started separately, such as the Ollama app, keeps its own settings. On a
  computer with both, Flow's Ollama starts twice at launch (12.3 s for both here) before the model loads.
- **Pillow** stays at 12.3.0 until fastembed allows 13.0 (B-114); remove the exceptions in
  `scripts/audit-python.py` then.
