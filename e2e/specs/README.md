# e2e/specs

Playwright specs, run against the real backend with a scripted model. The `browser` project runs
them in Chromium; the `electron` project runs `electron-shell.spec.ts` in the desktop app.

| Spec                            | What it checks                                                                         |
| ------------------------------- | -------------------------------------------------------------------------------------- |
| `smoke.spec.ts`                 | A small acceptance suite shared by Windows and Linux CI                                |
| `acceptance.spec.ts`            | The acceptance scenarios that need no live model                                       |
| `electron-shell.spec.ts`        | The desktop shell end to end: boot, onboarding, a task, closing, diagnostics, shutdown |
| `everyday-use.spec.ts`          | A long history, a removed model, several tasks at once, and work that must not be lost |
| `reopening.spec.ts`             | Reopening a session with a failed step, and a task cut off in the middle of an answer  |
| `steering.spec.ts`              | Steering a run while it works, and the queue of follow-up messages                     |
| `accessibility.spec.ts`         | Automated accessibility checks (axe)                                                   |
| `console-clean.spec.ts`         | No console errors or warnings on the main flows                                        |
| `streaming-reliability.spec.ts` | Streaming regressions: stopped and interrupted answers                                 |
| `layout.spec.ts`                | The sidebar reads as one column; the answer column is centred with the chat box        |
| `projects.spec.ts`              | Tasks and sessions started in a project stay in it; the top bar names the project      |
| `research-switch.spec.ts`       | Research turned on and off in one task, with everything in it kept                     |
| `responsive.spec.ts`            | Every main screen at six widths and three heights, with nothing clipped                |
| `shortcuts.spec.ts`             | Every keyboard shortcut, pressed for real                                              |
| `local-model.spec.ts`           | The local model's loading, Load and Unload, and waiting states                         |
| `usage.spec.ts`                 | Usage counted in Settings, not under answers                                           |
| `performance.spec.ts`           | Measurements: first paint, streaming, long conversations                               |
| `audit-screens.spec.ts`         | Screenshots of 40 screens at four widths in both themes                                |
| `audit-repros.spec.ts`          | Regression guards for defects reproduced in AUDIT.md                                   |

See [`../README.md`](../README.md) for how to run them.

[Up: e2e](../README.md)
