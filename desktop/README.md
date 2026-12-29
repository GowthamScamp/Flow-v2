# Desktop

The Electron shell around Flow, and everything that packages it. The shell starts the frozen
backend, hands the renderer a launch token through the preload bridge, and draws a title bar in
the app's own colours.

| Path                                | What it is                                                                     |
| ----------------------------------- | ------------------------------------------------------------------------------ |
| [`electron/`](electron/README.md)   | The main process, the preload bridge, diagnostics and updates                  |
| [`scripts/`](scripts/README.md)     | Build, packaging, signing and verification scripts, with their tests           |
| [`build/`](build/README.md)         | The app icons electron-builder uses                                            |
| `electron-builder.yml`              | Packaging: the NSIS installer, the portable app, the Linux packages, the fuses |
| `package.json`, `package-lock.json` | The npm scripts below, and exact versions                                      |

```powershell
npm --prefix desktop ci                       # install the exact versions
npm --prefix desktop start                    # run from a checkout, without packaging
npm --prefix desktop run dist:win             # installer + portable app in desktop/release/
npm --prefix desktop run smoke:packaged       # boot the packaged app headlessly
npm --prefix desktop run smoke:portable       # the same for the portable app
node --test desktop/scripts/*.test.mjs        # tests of the shell and the scripts
npm --prefix desktop run dist:win:signed      # signed build; see docs/CODE_SIGNING.md
```

`dist:win` builds the frontend and the frozen backend, checks the release version and the
third-party notices, verifies the Electron fuses and writes SHA-256 checksums. Linux packages
are built on Linux with `dist:linux`; see [UBUNTU.md](../UBUNTU.md).

`npm start` uses the data folder of an installed Flow. Set `FLOW_SMOKE_USER_DATA` to another folder to keep
them apart ([Run the desktop app](../docs/DEVELOPMENT.md#run-the-desktop-app)).

## Rules

- The renderer has no access to Node.js. What it may ask of the shell goes through `electron/preload.cjs`, and
  that list stays short.
- Keep the version as it is until a release is agreed. `scripts/verify-release-version.mjs` lists every place
  it is written.
- Never rename the `code-chat` data folder ([why](../docs/DEVELOPMENT.md#names-that-must-not-change)).

[Up: the repository](../README.md) · [Packaging, signing and updates](../docs/DEVELOPMENT.md#packaging-signing-and-updates)
