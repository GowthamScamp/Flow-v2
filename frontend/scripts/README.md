# frontend/scripts

Build checks and the API type generator, called by the npm scripts of `../package.json`.

| Script                     | What it does                                                                |
| -------------------------- | --------------------------------------------------------------------------- |
| `generate-api.mjs`         | Generates `src/api/generated.ts` from FastAPI's OpenAPI schema, in process  |
| `check-bundle-size.mjs`    | Fails the build if the entry chunk passes 500 KiB or any lazy chunk 700 KiB |
| `check-lint-toolchain.mjs` | Checks that wrapped ESLint plugins still catch known defects                |

```powershell
npm --prefix frontend run generate:api          # needs backend/.venv or backend/.release-venv
npm --prefix frontend run check:bundle          # after a build
npm --prefix frontend run check:lint-toolchain
```

[Up: frontend](../README.md)
