# frontend/src/api

How the renderer calls the backend's REST API.

| File                                     | What it is                                                                                                       |
| ---------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| `client.ts`                              | `api()` and the `backend` object: every request, authenticated with the launch token, with `ApiError` on failure |
| `types.ts`                               | The hand-written types the app uses                                                                              |
| `generated.ts`, `openapi.generated.json` | Generated from the backend's schema by `npm --prefix frontend run generate:api`. Do not edit                     |
| `contract.assertions.ts`                 | Compile-time checks that `types.ts` matches the generated contract                                               |
| `base64.ts`                              | Base64 for file uploads, without overflowing the call stack                                                      |

Tests: `npm --prefix frontend test -- src/api/`

[Up: frontend/src](../README.md)
