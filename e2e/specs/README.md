# e2e/specs

Playwright specs, run against the real backend with a scripted model. The `browser` project runs
them in Chromium; the `electron` project runs `electron-shell.spec.ts` in the desktop app.

| Spec                            | What it checks                                                                     |
| ------------------------------- | ---------------------------------------------------------------------------------- |
| `smoke.spec.ts`                 | A small acceptance suite shared by Windows and Linux CI                            |
| `acceptance.spec.ts`            | The acceptance scenarios that need no live model                                   |
| `electron-shell.spec.ts`        | The desktop shell end to end: boot, onboarding, a chat turn, diagnostics, shutdown |
| `accessibility.spec.ts`         | Automated accessibility checks (axe)                                               |
| `console-clean.spec.ts`         | No console errors or warnings on the main flows                                    |
| `streaming-reliability.spec.ts` | Streaming regressions: stopped and interrupted answers                             |
| `layout.spec.ts`                | The sidebar reads as one column; the answer column is centred with the chat box    |
| `projects.spec.ts`              | Conversations started in a project stay in it; the top bar names the project       |
| `responsive.spec.ts`            | Every main screen at six widths and three heights, with nothing clipped            |
| `shortcuts.spec.ts`             | Every keyboard shortcut, pressed for real                                          |
| `local-model.spec.ts`           | The local model's loading, Load and Unload, and waiting states                     |
| `usage.spec.ts`                 | Usage counted in Settings, not under answers                                       |
| `performance.spec.ts`           | Measurements: first paint, streaming, long conversations                           |
| `audit-screens.spec.ts`         | Screenshots of 36 screens at four widths in both themes                            |
| `audit-repros.spec.ts`          | Regression guards for defects reproduced in AUDIT.md                               |

See [`../README.md`](../README.md) for how to run them.
