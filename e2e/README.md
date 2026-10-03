# End-to-end tests

Playwright drives the real built app, served by the real backend, against a
scripted model (`fakes/fake_llm.py`) and a stand-in search service
(`fakes/fake_search.py`). Nothing reaches a paid provider. The one exception is
the research flow, which fetches `https://example.com` through the app's own
SSRF-checked fetcher.

## Run

The root command is `npm --prefix e2e test`. Build the frontend first. This
scripted-provider harness makes no paid provider calls.

From the repository root, after README steps 1–5:

```powershell
npm --prefix frontend run build
cd e2e
npm ci
npx playwright install chromium
npx playwright test
```

Each run starts three servers on loopback ports 8930–8932 and gives the backend
a fresh data directory and a fresh copy of `fixtures/workspace` under `.runs/`.

## Screenshot and console audit

```powershell
npm run audit:screens
```

This writes a screenshot of every screen at 360, 768, 1280 and 1920 px in light
and dark to `qa-artifacts/<label>/<width>-<scheme>/`, with a `report.json` in each
folder listing every console error, page error and failed request per screen.
Each size is its own test, so one failure does not cost the others. Set
`AUDIT_LABEL` (default `before`) to keep passes side by side, for example
`AUDIT_LABEL=after-phase3`.
