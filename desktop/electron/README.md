# desktop/electron

The Electron main process and its helpers. Everything in this folder except this README is
packaged into `app.asar`.

| File               | What it does                                                                                              |
| ------------------ | --------------------------------------------------------------------------------------------------------- |
| `main.cjs`         | The main process: starts and stops the backend, opens the window, owns the title bar and the IPC handlers |
| `preload.cjs`      | The preload bridge: deliberately small, it hands the renderer its launch token and a few desktop calls    |
| `diagnostics.cjs`  | Downloads the diagnostics bundle from a fixed endpoint; the renderer supplies no URL or path              |
| `log-security.cjs` | Redacts secrets from native logs, across stderr chunk boundaries                                          |
| `updates.cjs`      | Optional update checks                                                                                    |

The tests for these are in [`../scripts/`](../scripts/README.md) (`*.test.mjs`), and the
end-to-end Electron test is `e2e/specs/electron-shell.spec.ts`.
