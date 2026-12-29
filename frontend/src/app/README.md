# frontend/src/app

The application frame.

| File                | What it does                                                            |
| ------------------- | ----------------------------------------------------------------------- |
| `AppProviders.tsx`  | Application-wide providers                                              |
| `navigation.tsx`    | A small router for Flow's routes, and an in-memory one for tests        |
| `ErrorBoundary.tsx` | The last-resort boundary when rendering fails                           |
| `recovery.ts`       | Retries a lazy chunk that failed to load, and reports renderer failures |

Tests: `npm --prefix frontend test -- src/app/`

[Up: frontend/src](../README.md)
