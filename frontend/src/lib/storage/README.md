# frontend/src/lib/storage

| File                      | What it does                                                                                          |
| ------------------------- | ----------------------------------------------------------------------------------------------------- |
| `migrateLegacyStorage.ts` | Moves saved preferences from the keys of earlier names (`code-chat:`, `orion:`, `friday:`) to `flow:` |

It runs once, before the window is drawn (`../../main.tsx`).

Tests: `npm --prefix frontend test -- src/lib/storage/`

[Up: frontend/src/lib](../README.md)
