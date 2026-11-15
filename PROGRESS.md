# Progress — production overhaul

Spec: [docs/OVERHAUL_SPEC.md](docs/OVERHAUL_SPEC.md). Plan: [PLAN.md](PLAN.md). Issues: [AUDIT.md](AUDIT.md).
Decisions: [docs/DECISIONS.md](docs/DECISIONS.md). Branch: `overhaul/production` (local commits only, never pushed).

Read this file first after any break or context compaction.

## Current phase

**All nine phases are implemented and verified** (Phase 9 closed 2026-10-11); see
[docs/FINAL_REPORT.md](docs/FINAL_REPORT.md). Work followed the owner's strategy of 2026-10-05:
implementation first across all phases, then consolidated testing in Phase 9.

A final review on 2026-10-13 checked the codebase against the spec and every task's acceptance criteria. It
fixed B-060 – B-065 and added the tests those criteria asked for (FINAL_REPORT section 2.7). A second review
on 2026-10-17 read the code itself and fixed B-066 – B-082 (FINAL_REPORT section 2.8). On 2026-10-17 – 18
the owner asked for a code map that explains how the code connects, coding extras, and research features;
they are built, with B-083 – B-090 fixed on the way (FINAL_REPORT section 2.9).

On 2026-10-19 – 20 the owner asked for fast local inference, two providers only, Perplexica removed, chat
polish and a better code map; they are built, with B-091 – B-101 fixed on the way (FINAL_REPORT section
2.10). A final production review on 2026-10-21 – 24 fixed B-102 – B-118 and re-verified and re-packaged
everything (FINAL_REPORT section 2.11). On 2026-10-25 the owner's review of the interface and the harness
brought one Claude-style composer for every mode, Settings → Usage, a code map trimmed to what explains
code, the harness guards of ADR-039 and a faster first local reply, with B-119 – B-130 fixed
(FINAL_REPORT section 2.12).

On 2026-11-08 the owner's final review ("Final Draft check") brought Flow's license into the installer and the app (ADR-055), a title bar in the app's colours (ADR-056), one sidebar and chat column, web search Off / Ask / Auto in every mode (ADR-057), research whose depth is set by the work within 4 and 10 minutes with a report card in the chat and two formats (ADR-058), a coding agent that asks before any command reaches outside its folder, every shortcut tested, a UI checked at 18 window sizes, and a guide to signing releases (docs/CODE_SIGNING.md), with B-184 – B-190 fixed.

On 2026-11-10 – 12 the owner's last pass before production removed what Flow does not need (dead code, and 4.5 GB of old runs and build leftovers on disk), verified the third-party licences (B-193: the notices now match what ships, and the type checker is out of the app), fixed two tests that had expired with the date (B-192) and the report card's link spacing (B-194), and passed every gate, the package and a live run again (README, "Status of the last verification"). For a push, every folder has a README, the history was scanned for secrets, and the ignore rules cover keys, certificates and `PROMPT.md`.

On 2026-11-14 the owner's use of the installed app brought accent-coloured ready states, fixed mode colours (ADR-060) and conversations that stay in their project, with a "project / conversation" top bar (ADR-059), B-195 – B-201. The final verification the same day checked every function and the coding and research agents' workflows in order: the installed app, the release gate, the architecture against its documents, every e2e suite, both dependency audits, live research and coding on a local model, and code and research through the real server. It fixed B-202 (a deleted project's new conversation), B-203 (a test race), B-205 (eval tasks laid out with caches) and B-206 (a run's own limit named as a provider failure). At the owner's request it then fixed the rest (2026-11-14 – 15): B-204, three new Pillow advisories, by moving to Pillow 13.0.0 with FastEmbed 0.9.1, so the Python audit has no exception left; B-207, a stuck detector that did not see a file rewritten back and forth, with a check for files put back as they were and failing the same way (ADR-061), measured on all 18 coding tasks with and without it (25 and 23 of 36 passed, within noise; each run it stopped failed without it too); B-208, a stuck stop that the automatic checks sent straight back to work; and B-209, found checking the run's leftovers: on Windows a folder deleted in the explorer stopped partway when it held read-only files, as every git clone does (README, "Status of the final verification").

On 2026-10-30 the owner's review "Changes in the flow application" brought one activity block per reply
with a 45-second chat web budget (ADR-042), projects in every mode (ADR-041) and research as a staged
engine with two timed modes, Standard ≤ 60 s and Deep ≤ 180 s (ADR-040), with B-131 – B-136 fixed on the
way. Its live runs with the owner's Tavily key on a local `qwen3.5:2b` and on OpenRouter's free model found
B-137 – B-144, all fixed; every Standard answer came within 60 s and every Deep one within 180 s. The
gates' audits found B-145, dependency advisories published since 2026-10-25, fixed or reviewed. Every gate
and the packages passed again on the final code (FINAL_REPORT section 2.13). The owner tests OpenRouter
with a paid model themselves.

Open items need the owner: confirming that their email may appear in LICENSE.txt, the version bump, a
code-signing certificate, a push for hosted CI, and the strong-model run on OpenRouter, which the owner is
doing themselves (tasks 1.4 and 2.3 live checks). The licence itself is done (ADR-055, B-029 closed). B-059 is closed: every freeze it recorded was the computer asleep.

## Execution ledger

### Owner's review (2026-10-30)

Single agent, from the approved plan (`lively-petting-tide`). Commits, local only:

- [x] `ab09452` one activity block per reply, a 45-second web budget, parallel read-only calls, no summary
  panel, a structured composer with the model picker in it (ADR-042)
- [x] `c627c75` projects in the sidebar of every mode, with origin, search and move-to-project (ADR-041)
- [x] `ef2228a` the staged research engine: clock, router, Tavily search and extract, gate and rerank,
  evidence, writer and check, Standard and Deep (ADR-040); backend 1444 passed, 4 skipped
- [x] `8ae81dd` research UI: Mode and Format menus, progress under the question, Settings › Research;
  frontend 84 files, 621 tests
- [x] `cf65d91` research run records in Settings › Usage; e2e on the staged engine; ADR-040 – 042
- [x] docs: README, ARCHITECTURE, AUDIT (B-131 – B-136), CHANGELOG, PROGRESS
- [x] `d05a02b`, `b8e65e1`, `15b3f78`, `58f8cce`, `320f433` live runs with the owner's keys (from
  `credits.env`, never printed or committed; the owner's limits of 750 Tavily credits, 750 OpenRouter
  requests and US$2, kept in a ledger; used 221 credits with the live gate's one, about 100 requests,
  US$0): 10 Standard and 4 Deep
  on Ollama `qwen3.5:2b` (port 11436, temporary data) and on OpenRouter's free model; B-137 – B-144 fixed,
  and a sooner first token (Deep on a local model 6–26 s, was 130–140 s). The owner tests OpenRouter with
  a paid model themselves
- [x] `fe9ed90` the research eval and the live acceptance script run the two timed modes
- [x] `38b975e` B-145: `pypdf` 6.21.4; two more Pillow IDs reviewed; `scripts/audit-node.mjs` reviews npm
  advisories by ID (`minimatch` in dev tooling only) and CI runs it; a test for B-144
- [x] `5e0b589` the e2e scripted model takes 1.5 s to begin a research answer, so a run's live header can
  be seen (the dev-build Deep test had looked after the run delivered)
- [x] full gates on the final code (FINAL_REPORT 2.13):
  - `verify.py` (backend 1457 + 4 skips, Vitest 622, desktop 23) and `.release-venv` (rebuilt clean;
    1457 + 4 skips);
  - the full e2e 51/51 (axe and the screen audit clean) and `test:dev` 22/22;
  - both audits;
  - `dist:win` with fuses and checksums, both smokes, the local-RAG smoke, self-check 6/6 and the release
    version;
  - the live Ollama, Tavily and FastEmbed gates
- [x] FINAL_REPORT section 2.13 with the measured timings; the screen audit's screenshots for the owner in
  `qa-artifacts/owner-review-2026-10-31/`

### Owner's review (2026-10-25)

Single agent, from the plan the owner approved: the chat home's layout, one composer like Claude's in
every mode, no shift when Think is toggled, usage and cost moved to Settings → Usage (by mode, Ollama and API
apart, by tokens), a code map with only what helps a developer, a harness as robust as Claude Code's, and
inference as fast as possible with or without a GPU.

- **Found:** B-119 – B-130.
  - **B-119, B-120:** the home's Projects spanned the window; `.secondary-action` had no CSS rule.
  - **B-121:** toggling Think reconnected and replayed the transcript.
  - **B-122 – B-126:** writes without a current read; repeated identical tool calls; answers cut off at
    the output limit; empty replies; fenced or double-encoded tool arguments.
  - **B-127:** one research worker's exception failed the whole run.
  - **B-128 – B-130,** found re-reading this round's code before release: a continued answer's
    thinking split it on screen; two quick Think clicks could save out of order; custom pricing
    offered free local models and had an unstyled button.
- **Commits:**
  - `607b2e6` the chat home's Projects and the missing button styles, with a class-rule test.
  - `8963c09` one Claude-style composer for every mode; Think rides on each prompt.
  - `2c3ccb6` Settings → Usage by mode, local and API; usage and cost leave the conversation.
  - `e856408` the code map keeps what explains code; a jump to a symbol draws again.
  - `b08b89b` read before write, repeat guard, truncation, empty replies, tolerant arguments, isolated
    workers (ADR-039).
  - `5b975be` the load warms the GPU; a new conversation skips a round trip;
    `scripts/bench-local-inference.py`.
  - `65e9d6e` two tests meet the harness guards.
  - `a9358da` found re-reading this round's code: a continued answer with Think on streams as one
    message; Think saves in click order; custom pricing offers only API models.
  - `766dd48` the e2e code-graph test without the removed path endpoint; the screen audit measures
    after animations and covers the Chat and Usage settings.
- **Speed:** the first chat reply on the Arc went from 10.0 s to 3.1 s. A warm-up for a conversation
  not yet created and a CPU-only 16k context were measured and not adopted (ADR-036 amendment).
- **Verified on `766dd48`** (details in FINAL_REPORT 2.12):
  - `verify.py` passed (backend 1437 + 4 skips, Vitest 611, desktop 23); `.release-venv` 1437 + 4 skips;
  - e2e 51/51 with the screen audit clean at four widths in both themes, and `test:dev` 22/22;
  - audits clean (Pillow excepted, B-114);
  - `dist:win` with fuses and checksums, both smokes, self-check 6/6, the release version, the
    packaged local-RAG smoke;
  - live: the benchmark through Flow's runtime on port 11436 (model fully on the Arc, first chat reply
    3.1 s), and the Ollama and FastEmbed gates.
  - Installer SHA-256 `27f2b48c…f80c04e`, portable `eb340b98…fcb7e24`.

### Last verification (2026-10-24)

Single agent, resuming the final production review's plan, with the owner's request of 2026-10-24: "make
sure the inference should be fast as possible. it should run on any system faster; currently work on
windows only".

- **Found:** B-112 – B-118.
  - **B-112:** the integrated-GPU flag measured on this iGPU-only machine could, on a computer with a
    discrete GPU as well, put the model on the slower device.
  - **B-113, B-114:** dependency advisories published since the review.
  - **B-115:** pywinpty missing from the notices.
  - **B-116:** the coding top bar cramped from 900 to 1100 px.
  - **B-117:** a foreign-key failure in the run log, once per e2e run, and code-graph events stored with
    runs.
  - **B-118:** a question typed while a first file created the conversation could not be sent with
    Enter for a frame (the development-build e2e run, from a cold start).
- **Commits:**
  - `851bf6f` Ollama runs on the discrete GPU when the computer has one; callers wait for a start under way.
  - `70405fc` npm and Python security updates, the decoder on Zod 4, the regenerated notices; Pillow 12.3.0
    kept as a reviewed exception (fastembed refuses 13.0, its only fix; no user's image reaches it).
  - `e3a0beb` the coding top bar fits a small window.
  - `c6b3661` code-graph events and unrecorded runs kept out of the run log.
  - `7a6dd41` a question typed before a first file stays in the box.
- **Speed:** flash attention ("auto") and a q8_0 KV cache were measured again with Ollama 0.40.6 and left
  unset; nothing else here reads or writes faster. The restart on a hybrid computer costs one extra server
  start at launch.
- **Verified on `7a6dd41`** (details in FINAL_REPORT 2.11):
  - `verify.py` passed (backend 1416 + 4 skips, Vitest 595, desktop 23); `.release-venv` 1416 + 4 skips;
  - e2e 50/50 and `test:dev` 22/22;
  - audits clean (Pillow excepted, B-114);
  - `dist:win` with fuses and checksums, both smokes, self-check 6/6, the release version;
  - FastEmbed live, packaged and direct; live Ollama on port 11436, with the model fully on the Arc.
  - Installer SHA-256 `6e4ad794…f1f9bec`, portable `b817d6ca…f7ca4c3`.

### Final production review (2026-10-21 – 22)

Single agent, from the plan the owner approved ("do a one final verification for the production ready …
modify the things if it has any mistake"), with two requests added on 2026-10-22: local inference as fast as
possible, and the message box properly aligned in chat, research and coding.

- **Review:** the code of the 2026-10-19 – 20 round (about 5,000 lines) and every current document, read
  against the code. Found B-102 – B-111; each code defect was reproduced by a test that failed first.
- **Commits:**
  - `05a591d` Ollama: the scrubbed environment, one server per address, IPv6, a bounded stop (B-102 – B-105).
  - `d8ae214` a failed repository map fails no turn, the repeat guard per turn, the quote cap (B-106 – B-108).
  - `66a92c6` the composer lined up and the code graph in its own words (B-109, B-111); the documents
    (B-110) are committed with the last verification below.
- **Inference speed, measured on the Arc** (temporary Ollama on port 11435, `qwen3.5:2b`, 32k context,
  ~3,000-token uncached prompts, each variant in its own server): flash attention made no difference,
  because Ollama 0.40.6 already enables it on this GPU ("auto"); an apparent 16% gain was the warm-up of
  whichever variant ran first, and vanished with the order reversed. A q8_0 KV cache saved 0.2 GB and
  nothing else. A bigger prompt batch was slower: median 414 tokens/s at Ollama's default 512, 390 at
  1024, 375 at 2048, each using more memory. Flow's settings are already the fastest of these on this
  machine and were left as they are.

Single agent, from the plan the owner approved (`lively-petting-tide`): keep the model loaded until Flow
closes, thinking off by default with a Think toggle, live checks on Ollama, web search and the Arc GPU,
and the top-bar meter removed.

- **Commits:**
  - `4f3e119` chat and code map: scrolling while an answer streams, the sidebar's close button, accent
    swatches in their own colours, no token lines or usage meter, a code map that fills its panel.
  - `f16691a` two model providers, Ollama and OpenRouter; settings migration v12 (ADR-035).
  - `b1c52ee` Perplexica removed; settings migration v13 (ADR-037).
  - `4193a2e` the local model loaded once and kept, cache-friendly prompts, read-ahead, thinking off by
    default (ADR-036; B-091 – B-094, B-096).
  - `a1c447c` an Ollama that Flow starts uses the integrated GPU.
  - `39954a0` the model chip, the waiting row, the Think toggle and the Local model settings (B-095 is in
    `4f3e119`).
  - `e0738f5` research on a small local model (ADR-038; B-097 – B-100).
  - `7a2ee43` a repeated search points to its results (B-101).
- **Measured live** (temporary data dir, `qwen3.5:2b`, Arc iGPU): a prepared conversation's first answer
  began in 7.7 s (49.5 s before) and a follow-up's in 1.8 s (30.5 s before); quitting unloaded the model
  and left no Ollama process. A Quick research run with the built-in DuckDuckGo search delivered a
  sourced report, with 7 of 7 cited claims supported.
- **Verified (2026-10-20):** backend 1403 passed, 4 skipped; frontend 75 files, 589 tests; desktop helpers
  23/23; every static check clean; e2e 50 passed (23.0 min), and the development build 22 with no console
  errors; npm and pip audits clean. Packaging: the installer and the portable app built with 7 fuses and
  checksums verified; both pass their smoke tests, and the packaged backend's `--self-check` passes 6/6.

### Implemented, awaiting consolidated verification

- **Code map, coding extras and research features (2026-10-17 – 18):** single agent, from the plan the
  owner approved (survey of current research tools; the owner chose source controls, files as sources,
  report styles and follow-ups).
  - **Commits:**
    - `6193e55` code graph: names, receivers and lines for every reference; calls through each file's
      imports; tsconfig paths and go.mod; folders level, connection details, outlines, hotspots, batch
      impact; one frozen snapshot per version (ADR-032; B-086 – B-088).
    - `d7aa719`, `3b6ee7d` the full-window code map: clickable links with their code lines, code preview,
      call hierarchy, outline, edge legend, churn and changes colouring, "Ask in chat".
    - `55e549c` the repository map in the coding agent's instructions (ADR-033), `/fix`, `/review`,
      `/explain`, `/tour`, and desktop notifications for long runs and waiting plans.
    - `6af692a` research backend: source rules in every engine and tool, the user's files and links as
      sources, `read_source`, report styles, follow-ups, BibTeX/RIS (ADR-034; B-083 – B-085).
    - `4b411ee` a message sent while its file uploads is sent, not lost (B-089).
    - `39fa9e8` research UI: style, source rules, the plan's pages, the user's sources, follow-ups,
      citation exports (B-090).
  - **Tests added:** backend `test_codegraph_connections.py`, `test_repo_map.py`,
    `test_research_source_rules.py`, `test_research_user_sources.py`, `test_report_citations.py` and the
    export route; frontend code map, dock, options, report and composer cases; e2e scenarios for the
    code map, the repository map, an attached file cited as the user's own, site rules reaching the
    search engine, and the upload race; the accessibility scan covers the code map and the source rules.
  - **Checks (2026-10-18):**
    - backend 1483 passed, 4 skipped (the same four as before); frontend 71 files, 561 tests; desktop
      helpers 23/23;
    - Ruff, format, strict mypy (176 modules), ESLint, Prettier and `tsc` clean;
    - secret scan 641 files clean; API contracts regenerate unchanged;
    - e2e 45 passed (23.7 min), axe included; development build 22 passed (3.0 min) with no console
      errors or warnings;
    - bundle: entry 72.0 KiB, largest lazy chunk 622.6 KiB, the code map still lazy;
    - npm audit (3 packages) and pip-audit: no known vulnerabilities;
    - `npm run dist:win`: installer and portable built, 7 fuses and checksums verified; `smoke:packaged`,
      `smoke:portable` and the frozen backend's `--self-check` (6/6) pass.
- **Second review (2026-10-17):** a single-agent read of the code itself (the uncommitted previous pass,
  the socket and agent loop, tools, sandbox, checkpoints, research, storage, providers, the desktop shell
  and the frontend store). Every runtime defect was reproduced in a throwaway folder before it was fixed;
  the provider defects were checked against Anthropic's live docs the same day.
  - **Fixes (one commit per group):**
    - B-066 – B-068: Windows junctions. Rollback deleted the files behind a junction the turn made; the
      explorer deleted or moved the real folder behind one; the workspace walk (glob, grep fallback, code
      graph) followed one out of the workspace.
    - B-069: CRLF files kept their line endings nowhere, and read and edit disagreed on a file's hash.
    - B-070, B-071: ripgrep returned absolute paths and skipped `.gitignore` outside git; absolute paths
      inside the workspace were refused.
    - B-072, B-073: the native Anthropic adapter sent the temperature current Claude models reject (every
      request failed, the connection test included), hid thinking, dropped refusals, and starved titles;
      direct OpenAI got the same temperature.
    - B-074 – B-078: socket errors closed the session; a failed usage write failed the turn; the model was
      told to retry refused tools; capability denials said "read-only mode"; call purposes were wrong.
    - B-079 – B-082: repeated failures lost their error card; socket handler errors were swallowed; dead
      code; a duplicated desktop comment.
  - **Tests added:** every fix has a regression test written to fail first (backend 1321 → 1363 passed,
    frontend 508 → 512).
  - **Checks (2026-10-17):**
    - backend 1363 passed, 4 skipped; frontend 69 files, 512 tests; desktop helpers 23/23;
    - Ruff, format, strict mypy (172 modules), ESLint, Prettier and `tsc` clean;
    - secret scan 624 files clean; API contracts regenerate unchanged;
    - e2e 40 passed (24.4 min); development build 17 passed (2.3 min) with no console errors or warnings;
    - npm audit (3 packages) and pip-audit: no known vulnerabilities;
    - `npm run dist:win`: installer and portable built, 7 fuses and checksums verified; `smoke:packaged`,
      `smoke:portable` and the frozen backend's `--self-check` (6/6) pass.
- **Final review (2026-10-13):** a single-agent pass over the codebase against `PROMPT.md` and the "done
  when" criteria in remaining_work.md.
  - **Fixes:**
    - B-060: Anthropic prices (Sonnet 5.5 cache reads; Haiku 5.5 with its long-prompt rates).
    - B-061: refusal and ask messages for tools set per tool.
    - B-062: eight silent error handlers now log.
    - B-063: tool-card decision labels.
    - B-064: panel sizes when a side panel is closed (React's invalid-layout warning).
    - B-065: test type ignores, e2e debug logging, inline styles, 36 `^` dependency ranges pinned.
    - The landing's last uses of "workspace" for a mode (B-040).
  - **New tests:**
    - Backend: `test_tool_permissions.py` (13), `test_context_compaction.py` (9),
      `test_usage_ledger.py` (12), and graph area names.
    - Frontend: `ThemeToggle.test.tsx`; tool card, session, conversation and landing cases.
    - e2e: Deny is never run, allow-for-session, settings survive close and reload,
      `console-clean.spec.ts`, and the overflow check in the screenshot matrix.
    - A development-build pass (`npm --prefix e2e run test:dev`), now in `scripts/verify.py --browser`.
  - **Checks:**
    - backend 1321 passed, 3 skipped; frontend 69 files, 508 tests;
    - e2e 40 passed (22.5 min); development build 17 passed;
    - lint, format, strict types and the secret scan are clean.

- **Phase 9 Verification (2026-10-10/11):**
  - **Rename (owner request, ADR-031):** "open Friday" is now **Flow** everywhere it is a name, with a new
    three-wave icon. Storage identities are unchanged, and old spellings (`OPEN_FRIDAY_*`, the
    `"friday"` theme family, `open-friday/1` exports, `friday:*` preferences) are still accepted
    (`backend/tests/test_rename_compat.py`).
  - **9.1 Fresh clone:** a clone into a path with spaces, `scripts/setup.ps1` (7 min) and the README
    boot check pass. The first boot surfaced B-054 (fixed).
  - **9.2 Checks:**
    - backend 1286 passed / 3 skipped; frontend 68 files / 500 tests; desktop helpers 23 tests;
    - Ruff, strict mypy, ESLint, Prettier, tsc and the secret scan are clean;
    - browser e2e: 33 tests (accessibility, acceptance, audit guards, the screenshot matrix at four
      widths in two themes, performance, smoke, streaming) and the Electron shell e2e all pass;
    - npm and pip audits are clean.
  - **9.3 Audit:** every bug and spec gap is Fixed or Deferred with a reason, except B-029 (owner) and B-059 (open).
    Phase 9 found and fixed B-053 (OpenRouter 404 for models without `temperature`), B-054,
    B-055, B-056 (no settings section picker below 820px, plus two other cancelled overrides;
    `styles/media-order.test.ts` now guards every stylesheet), B-057 (a stalled model call could
    hold a research run past its time budget), B-058 (Ollama reserved the model's maximum context
    on every call) and the rest of B-035 (top bar actions off-screen at 360px).
  - B-059 was open then. In live Ollama runs the backend seemed to freeze for 44 minutes, and it did not
    reproduce offline. Closed on 2026-11-05: the computer was asleep (see AUDIT.md).
  - **9.4 Acceptance:**
    - scripted model: `e2e/specs/acceptance.spec.ts` covers branching, attachments, search,
      export/import, navigation and the code graph on a real codebase;
    - live: `scripts/live-acceptance.py` against the local Ollama `qwen3.5:2b` (the OpenRouter
      account has no credit, so paid models answer HTTP 402). Results are in FINAL_REPORT section 2.
  - **9.5 Review:** done by the implementing agent, at the owner's instruction to work as a single
    agent (no separate reviewer).
  - **9.6:** [docs/FINAL_REPORT.md](docs/FINAL_REPORT.md).

- **Phase 8 Hardening (2026-10-10), tasks 8.1–8.5:**
  - **8.1 Performance:** session list paged by 100 rows; file-tree children mounted only when a folder
    opens; `e2e/specs/performance.spec.ts` measures startup 379 ms, time to first token 1.6 s (scripted
    model), opening a 200-message conversation 1.6 s, scroll p95 34 ms with 11 rows mounted, heap
    24.8 MB (AUDIT section 8). The run found B-048 (imports could not reopen), fixed by binding imports
    like new conversations (`backend/app/session_binding.py`).
  - **8.2 Accessibility:** `e2e/specs/accessibility.spec.ts` (axe WCAG 2.0/2.1/2.2 A+AA on 32 screens,
    light and dark; keyboard walkthrough; reduced motion). Fixed B-049 (graph map crash on refresh),
    B-050 (focus return, `useReturnFocus`), B-051 (contrast: token values recomputed per theme, filled
    controls on the 600 step, status ink), B-052 (labels, `dl` structure, editor names, target sizes).
    The e2e fake model now answers the research pipeline's roles by system prompt.
  - **8.3 Security:** review recorded in AUDIT section 8; grep gate tests
    (`frontend/src/test/security-gate.test.ts`, `backend/tests/test_security_gate.py`); npm audits
    (frontend, desktop, e2e) and pip-audit clean.
  - **8.4 Packaging:** ripgrep 15.2.0 bundled and SHA-256 verified (`desktop/scripts/bundle-ripgrep.mjs`);
    frozen-backend `--self-check` (`backend/app/selfcheck.py`) run by the build; PyInstaller data for
    trafilatura, jusText and tld; electron-updater 6.8.9, off unless a feed is configured
    (`desktop/electron/updates.cjs`); `THIRD_PARTY_NOTICES.txt` generated (`scripts/generate-notices.py`,
    439 packages) and shipped. `dist:win` itself runs in Phase 9. LICENSE left to the owner (B-029).
  - **8.5 Docs:** README (research pipeline, providers, troubleshooting, packaging, signing, updates);
    `docs/ARCHITECTURE.md` (moved, diagrams, code graph and research rewritten); CONTRIBUTING (hardening
    suites, security rules, releases); CHANGELOG.
  - **Version proposal (D5):** 3.0.0 — the overhaul changes storage schema, the research pipeline and the
    graph engine. Not applied; the version stays 2.1.3 until the owner agrees.

- **Phase 7 Research (2026-10-10), tasks 7.1–7.10 (ADR-030):**
  - **7.1 Eval:** `backend/evals/research/` has 15 questions with key facts and good-source domains,
    and `score.py` for correctness, citation accuracy and good-source rate. `--legacy` scores the
    old single loop for the before/after.
    - Not run yet: it needs a live model. Phase 9 runs it with OpenRouter, within the $5 cap.
  - **7.2 Pipeline:** route → clarify → editable plan → parallel read-only workers → reflect →
    evidence-only synthesis → per-claim verification → deliver.
    - "Limitations and confidence" is enforced in code.
    - Steering, plan approval, resume, and follow-ups that reuse prior evidence.
    - Fixes B-026 and B-031.
  - **7.3 Evidence (schema 13):**
    - Sources gain publisher, author, published date and normalized URL; notes gain claim and
      locator.
    - Dedupe by normalized URL and by content hash.
    - `research_runs` stores stage state for resume.
  - **7.4 Sources:**
    - Exa and Brave as keyed search providers, pinned to their official hosts.
    - `search_papers` (OpenAlex, arXiv, Semantic Scholar; abstracts are citeable) and
      `search_wikipedia`.
    - DOCX and URL ingest into the library.
  - **7.5 Fetching:** trafilatura main content that keeps headings (B-032), honest user agent,
    robots.txt, per-host pacing, and a 24 h page cache in app data. The SSRF guard is unchanged.
  - **7.6 Quality:** relevance/authority/recency ranking; authority labels and dates in results and
    in the source list.
  - **7.7 Limited sources:** labelled in the run dock, the report and the source list; the basis is
    restored on reopen (B-044).
  - **7.8 Safety:**
    - Workers hold only read tools.
    - An injected page's "run_command" fails as an unknown tool.
    - Fetched content is fenced as untrusted.
  - **7.9 UI:**
    - Composer: depth presets with budgets and a cost estimate; it stays enabled to steer a run.
    - Run dock: the editable plan, workers, budget meters, sources with backend-proxied favicons
      (data: URLs under the CSP), contradictions, steering, the verification summary, and Resume.
    - Reports: the excerpt on citation hover, DOCX export, and tables in every format (B-025).
    - Settings: default depth, plan review, clarifying questions, worker model, and the Exa and
      Brave profile kinds.
  - **Tests:**
    - Backend: `test_research_pipeline.py` (10) and `test_research_support.py` (41); the research
      WebSocket tests were ported to the pipeline.
    - Frontend: the run store, dock and options tests.
    - Found by the tests and fixed:
      - the source cap cut off workers before they could save notes;
      - the review-plan setting made Quick runs wait;
      - concurrent workers lost their tool-call ids (now a context variable).

- **Phase 6 Code graph (2026-10-09), tasks 6.0–6.7 (ADR-029, supersedes ADR-003):**
  - **6.0 Spike.** graphify's one-file update stayed at 50–98 s, so the incremental path became our own
    index (option b). Measured on this repository (434 files / 131k LOC):
    - building: cold 13.9 s, warm 0.57 s, one changed file 90 ms;
    - queries: search 9 ms, impact 17 ms, insights 180 ms, file view 185 ms.
  - **6.1 Engine.** `backend/app/codegraph/` parses locally with pinned tree-sitter grammars for eight
    languages, caches outlines in `<DATA_DIR>/graphs/<key>/index.db` and builds on a worker thread.
    A debounced `watchfiles` watcher (the Settings toggle) and the agent's own edits update it
    incrementally. `graph_progress`, `graph_status` and `graph_updated` events go to the open session,
    sent after `ready`.
    - graphify is removed: its runtime, REST endpoints, settings fields, error codes and tool.
    - Retired settings keys load cleanly.
    - Nothing is written into the repository (B-019).
  - **6.2 Enrichment.**
    - Nodes: directory, file, symbol (class, interface, type, function, method, constant) and package.
    - Symbol detail: kind, line range, signature, docstring, LOC, exported flag, language and git churn.
    - Edges: contains, imports (including `from pkg import submodule`), calls (chained calls resolve
      their last name), extends/implements, and tests.
  - **6.3 Services.**
    - Lookup and relationships: fuzzy search, details, resolve, N-hop neighbourhood, path and impact
      (with file and test counts).
    - Whole-graph analysis: PageRank, Louvain communities, import cycles, insights, module summary and
      a local overview.
    - Views and export: bounded views (clusters, files, symbols; at most 2,500 nodes) and JSON/GraphML.
    - REST is `/workspaces/{id}/codegraph/*` with typed response models.
  - **6.4 Renderer.**
    - Sigma 3 + graphology in a lazy chunk; Sigma is imported only when WebGL exists.
    - Worker layouts: ForceAtlas2, dagre hierarchy and radial.
    - Semantic zoom (areas → files → symbols) with a breadcrumb.
    - Colour by community, folder or language from new `--graph-1..8` tokens; size by links,
      importance or LOC.
    - Legend, minimap, fit and zoom; reduced motion turns off animation.
    - The node list is the keyboard and screen-reader interface and the no-WebGL fallback.
  - **6.5 Interactions.**
    - Search and inspection: fuzzy search that jumps to a result; a details panel (signature,
      docstring, callers, callees, imports, imported-by, extends, subclasses, tests); double-click
      opens the file at its line; hover and focus light a node's neighbours.
    - Filters and analysis: hide tests, vendored or generated code; an N-hop focus; a hop-by-hop path;
      an impact count with a highlight; an Insights tab whose cycles can be shown on the map.
    - Export: PNG, SVG, JSON and GraphML.
  - **6.6 Integration.**
    - "Show in graph" from the file tree and editor.
    - The `graph_query` tool (find_symbol, callers, callees, path, impact, module_summary, overview;
      `code_graph` alias).
    - Composer @-mentions search the graph.
    - The map refreshes, and files the agent touches are highlighted live.
    - The overview is computed locally. The optional model-written summary is deferred, as ADR-029
      records.
  - **6.7 Measured:** see 6.0. Rendering frame rate at thousands of nodes is measured in Phase 8.
  - **PyInstaller:** the grammar modules are hidden imports. Packaged verification happens in 8.4.
  - **Tests:**
    - Backend: 47 new codegraph tests (extraction, index, incremental updates, services, runtime,
      tool, REST). Full suite: 1214 passed, 3 skipped (graphify tests deleted).
    - Frontend: the GraphPanel and map behaviour tests, and the layout and style unit tests.

- **Phase 5 Code mode (2026-10-07), tasks 5.1–5.12 (ADR-028):**
  - **5.1 Workspace.** The header picker lists recent workspaces first. Coding conversations have a
    permission-mode picker in the header (it reconnects with the new snapshot).
  - **5.2 Confinement.**
    - Windows: junctions, alternate data streams, reserved device names and other-drive paths are
      refused; the `\\?\` long-path prefix is normalised.
    - Writes re-check the real path just before the rename (the resolve→write race).
    - `.gitignore` is honoured without ripgrep (`pathspec`), and binary files are detected.
  - **5.3 Guidance.** Root AGENTS.md/CLAUDE.md capped at 16 KB, README no longer injected. Nested
    instruction files are delivered once, when the agent reads a file in their folder.
  - **5.4 Tools.**
    - `glob`.
    - `grep` (`search_code` stays as an alias), using bundled or PATH ripgrep, with a .gitignore-aware
      Python fallback.
    - `git`: status, diff, log and show read; branch and commit ask; no remotes.
    - `todo` and `graph_query` aliases.
    - Commands run on a real PTY for trusted-host workspaces.
    - Former names still resolve in dispatch and in saved permissions.
  - **5.5 Verification.**
    - Checks are detected from package.json, pyproject (ruff, mypy, pytest), Makefile, cargo and go, or
      a per-workspace list.
    - They run after a turn with edits, under the `code_execution` decision.
    - Failures go back to the model for a bounded number of rounds, shown as cards in the transcript.
  - **5.6 Modes.** Plan, Ask, Auto-edit (new), Full auto, with an optional command allowlist; the built-in
    denylist was extended.
  - **5.7 Hunk review.** The approval dialog shows unified or side-by-side `@codemirror/merge` views.
    Each change can be accepted or rejected, and the result is applied through the existing hash check.
  - **5.8 Checkpoints.** A shadow-git snapshot is taken before each coding turn, with an atomic
    server-side rollback (edits, created and deleted files, command side effects) that can be undone.
  - **5.9 Trace.** A finished card shows the server's duration (B-017), with the approval decision and
    full output from 2.7.
  - **5.10 Workbench.**
    - A Shell tab: your own shell over `/api/v2/terminal` (xterm, lazy).
    - Rust, Go, Java, C/C++, SQL, YAML and XML in the editor (lazy).
  - **5.11 Mentions.** The composer is a combobox with `aria-activedescendant`. Mentioned files and
    symbols show as removable chips.
  - **5.12 History.** The sidebar filters to this workspace or all workspaces. A Resume banner appears
    for runs cut off by a restart.
  - **Packages (exact-pinned):**
    - Backend: `pathspec` 1.1.1 and `pywinpty` 3.0.5 (Windows), with a mypy stub override for winpty.
    - Frontend: CodeMirror language packs.
  - **Checks run:**
    - Static and contract checks: Ruff, format, strict mypy (154), TypeScript, ESLint, Prettier,
      contracts, secret scan.
    - Backend: 51 new tests pass, among them real ConPTY output, exit codes and timeout kill, a Windows
      junction escape, and git rollback and undo. The full suite was 1,252 passed (4 existing skips)
      before one guard test was fixed.
    - Frontend: 504 tests pass.
    - Build: entry 71.6 KiB, largest lazy chunk 622.6 KiB.
  - **Deferred to Phase 9:**
    - Live and visual: e2e coverage of terminal, rollback, the hunk-review UI, the verification loop
      against a real model, and screenshots.
    - Packaging: bundling ripgrep and pywinpty under PyInstaller (8.4).

- **Phase 4 Chat mode (2026-10-06), tasks 4.1–4.12 (ADR-027):**
  - **4.1 Branches.** Transcript schema 12 gives messages a parent and sessions an active leaf.
    Existing conversations are back-filled as single branches. Edit (on a prompt) and Regenerate (on the
    last answer) send `prompt.branch_from`; `select_branch` and a ‹ n / m › switcher move between
    versions. History for the model is the active path. `turn_persisted` gives a live prompt its seq,
    run and branch.
  - **4.2 Markdown.** Every `pre > code` is a code block (B-011), with Wrap, Copy and Canvas actions.
    KaTeX is lazy and runs after sanitization. `$…$`, `\(…\)` and `\[…\]` are normalised with a
    pandoc-style rule, so prices never read as math. Mermaid is lazy, strict, and shown as an image,
    with a source toggle.
  - **4.3 Thinking.** Streamed reasoning is stored beside its answer (`messages.reasoning`, never sent to
    a model) and reopens as a collapsed card (B-041).
  - **4.4 Attachments.**
    - Picker, drag-and-drop and paste.
    - `POST /attachments`: content-sniffed images, PDFs and text; size limits; content-addressed storage.
    - PDF page count and text come from the isolated worker.
    - Each request resolves a file by model capability: vision images, native PDFs, otherwise extracted
      text.
    - Chips in the composer and the transcript; included (as metadata) in export.
  - **4.5 List.** Model-written titles after the first answer (cheap/compaction client, accounted).
    Pin, a Pinned group, undoable delete with an Undo toast and 15-minute purge. FTS5 search over titles
    and text with highlighted snippets (`GET /search`).
  - **4.6 Settings.** Per-conversation model, effort and instructions; presets; global custom
    instructions (Settings → Chat). Instructions stack as custom, then project (with shared file text),
    then conversation.
  - **4.7 Usage.** Per-answer usage from the run that wrote it (`messages.run_id`), and conversation
    totals in the conversation dialog.
  - **4.8 Export/import.** Markdown and versioned JSON (`flow/1`, every branch); validated import
    with new ids (Settings → Chat).
  - **4.9 Shortcuts.** Built in 3.3; Esc also cancels an edit.
  - **4.10 Chat web tools.** `web_search` and `fetch_page` in chat when a search profile is selected,
    under the same approval.
  - **4.11 Canvas.** Open a code block or an answer as an editable artifact. Each save keeps a version
    (30 kept), compared side by side with `@codemirror/merge`; copy and download.
  - **4.12 Projects.** Create, edit instructions, share files, list and start conversations.
  - **Packages** (exact-pinned):
    - Phase 4: katex, remark-math, rehype-katex, mermaid.
    - Batch-installed for Phases 5–6: @codemirror/merge, @xterm/xterm and its fit addon, sigma, graphology,
      the ForceAtlas2 layout, @dagrejs/dagre.
    - A `katex` override removes the nested vulnerable copies; `npm audit` reports 0 vulnerabilities.
  - **Checks run:**
    - Static and contract checks: Ruff, format, strict mypy (146), TypeScript, ESLint, Prettier, contracts,
      secret scan.
    - Backend 1,202 passed with 4 existing skips, including 17 new store tests (branches, search,
      undoable delete, projects, export/import, back-fill, sniffing).
    - Frontend 499 tests pass.
    - Build: entry 71 KiB, largest lazy chunk 622.6 KiB.
  - **Deferred to Phase 9:**
    - Live checks: e2e edit/branch/reload, a vision model, PDF on Anthropic fixtures.
    - Visual checks: a Mermaid render in Electron and screenshots.

- **Phase 3 app shell, design system, UI sweep (2026-10-06), tasks 3.1–3.7:**
  - **3.1 Navigation.** A Home/Chat/Research/Code `ModeSwitcher` appears in the hub, the mode homes, the sidebar
    and the top bar. `lib/modeMemory` remembers each mode's last conversation and each conversation's scroll
    position, and deleting a conversation forgets both. "Workspaces" is no longer used as a name for the
    modes (B-040).
  - **3.2 Settings.** Settings autosave after a 600 ms debounce and flush on unmount. Edits made during an
    in-flight save are kept. A live Saved/Saving/Error status offers retry. Below 820 px a section picker
    replaces the clipped nav row (B-037).
  - **3.3 Keyboard.** An app-level shortcut layer handles routes outside the workbench: Mod+K, Mod+N and a
    Mod+/ reference dialog. In the workbench, Ctrl+N works while typing (B-012), Esc stops a run,
    Ctrl+Shift+C copies the last answer, and ↑ in an empty composer recalls the last prompt. The palette has
    a "Go to" group (modes, settings sections), and its Ctrl+N hint follows the current mode (B-047).
  - **3.4 Tokens.** Every component stylesheet uses the z-index scale and colour/shadow tokens.
    `design-values.test.ts` rejects numeric z-index values and hex literals.
  - **3.5 / 3.6 Shared components and async states.** Button/IconButton; Skeleton, EmptyState and
    ErrorState; a client toast API with action buttons (errors stay until dismissed). The session list uses
    them for its loading, empty and error states.
  - **3.7 Sweep:**
    - One `Intl` time helper (`lib/time`) and pluralisation.
    - The compact theme toggle cycles light/dark/system (B-027).
    - React Query is removed.
    - One shared `/runs` poller (`store/runs`) that slows down when idle and stops while the window is hidden.
    - Retries collapse into one card with a friendly title and hint (B-045).
    - The narrow artifact sheet has Back/Stop.
    - B-036 and B-039 layout fixes at 360 px.
    - A search profile records its health from real use (`search/observed.py`, written only on change), and
      card descriptions wrap (B-046).
  - **Checks run:**
    - Static and contract checks: Ruff, format, strict mypy (140), TypeScript, ESLint, Prettier and the secret
      scan pass.
    - Test suites: frontend 498/498 and backend 1,185 with 4 existing skips, after 5 backend tests and 3
      frontend tests were brought in line with the 2.7–2.9 behaviour (context event, remembered approvals,
      v10/v11 migrations, count_tokens, `estimated` usage).
  - **Deferred:** 3.8, the screenshot re-run and before/after comparison, moves to Phase 9.

- **2.9 usage and cost ledger (2026-10-06):** content-free per-call ledger (`model_calls`, transcript
  schema v11 behind the migration backup), Decimal pricing from the dated Anthropic table, OpenRouter catalog
  metadata, local providers at $0 and per-model user overrides (Settings → Agent → Custom pricing). Every
  provider call — conversation and compaction, completed/failed/cancelled — is recorded with measured or
  estimated tokens; `usage_cumulative` events stream run totals; REST run/session/message usage reports;
  composer run total and Task Center usage details. **Deferred verification:** multi-round summation,
  estimate fallback, cache-token pricing, cancellation accounting, override precedence, reload totals.
  Lightweight checks pass: Ruff, format, strict mypy (139 modules), TypeScript, ESLint, Prettier, contracts.

- **2.8 context management (2026-10-05):** Offline checksum-verified o200k encoding, MIT notice,
  exact-pinned tiktoken/regex and source/frozen package data; bounded native Anthropic counting,
  per-model usage-calibrated UTF-8 fallback, system/tool/output-reserve budgeting and honest empty-usage
  fallback. Compaction at approximately 80% supports complete earlier turns and old observations within
  one long tool turn. A selectable configured summary provider generates bounded 512-token summaries;
  failures retain a clearly labeled extract. Durable summaries are expanded in the transcript after reload;
  the composer shows context and answer reserve. Separate summary clients are closed with the run owner.
  **Deferred verification:** multilingual counting/offline/frozen assets, empty-usage regression, both
  compaction paths, tool pairing and signed reasoning, Stop, provider failure fallback, cheap-model limits,
  summary persistence/reload, composer meter, and per-call accounting integration under 2.9.
  Lightweight checks pass: strict Windows/Linux mypy (138 modules), Ruff, TypeScript, targeted ESLint,
  regenerated contracts, tokenizer checksum, spec/script syntax, secret scan and whitespace. No
  feature, browser or package tests were run under the revised strategy.

- **2.7 tool runtime (2026-10-05):** Global/workspace/session tool overrides, Permissions tables,
  exact-command session grants, automatic approval expiry, dispatch timeouts that exclude approval
  waiting, durable bounded redacted output and authenticated retrieval, trace output viewer,
  2,000-line/200 KiB reads and duration/decision/actor audit fields. External turn cancellation
  reaps owned tool tasks. Existing settings/session JSON stores carry the additional fields;
  no new SQL migration is needed. Runtime grants expire on runtime closure and do not survive restart.
  Output bounds: 2 MiB/call, 20 MiB/run, 256 MiB/store, configurable default seven-day retention;
  history-disabled runs retain no output. Provider call IDs are hashed into safe file names.
- **Deferred 2.7 verification:** Every approval/policy/timeout decision, denied-tool nonexecution,
  remembered grant scope/expiry, command secondary restrictions, streamed full-output redaction,
  size/retention/privacy bounds, REST output retrieval, reload/replay, Permissions UI and native flow.
  Existing fixtures expecting old output bounds/protocol fields need review in the final test phase.
- **Remaining implementation order:** 2.8 context, 2.9 accounting; all Phase 3 shell tasks;
  Phase 4 Chat; Phase 5 Code (checkpoints before automatic verification); Phase 6 graph spike/engine/UI;
  Phase 7 baseline/evidence/orchestration; Phase 8 hardening/release preparation; Phase 9 consolidated
  acceptance and final evidence report. Acceptance criteria remain in remaining_work.md.

- Plan approved and saved to PLAN.md; all 81 task IDs and acceptance criteria retained.
- [x] 1.0 security patch: verified 2026-10-03. Electron 43.7.7 (manifest/lock/builder), pypdf 6.19.0,
  urllib3 2.8.0, Tailwind + Vite plugin 4.3.3; compatible patched npm overrides. Both npm audits and
  isolated pip-audit 2.10.1 report no known vulnerabilities. Dev/Ubuntu locks inherit the runtime pins.
  Frontend 463 tests, backend security baseline 796/4 existing skips, types/build/contracts/Ruff/compile/
  pip check/secret scan/LF gate pass. Entry 127.9 KiB, largest lazy 622.6 KiB. Electron e2e passes.
  Windows NSIS + portable build, seven fuses, artifact checksums and both boot smoke tests pass.
  Screenshot audit: 272 screens, zero recorded problems after a targeted 360-dark rerun; the initial
  pass overlapped packaging's frontend rebuild. Artifacts: qa-artifacts/security-tailwind4/.
  Note: the targeted rerun used the harness default label, refreshing before/360-dark; its corrected
  captures/report were copied to security-tailwind4/360-dark. Other original baseline groups remain.
- [x] 1.1 install path: three setup-helper regressions and PowerShell syntax pass. Fresh local clone plus
  candidate setup/dev/README files installed from scratch under `.test-runtime/README install with spaces`.
  setup.ps1 completed; first launch rebuilt a deliberately missing renderer and passed authenticated boot.
  The Electron onboarding/chat/diagnostics/shutdown acceptance passed (31.1 s). Linux script supplied;
  native Linux installation remains unverified. Full gate: backend 805/4 existing skips, frontend 463,
  config types/build/contracts/Ruff/compile/pip/secret checks pass. Phase 9 will repeat on the final commit.
- [x] 1.10 migration backups: nine new recovery tests pass; full backend **805 passed / 4 existing skips**.
  Transcript v7 baseline now upgrades transactionally to v8 (migration ledger only), preserving IDs/content;
  older schemas retain their repair path. Both stores back up pending upgrades through SQLite's backup API,
  retain five copies per database, refuse future versions before writes and fail closed if backup creation fails.
  New/reopened current databases create no redundant backup. Settings DDL no longer implicitly commits.
  Frontend 463 tests, types/build/contracts and Ruff/compile/pip/secret/LF checks pass.
- [x] 1.2 strict typing: mypy 2.4.0 + Pydantic plugin passes all 121 app modules for both Windows
  and Linux type paths; strict Vite/Vitest config checks join tsc/build. All four application type ignores
  removed. Typed provider/tool/persistence interfaces, subprocess kwargs and platform guards replace implicit
  assumptions. Two regressions first failed on old behavior, then passed: Future-returning checkpoint callbacks
  and whole-second remote-vector timeouts. Full backend **807 passed / 4 existing skips**; frontend 463,
  types/build/contracts/Ruff/compile/pip/secret checks pass. Optional keyring is the sole missing-stub exception.
- Approved addition: migrate Tailwind 3 to 4 to remove its unpatched build-chain advisory.
- Verified preimplementation baseline: backend 796 passed / 4 existing Windows privilege skips;
  frontend 463 passed; typecheck/build/contracts/Electron smoke passed. Five audit reproductions confirm bugs.
- No paid calls made; OpenRouter spend **US$0 / US$5**.

Local task commits: 1.0 **7911758**, 1.10 **65fc73c**, 1.1 **2e95958**.
Task 1.2: **e0d90a7**. Its updated Python dev-lock audit reports no known vulnerabilities.
Task 1.3: **38b9bb1**; all seven hooks ran successfully during the commit.
Task 1.5: **f023098**; all seven hooks passed. No push or tag.
Task 1.6: **be1ecf3**; all seven hooks passed. No push or tag.
Task 1.7: **42d39f4**; all seven hooks passed. No push or tag.
Task 1.8: **a6877f9**; all seven hooks passed. No push or tag.
Task 1.9: **54cae2e**; all seven hooks passed. No push or tag.
Task 2.1: **2338bc5**; all seven hooks passed. No push or tag.
Task 2.5: **111a8f1**; all seven hooks passed. No push or tag.
Task 2.2: **568db25**; all seven hooks passed. No push or tag.
Task 2.3 local implementation: **a083235**; all seven hooks passed. Live prerequisite pending.
Task 2.4: **df13753**; all seven hooks passed. No push or tag.
Task 2.6: **92525ee**; all seven hooks passed. No push or tag.
Task 2.7 implementation: **0cf6697**; all seven local hooks passed. Behavioral tests deferred.

Task 1.4 locally achievable implementation verified (live OpenRouter capture still pending):

- Local implementation commit: **1524314**; all seven commit hooks passed.
- Versioned, bounded, atomic record/replay exported through mock_client; request bodies and
  transport credentials are omitted, with structured/exact/split-chunk redaction. Unknown usage,
  reasoning, retry events, provider failures, interruption and tool pairing survive replay.
- Ten new regression tests pass, including all ten committed fixtures with network connections denied.
  Five are real Ollama qwen3.5:2b captures (plain, reasoning, Code, Research, missing-model failure);
  five are clearly labeled synthetic OpenRouter adapter fixtures. Research's live model uses the
  existing canned corpus and keeps its Limited sources label; live search is not claimed.
- Full backend **819 passed / 4 existing Windows privilege skips**; frontend **463 passed** with
  two bounded coverage workers. Initial coverage: backend lines/statements **81.20%**, branches
  **67.51%** (combined **78.10%**); frontend lines **64.58%**, branches **55.15%**.
  Reports: qa-artifacts/coverage/. Full typing/lint/format/build/contracts/compile/pip checks and
  frontend/desktop/Python dev-lock dependency audits pass.
  Real Electron onboarding/chat/diagnostics/shutdown passes (24.5 s); secret scan passes (471 files).
- Early coverage overlapped CPU inference and timed out; rerunning separately with bounded workers
  passed at the original test timeouts. A failed Research capture is not counted; the final canned-source
  capture completes its tool loop. The explicitly started local test daemon was stopped after capture.
- No configured provider profile exists in this checkout's settings database. Live OpenRouter captures
  remain unavailable and unpassed; no credentials were printed or paid calls made (US$0 / US$5).

- [x] Task 1.3: mechanical formatting is committed separately as **8ad9aaf**.
Python/JavaScript lint, format, strict Windows/Linux typing, frontend **463 tests**, build and
generated contracts pass. Entry 128.1 KiB; largest lazy chunk 622.6 KiB. Cold-import regressions
first exposed an operation/settings cycle, fixed by a dependency-free shared UTC clock.
Full backend **809 passed / 4 existing Windows privilege skips**; real Electron flow passed (25.7 s).
Both npm audits and Python dev-lock audit report no known vulnerabilities; the local editable app
has no PyPI advisory entry and remains outside pip-audit's package lookup. Local hooks are installed;
all seven hooks pass on the settled tree. CONTRIBUTING.md documents their use. The task commit
runs the hooks again; lint compatibility probes also pass from the npm workspace command.

## Current todo checklist

**15 of 81 implementation tasks locally complete; 66 tasks pending.** Discovery and the
approved plan are complete and are separate from these 81 implementation tasks.

- [x] 1.0 Dependency security patches and Tailwind 4 migration.
- [x] 1.1 Reproducible setup and first-start frontend build.
- [x] 1.2 Strict Python and TypeScript checks.
- [x] 1.10 Backed-up, ordered SQLite migrations.
- [x] 1.3 Linting, formatting and pre-commit checks.
- [ ] 1.4 Deterministic provider fixtures and test harness completion — local record/replay
  and coverage verified; live OpenRouter capture remains unavailable.
- [x] 1.5 CI definitions and local Windows validation — YAML, Bash/PowerShell
  syntax and five desktop helper regressions pass. Source coverage gate and isolated
  Python 3.14.6 release gate pass (backend 819/4 existing skips; frontend 463).
  Chat/Code browser acceptance passes (14.6 s); separate Electron lifecycle passes (23.7 s).
  Three npm audits, Python lock audit and dependency trees pass. Windows NSIS and portable
  rebuild, metadata, checksums, seven fuses and both packaged boot smoke tests pass.
  PowerShell failure probe confirms immediate failure; Node minimum-version regressions
  first failed on the old guard, then passed. Full actionlint 1.7.12 validation passes.
  Hosted CI execution/uploads/attestations and native Linux checks remain unverified
  prerequisites; neither Linux nor public distribution is marked passed. Version stays 2.1.3.
- [x] 1.6 Validated configuration and honest unconfigured-provider state.
  Frozen Pydantic model and all environment consumers integrated; 42 new Python and
  three native regressions pass. Invalid startup settings name the variable and fix
  without exposing its input. Existing headless tests opt into explicit scripted clients.
  Full gate: backend 861/4 existing privilege skips, frontend 463, eight native helper
  tests, lint/format/types/build/contracts/secret checks and two browser scenarios (18.5 s).
  Real Electron onboarding/chat/diagnostics/shutdown passes (26.5 s). Its authenticated
  transport probe checks upgrade independently of model setup so Settings stays reachable.
- [x] 1.7 Secret redaction in existing surfaces — 15 new backend regressions and
  five native regressions pass. Backend records/tracebacks, credential values,
  REST details/headers, WS failures and native split-chunk stderr are protected.
  Health/operation/document/graph errors are redacted; legacy audit exports
  re-redact on read. Oversized native/vLLM log lines are discarded while pipes drain.
  Final backend 876/4 existing skips; frontend 463, 13 native helper tests,
  lint/format/Windows/Linux types/build/contracts/secrets and browser acceptance pass.
  Real Electron onboarding/chat/diagnostics/shutdown passes (27.4 s).
  The ZIP/native save surface was not implemented at this checkpoint; its subsequent
  redaction verification is recorded under task 1.9 below.
- [x] 1.8 Consistent typed errors, security headers and renderer recovery.
  Canonical REST code/message/hint/request_id retains legacy detail fields; the typed
  registry is generated into the frontend contract. Every HTTP response is protected.
  Provider codes survive completion/agent/wire conversion; startup wire errors have hints.
  Panels recover independently; lazy imports retry once, then offer reload. Global errors
  notify and report bounded metadata, excluding private messages/stacks/URLs/state.
  Silent exception bodies are gone; narrow storage/subprocess failures are logged and
  arbitrary plugin cleanup remains observable without masking primary failures/cancellation.
  Ten new backend regressions pass; backend **886 passed / 4 existing privilege skips**.
  Frontend **470 tests**, strict Windows/Linux types, lint/format/build/contracts/secrets,
  13 native helpers and both browser persistence scenarios (20.0 s) pass. Real Electron
  onboarding/chat/diagnostics/shutdown passes (24.8 s). Entry 156.7 KiB, largest lazy 622.6 KiB.
  Acceptance caught a pathname-key remount on draft-to-session navigation: fixed with
  a stable mode key and a dedicated lifecycle regression before successful reruns.
  An early overlapping Electron attempt also collided with browser ports/artifact output;
  final acceptance runs were sequential. The known Proactor reset remains task 1.9.
- [x] 1.9 Structured logs and diagnostics export.
  JSON formatter and 10 MiB/five-backup rotation route backend/Uvicorn logs with
  request/run/session context. Only the known Proactor callback/WinError 10054 is
  filtered; unrelated exceptions still reach the previous/default loop handler.
  ZIP contains versions, public settings, stored health, recent run metadata and
  bounded, re-redacted logs; excludes databases/transcripts/run snapshots/tool output.
  Structured log JSON remains parseable after redaction. Explicit native log location
  preserves existing userData/data and desktop.log layout and rejects other paths.
  Native save accepts no renderer URL/path/bytes, rejects redirects/oversized streams
  and writes only a dialog-selected destination. Cancellation downloads/writes nothing.
  Eight backend, five native and two frontend regressions pass. Final backend **894
  passed / 4 existing skips**; frontend **472 tests**, 18 native helpers, full source
  gate/types/build/contracts/secrets and both browser scenarios (18.1 s) pass.
  Real Electron export/onboarding/chat/shutdown passes (24.2 s), with zero recorded
  application console problems. Its ZIP contains six entries and 70 valid JSON log
  records (62 request-correlated; one run/session-correlated), and omits the planted key.
  Source acceptance is verified; final frozen packages remain task 8.4.
- [x] 2.1 Provider interface v2 — implemented and locally verified.
  Typed parts and controls, bounded error metadata, optional cache counts and
  backed-up schema v9 preserve old IDs/text and multipart content. Existing
  signed reasoning continuation remains separate from display text. Provider
  serializers reject unresolved paths; attachment resolution/UI remain 4.4.
  42 new backend cases and one frontend cache-decoding case; the earlier full
  run caught downgraded/corrupt-stamp migration repair, now fixed and covered
  with existing multipart rows. Focused memory/provider suite: 89 passed.
  Final gate: **936 backend tests / 4 existing skips**, **473 frontend tests**,
  18 native helpers, strict Windows/Linux types on 128 modules, lint/format/build/
  contracts/secrets and both browser persistence scenarios (20.5 s) pass.
  Entry 156.8 KiB; largest lazy chunk 622.6 KiB. Cache write metadata follows
  OpenRouter's documented nested field, and replay retains typed error attributes.
  An interrupted earlier gate supplied no final result; the first complete gate
  caught duplicate-column repair, corrected before the settled successful run.
  Verification logs: qa-artifacts/provider-contract-v2/verification-final.log.
- [x] 2.5 Shared retry policy — implemented and locally verified.
  One policy serves Ollama, OpenRouter and generic OpenAI/vLLM streams. Full
  jitter, exact retry statuses, capped seconds/date/millisecond headers and
  permanent typed-error guards are covered. Cancellation propagates and explicit
  partial-stream closure now releases the HTTP response immediately.
  124 new regression cases and the 230-case focused provider suite pass. Full gate:
  **1,060 backend tests / 4 existing skips**, **473 frontend tests**, 18 native helpers,
  strict Windows/Linux types on 129 modules, lint/format/build/contracts/secrets and
  both browser scenarios (21.5 s) pass. Durable evidence:
  qa-artifacts/shared-provider-retry/verification.log. Retry-card UI remains 3.7.
  Next: 2.2/2.3 adapters, then 2.4 capabilities.
- [x] 2.2 Anthropic adapter — implemented and locally verified.
  Native Messages SSE, signed/redacted thinking within tool loops, image/PDF inputs,
  cache usage, prompt breakpoints, model pagination and token counting are implemented.
  Active provider kind, credential references, headless selection, Settings and onboarding
  model discovery are wired. 39 native fixture cases cover a real agent tool loop,
  cancellation/explicit close, duplicates and total pagination bounds; five config/selection
  cases and four frontend cases extend integration coverage. Full gate: **1,104 backend
  tests / 4 existing skips**, **477 frontend tests**, 18 native helpers, Windows/Linux types
  on 133 modules, lint/format/build/contracts/secrets and browser acceptance (21.4 s) pass.
  Real Electron onboarding/chat/diagnostics/shutdown passes (24.7 s); problems=[] and the
  four-provider onboarding capture was visually checked. Entry 156.8 KiB, largest lazy
  622.6 KiB. A missing configuration-remediation hint caught by the full gate was corrected
  with a failing UI regression before acceptance. Durable evidence:
  qa-artifacts/anthropic-adapter/verification.log and electron-verification.log.
  No live Anthropic call/key; capability persistence/UI gating retains task 2.4.
- [ ] 2.3 Generic OpenAI-compatible provider — locally verified; live prerequisite pending.
  Optional keys, custom HTTPS/local-private HTTP endpoints, canonical URL validation
  before credential writes, model discovery and official OpenAI completion limits
  reuse the existing adapter. Archived profiles remain archived and cannot build a client.
  38 new backend cases; focused safety/retry/runtime group 177 passed. Frontend custom
  onboarding regression passes. Full gate: 1,142 backend tests / four existing skips,
  478 frontend tests, 18 native helpers, Windows/Linux types, lint/format/build/contracts,
  secret scan and browser acceptance (24.7 s) pass. Actual Electron acceptance passes
  (31.4 s), with zero recorded application console problems. Evidence:
  qa-artifacts/generic-provider/verification.log and electron-verification.log.
  The live OpenRouter prerequisite remains unavailable at US$0 spent. Completed task
      live prerequisite remains pending; no paid calls were made.
- [x] 2.4 Model capabilities — implemented and source/browser verified (2026-10-04).
      Settings schema v11 backs up upgrades, preserves profiles and stores bounded metadata
      by provider/endpoint/model. Discovered context/output limits and safe pricing are saved;
      stale discovery cannot overwrite a newer endpoint. Anthropic capability details,
      OpenRouter per-model reasoning metadata and Ollama thinking.values drive controls.
      Generic/vLLM flags remain user-set; unknown remains unknown. Saved reasoning defaults
      reach adapters; known unsupported inputs/efforts fail before network access.
      Focused gate: 260 backend and 18 frontend tests pass. Final repository gate: 1,163 backend
      tests / four existing Windows privilege skips, 481 frontend tests, 18 native helpers,
      Windows/Linux typing (136 modules), lint/format/build/contracts/secret scan and browser
      acceptance (16.6 s) pass. Entry 156.8 KiB; largest lazy chunk 622.6 KiB.
      Mandatory reasoning cannot offer disable, including manually editable metadata.
      Durable evidence: qa-artifacts/model-capabilities/verification.log.
  Separate real Electron onboarding/chat/diagnostics/shutdown passes (22.8 s), with
  zero recorded application console problems; electron-verification.log and electron/report.json.
- [x] 2.6 Streaming reliability — implemented and fully locally verified (2026-10-04).
  Seven regressions first confirmed partial-text loss, false completed/success outcomes,
  missing persistence metadata and leaked cancellation reads. Backed-up transcript v10
  preserves old IDs and stores incomplete/error metadata. Stop, provider failure, truncated
  streams, unexpected exceptions and generator close retain displayed text as future context.
  Typed provider categories survive retry and produce specific failed run codes. Degraded
  memory/search notices remain nonfatal; failed Research cannot deliver a completed report.
  Completed Markdown blocks are memoized, live-fence highlighting is debounced, and the
  conversation shell subscribes to IDs. Multi-paragraph list preservation is regression-tested.
  Focused backend group: 175 passed. Corrected B-009/B-010 acceptance and a provider-reported
  synthetic 20k-token frame measurement are now included in the shared browser gate.
  Final gate: 1,179 backend tests / four existing Windows privilege skips, 488 frontend
  tests, 18 native helpers, Windows/Linux typing (136 modules), lint/format/contracts/
  build/secret checks and five browser scenarios (38.9 s) pass. Separate actual Electron
  onboarding/chat/diagnostics/shutdown passes (23.0 s), with zero application console problems.
  Final measured 20k-token fixture: 467 frames / 11.89 s, average 39.3 FPS, p95 33.4 ms,
  p99 50 ms, maximum 233.3 ms across startup through completion; p95 gate is below 50 ms.
  The earlier isolated run measured 59.2 FPS/p95 16.8 ms; timing varies across runs.
  Benchmark setup needed both agent/provider output budgets and complete settings preservation;
  failed setup runs are not counted as passed. Production output limits remain enforced.
  Entry 157.2 KiB; largest lazy chunk 622.6 KiB. Evidence: qa-artifacts/streaming-reliability/
  verification.log, frame-rate.json and electron-verification.log. No paid calls.
- [x] Phase 2 (2.7–2.9): streaming outcomes, tools, context and usage accounting; verified in Phase 9.
- [x] Phase 3 (3.1–3.8): navigation, settings autosave, shortcuts, accessible controls and responsive UI;
      verified in Phase 9.
- [x] Phase 4 (4.1–4.12): branches, Markdown, reasoning, attachments, search, presets, exports, Canvas and
      Projects; verified in Phase 9.
- [x] Phase 5 (5.1–5.12): workspace confinement, permissions, tools, PTYs, checkpoints, review and resumable
      work; verified in Phase 9.
- [x] Phase 6 (6.0–6.7): implemented 2026-10-09; verified in Phase 9.
- [x] Phase 7 (7.1–7.10): implemented 2026-10-10; verified in Phase 9 (eval and live runs on Ollama).
- [x] Phase 8 (8.1–8.5): implemented 2026-10-10; verified in Phase 9.
- [x] Phase 9 (9.1–9.6): verified 2026-10-11 (see ledger and docs/FINAL_REPORT.md).

Two items stay open because they need OpenRouter credit (the account has none): live recordings for 1.4
and the live check for 2.3. Both are listed in docs/FINAL_REPORT.md section 4.

Resolved follow-ups: the Windows Proactor connection-reset traceback on teardown is B-030 (fixed in
task 1.9, filtered narrowly in `logging_setup.py`); PyInstaller's optional `tzdata` import is collected by
its hook (`backend/flow-server.spec`).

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

Phase 0 is complete. The owner approved the plan and authorized Phase 1 on 2026-10-03.

## Hand-off

The remaining work (Phases 1–9, 81 tasks) is written up for execution in [remaining_work.md](remaining_work.md):
open decisions with safe defaults, rules, commands, environment gotchas, every task with acceptance criteria,
and the defect register.

## Coding agent (2026-11-01 to 2026-11-05)

From the design "CODE_CHAT Harness Engine", on the owner's fast track. Measured against the
baseline in [docs/evals/](docs/evals/), and decided in ADR-045 to ADR-054.

- [x] Measure first: 10 tasks with hidden tests, a bare-loop baseline, the first real numbers.
- [x] Shell and environment, time limits, protected paths, a command parser, one run per folder.
- [x] Ask and Plan modes, Always allow, reject with a message, rewind of code and conversation.
- [x] Forgiving edits, output limits, stuck detection, checks from the nearest project, old
      failures labelled, a report from the real diff, typing while it works, background commands.
- [x] Prompt cache fixes and a smaller prompt.
- [x] Custom slash commands, one-line tool rows, the report card, the sandbox badge.
- [x] The on/off comparison of verification and the repository map, and
      [its report](docs/evals/2026-11-05-coding-comparison.md): the map is off by default, and
      verification stays (ADR-054).
- [x] Release checks on the final code, `34b98c5`: every gate, both browser suites, the packages
      and the real-model run (README, "Status of the last full run"). They found B-181 – B-183.

Kept for later, on the owner's call: a notice on leaving the plan, the tool-call ladder, budget
presets, model profiles and calibration, replay of past runs, JSONL export, a crash resume
screen, a 30-task suite, Go and Rust tasks, the AppContainer trial, bubblewrap, other backends,
MCP, an explore helper, remembering a fact as a diff, and the design's three-model acceptance test.

## Next

The overhaul is complete. What remains needs the owner:

- choose a LICENSE (B-029);
- agree the version bump (3.0.0 proposed) before a release;
- provide a code-signing certificate (`CSC_LINK`, `CSC_KEY_PASSWORD`) for signed installers;
- add OpenRouter credit and rerun `scripts/live-acceptance.py` with a strong model (the Ollama run
  proves the flows; a 2B model cannot show their quality);
- push, when wanted, so the GitHub Actions workflows run on hosted runners.

## Decisions

Full records in [docs/DECISIONS.md](docs/DECISIONS.md):

- ADR-001 desktop only — accepted
- ADR-002 keep CodeMirror 6 — accepted
- ADR-003 hybrid graph engine — superseded by ADR-029
- ADR-029 own tree-sitter code graph index — implemented (Phase 6)
- ADR-030 orchestrated, verified research pipeline — implemented (Phase 7)
- ADR-032 code map: what connects, and why — implemented (2026-10-17)
- ADR-033 repository map in the coding agent's instructions — implemented (2026-10-17)
- ADR-034 research source rules and the user's own sources — implemented (2026-10-18)
- ADR-004 Sigma.js + graphology renderer — accepted (dagre default)
- ADR-005 should-haves in scope (chat web tools, canvas, projects; MCP deferred) — accepted
- ADR-006 live verification on Ollama + OpenRouter, fixtures for the rest — accepted
- ADR-007 Anthropic model defaults — _proposed_
- ADR-008 version control during the overhaul — accepted
- ADR-009 e2e harness — accepted

## Blockers

No implementation approval blocker. Public distribution needs an owner-selected license and signing
certificate. Linux packaging and hosted CI require their respective environments; no push is authorized.
