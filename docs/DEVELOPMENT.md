# Development

How to run Flow from source, start its backend without the window, build the installers, and where
Flow keeps its data. The rules for a change (checks, tests, commits) are in
[CONTRIBUTING.md](../CONTRIBUTING.md); how the parts fit together is in
[ARCHITECTURE.md](ARCHITECTURE.md).

- [Prerequisites](#prerequisites)
- [Set up a checkout](#set-up-a-checkout)
- [Run the desktop app](#run-the-desktop-app)
- [Run the interface with hot reload](#run-the-interface-with-hot-reload)
- [Run the backend alone](#run-the-backend-alone)
- [Run the tests](#run-the-tests)
- [Environment variables](#environment-variables)
- [Memory and Qdrant](#memory-and-qdrant)
- [Runtime data](#runtime-data)
- [Names that must not change](#names-that-must-not-change)
- [Packaging, signing and updates](#packaging-signing-and-updates)

Commands are for PowerShell on Windows and run from the repository root, unless it says otherwise.
On Linux, use `backend/.venv/bin/python` where a command names `backend/.venv/Scripts/python.exe`.

## Prerequisites

| Needed                                                                 | Notes                                                             |
| ---------------------------------------------------------------------- | ----------------------------------------------------------------- |
| [Python](https://www.python.org/downloads/) 3.12 or newer              | CI runs 3.14 on Windows and 3.12 on Linux                         |
| [Node.js](https://nodejs.org/) 22.13 or newer in 22.x, or 24 and newer | Checked by `desktop/scripts/require-node.mjs`; CI runs 24.18.1    |
| Git                                                                    | For the checkout, and for the agent's Git tool and turn snapshots |

Optional: [Ollama](https://ollama.com) for a model on this computer, Docker to isolate the agent's
commands, a Qdrant server of your own, and
[ripgrep](https://github.com/BurntSushi/ripgrep) for faster search from source (the packaged app
brings its own).

The npm packages compile nothing. If `pip` has to compile a package because there is no ready-made
build of it for your Python version, use one of the versions CI runs, or install the
[Visual Studio Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) with
"Desktop development with C++" (on Ubuntu, `build-essential`).

## Set up a checkout

One command installs the backend into `backend/.venv` and the npm packages of `frontend`, `desktop`
and `e2e`, and builds the renderer:

```powershell
./scripts/setup.ps1             # Windows
bash scripts/setup.sh           # Linux
```

| Option                                             | What it does                                    |
| -------------------------------------------------- | ----------------------------------------------- |
| `-InstallBrowser`, or `--install-browser` on Linux | Also installs Chromium for the end-to-end tests |
| `-PythonExecutable <path>` (Windows)               | Uses this Python instead of `py -3`             |

By hand, the same is:

```powershell
cd backend
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-dev.lock
cd ..
npm --prefix frontend ci
npm --prefix desktop ci
npm --prefix e2e ci
npm --prefix frontend run build
```

On Linux the lock is `requirements-ubuntu.txt`, not `requirements-dev.lock`. Run setup again after
pulling a change to a lock file.

## Run the desktop app

```powershell
npm --prefix desktop start
```

This starts the backend from `backend/app` with `backend/.venv` and opens the window. It builds the
renderer only when `frontend/dist` is missing, so after a change to the frontend run
`npm --prefix frontend run build` first, or use hot reload (below). Closing the terminal, or Ctrl+C
in it, stops Flow.

**A checkout uses the same data folder as an installed Flow** ([Runtime data](#runtime-data)). To
keep your own tasks and settings out of it, name a folder for development:

```powershell
$env:FLOW_SMOKE_USER_DATA = "$env:TEMP/flow-dev"
npm --prefix desktop start
```

## Run the interface with hot reload

Vite serves the frontend on port 5173 and passes `/api` and `/health` on to a backend on port 8000.
A browser has no launch token, so the backend must be told to accept requests without one. It does so
only for the literal value `1`, and it listens on this computer only.

```powershell
# Terminal 1
$env:FLOW_ALLOW_NO_AUTH = "1"
cd backend
.venv/Scripts/python.exe -m app.server --port 8000

# Terminal 2
npm --prefix frontend run dev
```

To use another backend address, set `VITE_WS_URL` (see `frontend/.env.example`).

## Run the backend alone

```powershell
cd backend
.venv/Scripts/python.exe -m app.server
```

It listens on a free loopback port and prints one line, `FLOW_READY {"port": …, "host": …}`. Unless
you set `FLOW_AUTH_TOKEN`, it makes a token and adds it to that line; every REST request needs it as
`Authorization: Bearer <token>`.

| Option             | What it does                                                          |
| ------------------ | --------------------------------------------------------------------- |
| `--port <number>`  | A fixed port. When it is taken, the backend stops                     |
| `--host <address>` | Another loopback address; anything else is refused                    |
| `--self-check`     | Exercises the bundled packages and data, prints the results and exits |

Started this way, the backend keeps its data in `data/` in the repository root, and it uses
`workspace/` there when no folder is chosen. Neither is committed.

## Run the tests

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests -q          # backend
npm --prefix frontend test                                           # frontend
node --test desktop/scripts/*.test.mjs                               # desktop shell and build scripts
npm --prefix e2e test                                                # end to end
backend/.venv/Scripts/python.exe scripts/verify.py                   # the gate: lint, types, tests, build
```

Build the frontend before the backend or end-to-end tests: both read `frontend/dist`. No test uses a paid
service or a real model.

The end-to-end tests need a browser. Install Playwright's own Chromium once
(`npx playwright install chromium` in `e2e`, or setup with `-InstallBrowser`), or use an installed browser
and download nothing:

```powershell
$env:E2E_BROWSER_CHANNEL = "msedge"      # or chrome
npm --prefix e2e test -- --project=browser
```

`verify.py` takes `--coverage`, `--browser` (adds the browser specs) and `--release` (uses
`backend/.release-venv`). The checks for a change are in [CONTRIBUTING.md](../CONTRIBUTING.md), those for a
release in [VERIFICATION.md](VERIFICATION.md), and the evaluations on real models in
[backend/evals/](../backend/evals/README.md).

## Environment variables

The desktop app is set up in its Settings. Variables are for source and headless runs: put them in
the environment, or copy [`.env.example`](../.env.example) to `.env` in the repository root and edit
it. That file explains the settings in `backend/app/config.py`; the tables below have the others. An
empty value keeps the default. A value that
is not valid stops the backend, and the message names the variable.

An installed app reads only the variables that start with `FLOW_`, and `FASTEMBED_CACHE_PATH`, and
leaves the rest (a `LOG_LEVEL` or `QDRANT_URL` of another program) alone. It sets `DATA_DIR` and
`FRONTEND_DIR` itself.

### A model for a headless run

```text
LLM_PROVIDER=openrouter            # or: ollama

OPENROUTER_API_KEY=
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
OPENROUTER_MODEL=openrouter/free

OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=

# Start Ollama when needed, load the selected model, unload it at exit.
FLOW_MANAGE_LOCAL_MODELS=1
```

Without `LLM_PROVIDER` and without a profile in Settings no model is set up, and a prompt is answered
with what to set. Flow never falls back to a scripted model. `ollama` needs `OLLAMA_MODEL`, and
`openrouter` needs `OPENROUTER_API_KEY`. Any other provider name is refused at startup, those of
earlier versions (`vllm`, `anthropic`, `openai_compatible`) included.

### Tools and builds

| Variable                                                                | What it does                                                                              |
| ----------------------------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| `FLOW_RG`                                                               | The `rg` executable the search tools use, instead of the bundled one or the one on `PATH` |
| `FLOW_BROWSER`                                                          | The browser Flow's own browser starts, instead of the Edge it finds                       |
| `FLOW_CUA_DRIVER`                                                       | The Cua Driver executable for computer use, instead of the bundled one                    |
| `FLOW_MS_CLIENT_ID`                                                     | The Microsoft Entra app id for Outlook and Teams, when none is set in Settings            |
| `FLOW_RESEARCH_RERANKER=0`                                              | Research ranks sources without the cross-encoder model, so it does not download it        |
| `FLOW_USE_FROZEN_BACKEND=1`                                             | `npm start` runs the frozen backend in `backend/dist-server` instead of the source        |
| `FLOW_SMOKE_USER_DATA`                                                  | Another folder in place of `code-chat` for the desktop app                                |
| `FLOW_BUILD_PYTHON`                                                     | The Python that `backend/.release-venv` is made from (an absolute path)                   |
| `FLOW_UPDATE_URL`                                                       | An update feed for an installed app ([Updates](#updates))                                 |
| `FLOW_SIGN_CERT_SHA1`, `FLOW_SIGN_TIMESTAMP_URL`, `FLOW_SIGN_PUBLISHER` | A signed Windows build ([CODE_SIGNING.md](CODE_SIGNING.md))                               |
| `FLOW_PROJECT_HOMEPAGE`, `FLOW_LINUX_MAINTAINER`                        | Required for the Debian package ([UBUNTU.md](../UBUNTU.md))                               |

The end-to-end tests have variables of their own: see [e2e/README.md](../e2e/README.md#variables).

## Memory and Qdrant

Memory is off until it is switched on in Settings → Memory. It gives conversation recall and Work's
document library. Vectors are kept in Qdrant and nowhere else; everything else stays in SQLite.

- **On this computer** (`local`, the default): Qdrant runs inside the backend process on
  `<data folder>/vectors`, with no server and no open port. FastEmbed makes the embeddings on the CPU.
  Its model downloads once, on first use, into `<data folder>/models/fastembed`; set
  `FASTEMBED_CACHE_PATH` to share a cache with other tools.
- **A Qdrant server** (`server`): one you run yourself. The defaults are below; the optional API key
  goes into the credential store of the operating system.

```text
URL:               http://127.0.0.1:6333
Collection prefix: open_friday_memory
Embedding model:   BAAI/bge-small-en-v1.5
Timeout:           10 seconds
```

Installations that had Memory on before the local store existed were moved to `server`, so nothing
changed for them. A collection's name includes the identity of its embedding model.

Conversation turns and library passages share one collection and are told apart by a `source_type`
tag. Automatic recall looks only at the current session. Deleting a session removes its points, and
deleting a document removes its passages. A passage is keyed by its document and position, so two
documents with the same text never share a point.

If Qdrant is not available, conversations go on, and the window shows a warning about memory. No other
vector database is used.

## Runtime data

Flow keeps everything of the user's in one folder:

| System  | Folder                     |
| ------- | -------------------------- |
| Windows | `%APPDATA%\code-chat\data` |
| Linux   | `~/.config/code-chat/data` |

Settings → Desktop → **Open Flow's data folder** opens it. The installed app, the portable version
and a checkout started with `npm start` share it. Uninstalling Flow leaves it in place; delete the
`code-chat` folder to remove all tasks and settings.

| In it                             | What it holds                                                                                                                      |
| --------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `settings.db`                     | Settings, provider, workspace and search profiles, and references to credentials                                                   |
| `code_chat.db`                    | Sessions, messages, runs, plans, approvals, reports, sources, notes, citations, checkpoints, and library documents with their text |
| `attachments/`                    | Files attached to prompts                                                                                                          |
| `checkpoints/`                    | The workspace as it was before each coding turn, for rollback                                                                      |
| `graphs/`                         | Code graph indexes                                                                                                                 |
| `research/page_cache.db`          | Pages the research engine has read                                                                                                 |
| `tool-output/`                    | Long tool output, kept out of the transcript                                                                                       |
| `previous-versions/`              | Office files as they were before Flow wrote over them, for 30 days                                                                 |
| `vectors/`                        | The embedded Qdrant store, when Memory is on and local                                                                             |
| `models/fastembed/`               | The embedding model, downloaded on first use                                                                                       |
| `skills/`                         | Skills for Work                                                                                                                    |
| `browser/profile/`                | The profile of Flow's own browser                                                                                                  |
| `cua/`                            | The private configuration of the computer-use driver                                                                               |
| `backups/`                        | Each database as it was before a schema upgrade (the last five of each)                                                            |
| `logs/`                           | Backend, Ollama and stall logs, limited in size                                                                                    |
| `audit.log` and its rotated files | The audit log                                                                                                                      |

`desktop.log`, the window's size and place, and the desktop preferences are beside `data`, in
`code-chat`. Provider, Qdrant, connector and MCP secrets are never in these files: they are in the
credential store of the operating system. With a Qdrant server, the vectors are on that server.

## Names that must not change

The project was called code-chat, then Orion, before it was called Flow. Four names still carry the
first one, because they are the address of data people already have. Renaming one would leave behind
someone's conversations, settings, saved API keys or recovery files.

| Name                   | What it addresses                                       | Where                             |
| ---------------------- | ------------------------------------------------------- | --------------------------------- |
| `code-chat`            | The Electron `userData` folder                          | `desktop/electron/main.cjs`       |
| `CODE_CHAT`            | The service name in the credential store                | `backend/app/settings/secrets.py` |
| `code_chat.db`         | The sessions database                                   | `backend/app/config.py`           |
| `.code-chat-recovery-` | The prefix of a file that a failed delete leaves behind | `backend/app/tools/code/diff.py`  |

Each is marked `STORAGE ANCHOR` in the source.

## Packaging, signing and updates

```powershell
npm --prefix desktop ci
npm --prefix desktop run dist:win
```

This builds the installer and the portable executable into `desktop/release/`. On the way it:

- prepares `backend/.release-venv`, an environment of its own made from the reviewed locks. It is
  rebuilt when the Python version, a lock or the installed packages change, and nothing falls back to
  `backend/.venv` or to global packages. Set `FLOW_BUILD_PYTHON` to an absolute path when `py -3` is
  not the Python you want;
- draws the application icons again (`npm --prefix desktop run build:icons` does only that);
- builds the frontend;
- freezes the backend with PyInstaller and runs `flow-server --self-check` on the result. It exercises
  page extraction, the DOCX and PDF export, the tokenizer and every code grammar, so a missing file
  fails the build instead of someone's first research run;
- downloads ripgrep 15.2.0 and the Cua Driver, each accepted only when its SHA-256 is the one pinned
  in `desktop/scripts/`, and puts them beside the backend;
- checks that `THIRD_PARTY_NOTICES.txt` matches what ships, and packs it and `LICENSE.txt` beside the
  app. Setup asks nobody to accept a license;
- checks the Electron fuses, writes the checksums and verifies them.

After a dependency changes, rebuild the backend and write the notices again:

```powershell
npm --prefix desktop run build:backend
backend/.release-venv/Scripts/python.exe scripts/generate-notices.py
```

[VERIFICATION.md](VERIFICATION.md) says how the result is tested, and what the last builds passed.

Linux packages (`.deb` and AppImage) are built on Ubuntu or in Linux CI, never from Windows, because
PyInstaller cannot freeze the backend for another system. See [UBUNTU.md](../UBUNTU.md).

### Icons

`desktop/scripts/generate-icons.py` draws the mark with Pillow from `backend/.release-venv` and writes
`desktop/build/icon.svg`, `icon.png`, a seven-size `icon.ico` and the favicon in `frontend/public/`.
The 16, 24 and 32 pixel sizes show two thicker waves instead of three, so they stay clear. The geometry
lives in that script; `frontend/src/components/brand/FlowLogo.tsx` is the single-colour version in the app.

### Signing

Certificates issued since June 2023 keep their key on a token or in a cloud HSM. With one installed,
set `FLOW_SIGN_CERT_SHA1` to its thumbprint and run:

```powershell
npm --prefix desktop run dist:win:signed
```

It signs the installer, the portable executable and the app, timestamps them, and fails unless every
signature is valid. An older `.pfx` certificate still works through `CSC_LINK` and `CSC_KEY_PASSWORD`
with `dist:win`. Windows SmartScreen warns about an unsigned build. Which certificate to buy and the
steps are in [CODE_SIGNING.md](CODE_SIGNING.md).

### Updates

Updates are off: a default build never contacts an update server. There are two ways to turn them on:

- add a `publish` provider to the electron-builder configuration of the release, which writes
  `app-update.yml` into the app; or
- start the app with `FLOW_UPDATE_URL` set to the `https` address of an update feed: the folder that
  holds `latest.yml` and the installers.

Flow then looks when it starts, and once a day while it stays open, downloads an update in the
background and installs it when the app quits. The portable version does not update itself.
