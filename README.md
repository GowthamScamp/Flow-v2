# Flow

Flow is a desktop app for working with AI on your own computer. It answers questions, researches the web
with sources you can check, works on documents, uses the apps you share with it, and writes and tests code
in your projects. The model runs on your computer with [Ollama](https://ollama.com), or in the cloud with
[OpenRouter](https://openrouter.ai). Your tasks, settings and files stay on your computer.

![A Code session in Flow, named "Fix the cart total", in the light theme: the question, the steps the agent took, its answer with a table, and the change to shop/cart.py in the side panel](docs/images/flow-light.png)

![Flow asking before it writes that change, in the dark theme: the review window shows the old and the new line, with Reject, Approve and "Allow for this session"](docs/images/flow-dark.png)

> **Flow can act on your computer.** It can change files, run commands and use apps, where you allow it. Read
> [Use Flow safely](docs/USE_FLOW_SAFELY.md) first. **Ctrl+Alt+Shift+S** stops everything Flow is doing, from
> any window.

**Status:** 3.0.0-beta.1. The Windows build passes its checks ([results](docs/VERIFICATION.md)) but is not
signed yet, and there is no public download. For now, run Flow from source.

## What it can do

**Work** is for everyday tasks:

- answers, drafts and documents, with Word, PDF, Excel and PowerPoint files read and Word, Excel and
  PowerPoint files written, in the folders you share;
- research, as a cited answer or a full report, with every quote taken word for word from its source;
- connected apps over MCP, with Outlook and Teams built in;
- a browser of its own, without your sign-ins, and (on Windows, when you turn it on) your desktop apps;
- a document library that it can search and cite.

**Code** is for projects:

- plans, edits, commands and tests in a folder you open, under a mode you choose: Ask, Plan, Edit, Auto or
  Full auto;
- a review of each change, Undo for a whole turn, and Rewind to an earlier message;
- a map of the code, made on your computer, that you can explore and the agent can ask.

Flow always asks before it sends, submits, deletes, pays, installs or signs in for you in an app or a
browser. It sends no telemetry, and keys are kept in the credential store of your operating system.

[Using Flow](docs/USING_FLOW.md) explains all of it.

## Quick start

You need [Python](https://www.python.org/downloads/) 3.12 or newer, [Node.js](https://nodejs.org/) 22.13 or
newer in 22.x, or 24 and newer, and [Git](https://git-scm.com/). Everything else is optional.

**Windows** (PowerShell):

```powershell
git clone https://github.com/GowthamScamp/Flow-v2.git
cd Flow-v2
./scripts/setup.ps1
npm --prefix desktop start
```

If Windows does not let scripts run, use
`powershell -ExecutionPolicy Bypass -File scripts/setup.ps1` for the third line.

**Linux:**

```bash
git clone https://github.com/GowthamScamp/Flow-v2.git
cd Flow-v2
bash scripts/setup.sh
npm --prefix desktop start
```

Setup installs the backend into `backend/.venv` and the npm packages, and builds the interface. It is needed
once, and again after you pull a change to the dependencies. After that, `npm --prefix desktop start` is all
it takes. Closing the terminal stops Flow.

The first start asks for a model and a folder; you can skip both and add them later. The steps by hand, and
running the backend without the window, are in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). When something
does not work, see [If something goes wrong](docs/USING_FLOW.md#if-something-goes-wrong).

## Connect a model

Open **Settings → Providers & models** and choose one:

- **Ollama, on this computer.** Install it from [ollama.com](https://ollama.com) and pull a model, for example
  `ollama pull qwen3.5:2b`. Flow starts Ollama when needed, loads the model and unloads it when you close Flow.
- **OpenRouter, in the cloud.** Paste an API key from [openrouter.ai](https://openrouter.ai) and pick a model
  from the list. What you send to that model leaves your computer.

Press **Test** to check that the model answers. Research works without any further key; a search service such
as Tavily, Exa, Brave or your own SearXNG gives it better sources.

## Repository layout

Every folder has a `README.md` that says what it holds and how to work on it.

| Folder                                            | What it holds                                                                          |
| ------------------------------------------------- | -------------------------------------------------------------------------------------- |
| [backend/](backend/README.md)                     | The Python backend: FastAPI, the agent loop, tools, storage, its tests and evaluations |
| [frontend/](frontend/README.md)                   | The window's interface: React and TypeScript, with its tests                           |
| [desktop/](desktop/README.md)                     | The Electron shell, and the scripts that build and check the packages                  |
| [e2e/](e2e/README.md)                             | End-to-end tests with Playwright, against the real app and a scripted model            |
| [scripts/](scripts/README.md)                     | Setup, the verification gate, dependency audits and the third-party notices            |
| [docs/](docs/README.md)                           | Guides, architecture, decisions, evaluation reports and earlier plans                  |
| [.github/workflows/](.github/workflows/README.md) | Continuous integration and release builds                                              |

## Run the tests

From the repository root, on Windows. On Linux, use `backend/.venv/bin/python`.

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests -q      # backend
npm --prefix frontend test                                       # frontend
npm --prefix e2e test                                            # end to end
backend/.venv/Scripts/python.exe scripts/verify.py               # the gate: lint, types, tests, build
```

The end-to-end tests need a browser: run setup with `-InstallBrowser` (Windows) or `--install-browser`
(Linux) to install Chromium for them, or set `E2E_BROWSER_CHANNEL` to `chrome` or `msedge` to use one you have. No test uses a paid service or a real model.

## Documentation

| Document                                          | For                                                                             |
| ------------------------------------------------- | ------------------------------------------------------------------------------- |
| [Using Flow](docs/USING_FLOW.md)                  | What it can do and where to find it                                             |
| [Use Flow safely](docs/USE_FLOW_SAFELY.md)        | What it can reach, what it always asks about, and how to stop it                |
| [Development](docs/DEVELOPMENT.md)                | Running from source, environment variables, data folders, building the packages |
| [Contributing](CONTRIBUTING.md)                   | Checks, tests and rules for a change                                            |
| [Architecture](docs/ARCHITECTURE.md)              | How Flow is built, module by module                                             |
| [Workflow](workflow.md)                           | What happens at run time, from start to shutdown                                |
| [The coding agent](docs/CODING_AGENT.md)          | How Code works, what stops a command, and what is not enforced                  |
| [Threat model](docs/v3/THREAT_MODEL.md)           | What is protected, from whom, and what is still open                            |
| [Decisions](docs/DECISIONS.md)                    | Why it is built this way (ADR-001 onward)                                       |
| [Verification](docs/VERIFICATION.md)              | How a release is checked, and the results of the last builds                    |
| [Evaluations](docs/evals/README.md)               | How well the agents do on real models                                           |
| [Ubuntu](UBUNTU.md)                               | Building and running the Linux packages                                         |
| [Code signing](docs/CODE_SIGNING.md)              | Building a signed Windows release                                               |
| [Changelog](CHANGELOG.md), [defect log](AUDIT.md) | What changed, and what was found and fixed                                      |

## Status

- **Windows, x64:** the installer and the portable version are built and checked on Windows 11. They are not
  signed, so Windows SmartScreen warns about them.
- **Linux, x64:** the `.deb` and AppImage builds are set up, but have not been run on Ubuntu yet. Computer use
  is for Windows only.
- **Not checked yet:** [the list](docs/VERIFICATION.md#not-verified-yet).

Four names in the code still say `code-chat` or `CODE_CHAT`, from before the project was called Flow. They
address data people already have, so please leave them:
[Names that must not change](docs/DEVELOPMENT.md#names-that-must-not-change).

## Contributing and security

Changes are welcome: start with [CONTRIBUTING.md](CONTRIBUTING.md). Please report a security problem privately,
as [SECURITY.md](SECURITY.md) explains, and not in an issue.

## License

[MIT](LICENSE.txt), Copyright (c) 2026 Gowtham S. You may use, copy, change, share and sell Flow, as long as
the copyright line and the license text stay with it. It comes without any warranty.

Flow includes open-source components under their own licenses, listed in
[THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt). Keep that file with any copy you pass on.
