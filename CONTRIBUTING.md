# Contributing

Run `scripts/setup.ps1` on Windows or `scripts/setup.sh` on Linux to install the
pinned development environments. Use Node 22.13+ (22.x) or 24+. Work on a local branch;
the production overhaul currently has no authorization to push or tag releases.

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

Use `backend/.venv/Scripts/python.exe -m ruff format backend/app backend/scripts
backend/tests backend/live_tests scripts` and `npm --prefix frontend run format`
to apply formatting. Keep mechanical formatting separate from behavior changes.

## Behavioral verification

Add a failing regression for each behavior change, then implement and verify it.
Run the repository gate documented in [remaining_work.md](remaining_work.md),
including backend and frontend tests, type checks, production build, generated
API freshness and the secret scan. End-to-end tests run with
`npm --prefix e2e test`; Electron coverage requires Windows.

The sequential CI gate also runs locally:

```powershell
backend/.venv/Scripts/python.exe scripts/verify.py --coverage --browser
npm --prefix e2e test -- --project=electron
backend/.venv/Scripts/python.exe scripts/audit-python.py
npm --prefix frontend audit --audit-level=moderate
npm --prefix desktop audit --audit-level=moderate
npm --prefix e2e audit --audit-level=moderate
```

On Linux, use `backend/.venv/bin/python` and omit the Electron command. The
browser project runs Chat and Code against the local scripted provider and
checks persisted answers after reload. The separate Electron project checks
the Windows application lifecycle. Audit reproductions and the full screenshot
matrix remain separate acceptance suites; several reproduce still-open defects.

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
Update [PROGRESS.md](PROGRESS.md), [AUDIT.md](AUDIT.md) and
[remaining_work.md](remaining_work.md) after each completed overhaul task.

The final contribution and release instructions will be completed in task 8.5.
