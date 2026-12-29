# End-to-end tests

Playwright drives the real built app, served by the real backend, against a scripted model
(`fakes/fake_llm.py`) and a stand-in search service (`fakes/fake_search.py`). Nothing reaches a paid
provider. The one exception to working offline is the research flow, which fetches `https://example.com`
through the app's own SSRF-checked fetcher.

| Path                                | What it is                                                             |
| ----------------------------------- | ---------------------------------------------------------------------- |
| [`specs/`](specs/README.md)         | The tests                                                              |
| [`support/`](support/README.md)     | Helpers the tests share                                                |
| [`fakes/`](fakes/README.md)         | The scripted model and the stand-in search service                     |
| [`fixtures/`](fixtures/README.md)   | The small project the Code tests open                                  |
| [`scripts/`](scripts/README.md)     | Runs the main flows against a development build                        |
| `playwright.config.ts`              | The servers each run starts, and the `browser` and `electron` projects |
| `tsconfig.json`                     | TypeScript settings for this folder                                    |
| `package.json`, `package-lock.json` | The npm scripts, and exact versions                                    |

## Run

Set up the checkout first (`scripts/setup.ps1` or `scripts/setup.sh`); the tests use `backend/.venv` and
`frontend/dist`. Then, from the repository root:

```powershell
npm --prefix frontend run build                       # after each change to the frontend
npm --prefix e2e test                                 # everything
npm --prefix e2e test -- --project=browser            # without the desktop app
npm --prefix e2e test -- --project=browser specs/steering.spec.ts
npm --prefix e2e run test:dev                         # the main flows on a development build
```

The browser tests need a browser. Either install Playwright's own Chromium once:

```powershell
cd e2e
npx playwright install chromium
```

or use one that is installed, and download nothing: set `E2E_BROWSER_CHANNEL` to `chrome` or `msedge`.

The `electron` project starts the desktop app from the checkout and runs on Windows only.

Each run starts three servers on loopback ports 8930 to 8932, and gives the backend a new data folder and a
copy of `fixtures/workspace` under `.runs/`. A run fails if the backend logged an error, even when every test
passed.

## Screenshot and console audit

```powershell
npm --prefix e2e run audit:screens
```

This saves a picture of every screen at 360, 768, 1280 and 1920 px, light and dark, to
`qa-artifacts/<label>/<width>-<scheme>/`, with a `report.json` in each folder that lists the console errors, page
errors and failed requests of each screen. Each size is a test of its own, so one failure does not cost the
others.

## Variables

| Variable              | What it does                                                                                          |
| --------------------- | ----------------------------------------------------------------------------------------------------- |
| `E2E_BROWSER_CHANNEL` | `chrome` or `msedge`: use an installed browser instead of Playwright's Chromium                       |
| `E2E_BACKEND_PYTHON`  | The Python that runs the backend and the fakes, instead of `backend/.venv`                            |
| `E2E_PORT_BASE`       | The first of the three ports (default 8930), to run parts of the suite side by side                   |
| `E2E_FRONTEND_DIR`    | Another frontend build to serve, instead of `frontend/dist`                                           |
| `E2E_DESKTOP_DIR`     | Another checkout's `desktop` folder for the `electron` project                                        |
| `AUDIT_LABEL`         | The folder name for screenshots under `qa-artifacts/` (default `before`), to keep passes side by side |
| `LAYOUT_SHOTS`        | A folder where the layout tests also save pictures                                                    |

## Rules

- Each spec makes the data it needs and does not depend on another.
- Loopback ports, data and workspace come from `support/` and the config; never use the port or the data of a
  running Flow.

[Up: the repository](../README.md) · [Contributing: hardening suites](../CONTRIBUTING.md#hardening-suites)
