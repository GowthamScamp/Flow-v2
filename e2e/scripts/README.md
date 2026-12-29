# e2e/scripts

| Script         | What it does                                                                                        |
| -------------- | --------------------------------------------------------------------------------------------------- |
| `test-dev.mjs` | Builds the frontend in development mode into `frontend/dist-dev` and runs the main-flow specs on it |

```powershell
npm --prefix e2e run test:dev
```

React reports missing keys and leaked effects only in a development build. `scripts/verify.py --browser` runs
this too. Arguments after `--` go to Playwright.

[Up: e2e](../README.md)
