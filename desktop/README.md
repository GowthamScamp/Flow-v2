# Desktop

The Electron shell around Flow, and everything that packages it. The shell starts the frozen
backend, hands the renderer a launch token through the preload bridge, and draws a title bar in
the app's own colours.

| Path                              | What it is                                                                            |
| --------------------------------- | ------------------------------------------------------------------------------------- |
| [`electron/`](electron/README.md) | The main process, the preload bridge, diagnostics and updates                         |
| [`scripts/`](scripts/README.md)   | Build, packaging, signing and verification scripts, with their tests                  |
| `build/`                          | The app icons electron-builder uses                                                   |
| `electron-builder.yml`            | Packaging: the NSIS installer with the licence page, the portable app, Linux packages |
| `package.json`                    | The npm scripts below                                                                 |

```powershell
npm --prefix desktop install
npm --prefix desktop start                    # run from a checkout, no packaging
npm --prefix desktop run dist:win             # installer + portable app in desktop/release/
npm --prefix desktop run smoke:packaged       # boot the packaged app headlessly
npm --prefix desktop run smoke:portable
npm --prefix desktop run dist:win:signed      # signed build; see docs/CODE_SIGNING.md
```

`dist:win` builds the frontend and the frozen backend, checks the release version and the
third-party notices, verifies the Electron fuses and writes SHA-256 checksums. Linux packages
are built on Linux with `dist:linux`; see [UBUNTU.md](../UBUNTU.md).
