# desktop/electron

The Electron main process and its helpers. Everything in this folder except this README is
packaged into `app.asar`.

| File                | What it does                                                                                                                                |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `main.cjs`          | The main process: starts and stops the backend, opens the window, offers the way back from a crash, owns the title bar and the IPC handlers |
| `preload.cjs`       | The preload bridge: deliberately small, it hands the renderer its launch token and a few desktop calls                                      |
| `port.cjs`          | Keeps the backend on one port from launch to launch, so what the window remembers is still there                                            |
| `notifications.cjs` | System notifications that open their task when clicked, and the taskbar flash                                                               |
| `context-menu.cjs`  | The right-click menu: cut, copy, paste, spelling                                                                                            |
| `activity.cjs`      | Follows what the backend is doing: holds the stop key and shows the indicator only while something runs                                     |
| `overlay.*`         | The "Flow is using <app>" indicator window and its preload                                                                                  |
| `downloads.cjs`     | "Show in folder" for a saved file: keeps the path here and gives the page an id                                                             |
| `diagnostics.cjs`   | Downloads the diagnostics bundle from a fixed endpoint; the renderer supplies no URL or path                                                |
| `log-security.cjs`  | Redacts secrets from native logs, across stderr chunk boundaries                                                                            |
| `updates.cjs`       | Optional update checks                                                                                                                      |

The tests for these are in [`../scripts/`](../scripts/README.md) (`*.test.mjs`), and the
end-to-end Electron test is `e2e/specs/electron-shell.spec.ts`.
