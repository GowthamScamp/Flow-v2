# desktop/scripts

Build, packaging and verification scripts, called by `desktop/package.json`. Each `*.test.mjs`
is a `node --test` suite; the gate runs them all.

| Script                                                | What it does                                                                                                  |
| ----------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| `dev.mjs`                                             | Runs the desktop app from a checkout                                                                          |
| `ensure-frontend.mjs`                                 | Builds the renderer before a checkout opens its first window                                                  |
| `prepare-backend-env.mjs`                             | Prepares `backend/.release-venv` from the locks                                                               |
| `build-backend.mjs`                                   | Freezes the backend with PyInstaller and runs its self-check                                                  |
| `bundle-ripgrep.mjs`                                  | Bundles a pinned, checksum-verified ripgrep beside the backend                                                |
| `bundle-cua-driver.mjs`                               | Bundles a pinned, checksum- and signature-verified Cua Driver (Windows)                                       |
| `clean-release.mjs`                                   | Removes earlier package output before a release build                                                         |
| `verify-release-version.mjs`                          | Checks every release-facing version agrees                                                                    |
| `verify-notices.mjs`                                  | Fails a release whose third-party notices do not match what ships                                             |
| `verify-electron-fuses.mjs`                           | Checks the packaged Electron's fuse policy                                                                    |
| `write-checksums.mjs`, `verify-release-artifacts.mjs` | Writes and verifies the SHA-256 manifest                                                                      |
| `signing.mjs`                                         | A signed Windows build with a token or cloud certificate ([docs/CODE_SIGNING.md](../../docs/CODE_SIGNING.md)) |
| `boot-check.mjs`                                      | Boots the app headlessly (`smoke:packaged`, `smoke:portable`)                                                 |
| `local-rag-check.mjs`                                 | Opt-in check of local embeddings in the packaged app (downloads a model)                                      |
| `package-linux.mjs`, `build-ubuntu.sh`                | Linux packages, built on Linux                                                                                |
| `generate-icons.mjs`, `generate-icons.py`             | Draws the app icons from one geometry                                                                         |
| `require-node.mjs`, `require-platform.mjs`            | Fail early on the wrong Node.js or operating system                                                           |

```powershell
node --test desktop/scripts/*.test.mjs
```

The tests cover these scripts and the modules of [`../electron/`](../electron/README.md). Start the scripts
through the npm scripts of `desktop/package.json`, which run them in the right order. A pinned download
(ripgrep, Cua Driver) is updated together with its checksums.

[Up: desktop](../README.md) · [How a release is verified](../../docs/VERIFICATION.md#how-to-verify-a-release)
