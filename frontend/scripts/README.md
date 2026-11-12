# frontend/scripts

| Script                     | What it does                                                                |
| -------------------------- | --------------------------------------------------------------------------- |
| `generate-api.mjs`         | Generates `src/api/generated.ts` from FastAPI's OpenAPI schema, in process  |
| `check-bundle-size.mjs`    | Fails the build if the entry chunk passes 500 KiB or any lazy chunk 700 KiB |
| `check-lint-toolchain.mjs` | Checks that wrapped ESLint plugins still catch known defects                |
