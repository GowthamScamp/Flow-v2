# frontend/src/test

Test setup, and checks that read the whole source.

| File                    | What it does                                                      |
| ----------------------- | ----------------------------------------------------------------- |
| `setup.ts`              | Vitest setup: jsdom matchers and browser stand-ins                |
| `press.ts`              | Enter and Space as a browser sends them, also held down           |
| `encoding.test.ts`      | Source files are UTF-8 without a BOM or double-encoded characters |
| `security-gate.test.ts` | Bans unsafe patterns in renderer source                           |

Tests: `npm --prefix frontend test -- src/test/`

[Up: frontend/src](../README.md)
