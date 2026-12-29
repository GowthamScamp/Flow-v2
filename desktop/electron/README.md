# desktop/electron

The Electron main process and its helpers. Everything in this folder except this README is
packaged into `app.asar`.

| File                                                                | What it does                                                                                                                                |
| ------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `main.cjs`                                                          | The main process: starts and stops the backend, opens the window, offers the way back from a crash, owns the title bar and the IPC handlers |
| `preload.cjs`                                                       | The preload bridge: deliberately small, it hands the renderer its launch token and a few desktop calls                                      |
| `port.cjs`                                                          | Keeps the backend on one port from launch to launch, so what the window remembers is still there                                            |
| `notifications.cjs`                                                 | System notifications that open their task when clicked, and the taskbar flash                                                               |
| `context-menu.cjs`                                                  | The right-click menu: cut, copy, paste, spelling                                                                                            |
| `activity.cjs`                                                      | Follows what the backend is doing: holds the stop key and shows the indicator only while something runs                                     |
| `overlay.cjs`, `overlay-preload.cjs`, `overlay.html`, `overlay.css` | The "Flow is using <app>" indicator: its window, its preload (the page runs no script of its own), its page and its style                   |
| `downloads.cjs`                                                     | "Show in folder" for a saved file: keeps the path here and gives the page an id                                                             |
| `diagnostics.cjs`                                                   | Downloads the diagnostics bundle from a fixed endpoint; the renderer supplies no URL or path                                                |
| `log-security.cjs`                                                  | Redacts secrets from native logs, across stderr chunk boundaries                                                                            |
| `updates.cjs`                                                       | Update checks, off unless a feed is configured                                                                                              |

The tests for these are in [`../scripts/`](../scripts/README.md) (`*.test.mjs`), and the
end-to-end Electron test is `e2e/specs/electron-shell.spec.ts`.

Rules: files here are CommonJS (`.cjs`); the renderer supplies no path or address that the main process
opens; and `app.setPath("userData", …)` in `main.cjs` is a storage anchor that must not change.

[Up: desktop](../README.md) · [Architecture: desktop modules](../../docs/ARCHITECTURE.md#desktop-modules)
