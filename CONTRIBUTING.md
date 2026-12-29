# Contributing

1. **Talk first** about anything large: open an issue, so that nobody builds what does not fit. A small fix can go
   straight to a pull request.
2. **Set up.** You need Python 3.12 or newer and Node 22.13+ (22.x) or 24+. Run `./scripts/setup.ps1` on Windows or
   `bash scripts/setup.sh` on Linux; it installs the pinned development environments.
3. **Work on a branch of your own**, from `main`, one concern at a time. A change in behavior comes with a test that
   failed before it.
4. **Check.** `scripts/verify.py` (below) runs what GitHub runs.
5. **Open a pull request.** GitHub checks it on Windows and Ubuntu and builds the packages, and the maintainer reviews
   it. Only the maintainer merges and tags releases.

Flow is open source under the [MIT License](LICENSE.txt). By sending a change you agree that it is your own work, or
work you may pass on, and that it is shared under the same license. Report security problems privately, as
[SECURITY.md](SECURITY.md) says, not in an issue.

## Quality checks

Install the local hooks after setup:

```powershell
backend/.venv/Scripts/python.exe -m pre_commit install
backend/.venv/Scripts/python.exe -m pre_commit run --all-files
```

On Linux, use `backend/.venv/bin/python`. The hooks resolve Python tools through
the checkout's virtual environment and JavaScript tools through the frontend's
pinned dependencies. They check Ruff lint and formatting, strict mypy, ESLint,
Prettier, secrets, whitespace and LF line endings. A failed check blocks the
commit; fix the cause before committing.

To run individual checks from the repository root:

```powershell
python scripts/run-python-check.py ruff
python scripts/run-python-check.py ruff-format
python scripts/run-python-check.py mypy
python scripts/run-python-check.py secrets
node scripts/run-js-check.mjs lint
node scripts/run-js-check.mjs format:check
```

Use `backend/.venv/Scripts/python.exe -m ruff format backend/app backend/evals
backend/scripts backend/tests backend/live_tests scripts` and `npm --prefix frontend run format`
to apply formatting. Keep mechanical formatting separate from behavior changes.

## Behavioral verification

Add a failing regression for each behavior change, then implement and verify it.
Run the repository gate, `scripts/verify.py` (below): backend and frontend
tests, type checks, the production build, generated API freshness and the
secret scan. End-to-end tests run with
`npm --prefix e2e test`; Electron coverage requires Windows.

The sequential CI gate also runs locally:

```powershell
backend/.venv/Scripts/python.exe scripts/verify.py --coverage --browser
npm --prefix e2e test -- --project=electron
backend/.venv/Scripts/python.exe scripts/audit-python.py
node scripts/audit-node.mjs
```

`scripts/audit-node.mjs` runs `npm audit` in frontend, desktop and e2e. It fails on any advisory of
moderate severity or above unless the advisory is reviewed in the script by ID, and fails on a reviewed
one too once it reaches a production dependency.

On Linux, use `backend/.venv/bin/python` and omit the Electron command. The
browser project runs Work and Code against the local scripted provider and
checks persisted answers after reload. It then walks every main flow
(`console-clean.spec.ts`) and fails on any console error or warning, first
against the production build and then against a development build:

```powershell
npm --prefix e2e run test:dev
```

`test:dev` builds the frontend with `NODE_ENV=development` into
`frontend/dist-dev` and serves that. The suite only sees the warnings React
gives in development: missing keys, invalid panel layouts, effects that misbehave
under StrictMode. The separate Electron project checks the Windows application
lifecycle. Audit reproductions and the full screenshot matrix remain separate
acceptance suites.

Release workflows prepare the isolated backend environment, then use
`scripts/verify.py --release` before packaging. CI pins Node 24.18.1 and Windows
Python 3.14.6; Linux retains its deliberate Python 3.12 target. Windows setup
accepts `-PythonExecutable` to use CI's selected interpreter rather than another
installed launcher. Python audits use a separate environment outside the app.

Validate all workflows from the repository root with `actionlint` (reviewed version
1.7.12). Actionlint and local Windows checks do not verify hosted action execution,
Linux installation or native Linux packaging. Those require their actual runners.

Generate coverage from the repository root with:

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests --cov=app --cov-config=backend/pyproject.toml --cov-report=html:qa-artifacts/coverage/backend-html --cov-report=json:qa-artifacts/coverage/backend.json --cov-report=term
npm --prefix frontend run test:coverage
```

Reports are ignored artifacts under `qa-artifacts/coverage`. Run coverage
separately from local model inference. Frontend workers are bounded to keep
jsdom and instrumentation within laptop/CI memory limits. Provider recordings
and their live/synthetic provenance are documented in
[the fixture guide](backend/tests/fixtures/llm/README.md).

Finish the frontend build before running backend or Electron integration tests:
those tests read renderer assets and their content-security-policy hashes.
Concurrent rebuilding can create inconsistent asset snapshots.

Never commit credentials, generated test data or the untracked `PROMPT.md`.
Enter provider credentials through Settings and the operating system credential
store. Preserve existing user data, schema identities and storage locations.
Record a defect and its fix in [AUDIT.md](AUDIT.md), a decision in
[docs/DECISIONS.md](docs/DECISIONS.md), and a release's changes in
[CHANGELOG.md](CHANGELOG.md).

## Hardening suites

Beyond the gate, three browser suites measure what unit tests cannot. Build the
frontend first; each starts its own backend and scripted model.

```powershell
npm --prefix e2e test -- --project=browser specs/accessibility.spec.ts
npm --prefix e2e test -- --project=browser specs/performance.spec.ts
npm --prefix e2e run audit:screens
```

- **Accessibility** runs axe (WCAG 2.0, 2.1 and 2.2, A and AA) on every
  screen in both themes and fails on any serious or critical finding. It also
  walks the shell by keyboard (visible focus, focus returned when a dialog
  closes) and checks that reduced motion turns motion off. Every finding is
  written to `qa-artifacts/accessibility/report.json`.
- **Performance** records startup, time to first token, opening a
  200-message conversation, scroll frame times and heap to
  `qa-artifacts/performance/metrics.json`. Its bounds only catch
  order-of-magnitude regressions; compare the numbers by hand.
- **Screen audit** saves screenshots of every screen at four widths, light and
  dark, with console errors, to `qa-artifacts/<AUDIT_LABEL>/`. It fails when a
  control or text is cut off at the side, by the window or by a box inside the
  app; what scrolls sideways or ends in "…" on purpose is listed or recognised in
  `e2e/support/layout.ts`.

### Live acceptance and the research eval

These use a real model, so they are run by hand, never in CI. Both copy the
app's settings into `qa-artifacts/` and read provider keys from the OS
credential store, exactly as the app does; your own conversations are never
touched.

```powershell
# OpenRouter (needs account credit; stops at --budget US$)
backend/.venv/Scripts/python.exe scripts/live-acceptance.py --strong anthropic/claude-sonnet-5.5 --cheap anthropic/claude-haiku-5.5 --budget 4
# Local Ollama, free (the app's Ollama profile and model)
backend/.venv/Scripts/python.exe scripts/live-acceptance.py --provider ollama --deep-preset standard --turn-timeout 2400
```

Set `LIVE_SEARXNG_URL` (for example `http://127.0.0.1:8888`) to research with a
local SearXNG instead of the built-in DuckDuckGo fallback. Results land in
`qa-artifacts/live/<stamp>/results.json`. A turn that runs past `--turn-timeout`
is recorded as `timed_out`. If the backend froze, its
`data/logs/stall-*.log` holds every thread's stack from the moment it stopped
responding. The research eval
(`python -m evals.research.score --profile <id> [--legacy]`, run from
`backend/` with `DATA_DIR` pointing at such a settings copy) scores answer
correctness and citation support on 15 questions.

Colours come from tokens only (`frontend/src/styles/themes.css` and
`styles.css`); a guard test rejects literal colours and z-indexes in component
CSS. When you change a text or status colour, rerun the accessibility suite:
faint text must stay at 4.5:1 on every background it sits on, including the
accent and status tints.

## Security rules

Security gate tests (`frontend/src/test/security-gate.test.ts`,
`backend/tests/test_security_gate.py`) fail the build on HTML injection sinks,
`eval`/`new Function`, unsafe deserialisation and shell-mode subprocesses.
Fix the code rather than widening the patterns. Model output and web pages are
untrusted input everywhere: render Markdown through the sanitised pipeline,
keep research workers on read-only tools, and fetch only through the SSRF guard.

## Dependencies and releases

Pin every dependency exactly and record why in the lock or the decision log
([docs/DECISIONS.md](docs/DECISIONS.md)). After changing dependencies, run the
audits above, rebuild the backend (`npm --prefix desktop run build:backend`), and
regenerate the notices, which read what the built backend really contains:

```powershell
backend/.release-venv/Scripts/python.exe scripts/generate-notices.py
```

A Windows release fails if they are out of date. A package that publishes no licence
file gets its project's text in `scripts/notices/`, listed in the script's `FROM_UPSTREAM`.

`npm --prefix desktop run dist:win` builds the installer. It runs the frozen
backend's `--self-check`, bundles a checksum-verified ripgrep and verifies the
Electron fuses. See
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#packaging-signing-and-updates) for signing and update feeds.
Keep the version unchanged until a release is agreed: `desktop/scripts/verify-release-version.mjs` lists
every place it lives.

## Commits

Conventional commits (`feat(research): …`, `fix(graph): …`), one concern per
commit, with the reason in the body. Record user-visible changes in
[CHANGELOG.md](CHANGELOG.md) and architectural decisions in
[docs/DECISIONS.md](docs/DECISIONS.md). [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
describes the module boundaries.
