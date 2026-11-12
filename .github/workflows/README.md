# CI workflows

GitHub Actions for Flow. Every workflow also runs on pull requests and can be started by hand
(`workflow_dispatch`).

| Workflow                                                | Runs on                                    | What it does                                                                                                                                                                                                                                      |
| ------------------------------------------------------- | ------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ci.yml` (Verify source)                                | pushes to `main` and `overhaul/production` | On Windows and Ubuntu: installs the toolchain (`scripts/setup.ps1`, `scripts/setup.sh`), runs the full gate `scripts/verify.py --coverage --browser`, the Electron end-to-end project on Windows, and both dependency audits.                     |
| `build-windows.yml` (Verify and build Windows packages) | pushes to `main` and `v*` tags             | Node.js 24.18.1 and Python 3.14.6: prepares `backend/.release-venv`, runs `verify.py --release` and the audits, builds the installer and portable app (`npm --prefix desktop run dist:win`), verifies the artifacts and attests their provenance. |
| `build-ubuntu.yml` (Build Ubuntu packages)              | pushes to `main` and `v*` tags             | Python 3.12 on Ubuntu 24.04: builds the AppImage and `.deb` (`desktop/scripts/build-ubuntu.sh`), verifies them and attests their provenance.                                                                                                      |

## Secrets

Only signed Windows tag releases need any: `WINDOWS_CSC_LINK` and `WINDOWS_CSC_KEY_PASSWORD` (a
`.pfx` certificate) and `WINDOWS_SIGNING_SUBJECT`. A tag build fails without them. A certificate
bought today lives on a token or cloud HSM and cannot sign on a hosted runner; see
[docs/CODE_SIGNING.md](../../docs/CODE_SIGNING.md) for building a signed release locally.

Actions are pinned to full commit SHAs. Update a pin together with its version comment.
