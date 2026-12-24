# Ubuntu Build and Runtime Guide

Ubuntu artifacts must be built and smoke-tested on Ubuntu or Linux CI. The
Python backend must not be cross-compiled from Windows.

## Supported release artifacts

- `Flow-<version>-ubuntu-x64.AppImage` (for example `Flow-3.0.0-beta.1-ubuntu-x64.AppImage`)
- `Flow-<version>-ubuntu-x64.deb`
- bundled Linux PyInstaller backend

## Build prerequisites

Example Ubuntu packages:

```bash
sudo apt-get update
sudo apt-get install -y \
  build-essential \
  curl \
  git \
  libsecret-1-dev \
  python3 \
  python3-dev \
  python3-venv
```

The release workflow (`.github/workflows/build-ubuntu.yml`) pins Node.js
24.18.1 and Python 3.12, Ubuntu 24.04's own Python, so the frozen backend is
built against the interpreter the distribution ships. Use those exact versions,
not merely any newer local ones; the native Ubuntu run must confirm that every
locked dependency has a compatible Linux wheel.

Optional runtime prerequisites are not installed by Flow:

- Ollama and its models (Flow starts an installed `ollama serve` when needed);
- Qdrant endpoint;
- CUDA/ROCm drivers and compatible GPU runtime for Ollama.

## Clean source verification

From the repository root, install the locked Node dependencies and prepare the
dedicated backend release environment:

```bash
npm --prefix frontend ci
npm --prefix desktop ci
npm --prefix desktop run prepare:backend
backend/.release-venv/bin/python -m ruff check --select E9,F,B,ASYNC,RUF006 backend/app backend/tests backend/live_tests
backend/.release-venv/bin/python -m compileall -q backend/app backend/scripts backend/tests backend/live_tests
backend/.release-venv/bin/python -m pip check
backend/.release-venv/bin/python -m pytest -q backend/tests
```

The release environment uses `python3` by default. Set
`FLOW_BUILD_PYTHON=/absolute/path/to/python3` when the intended Python 3.12+
interpreter is not the first `python3` on `PATH`.

Then:

```bash
cd frontend
npm run generate:api
npm run typecheck
npm test
npm run build
```

Finally:

```bash
cd ../desktop
export FLOW_PROJECT_HOMEPAGE="https://github.com/your-account/your-repository"
export FLOW_LINUX_MAINTAINER="Your Name <you@example.com>"
npm run dist:linux
```

The HTTPS homepage and maintainer identity are required Debian package metadata.
The Ubuntu CI workflow derives them from the repository owner and URL; local
release builders must provide their real project/contact values explicitly.

Use the project’s Linux build script when running the complete native pipeline:

```bash
bash desktop/scripts/build-ubuntu.sh
```

The script deliberately rejects WSL. Release binaries must be produced on a
native Ubuntu host or by `.github/workflows/build-ubuntu.yml`; PyInstaller output
is platform-native and must not be copied from a Windows environment.

This native Ubuntu packaging pipeline has not been executed: the release host is
Windows. What has run on Ubuntu is the CI gate (`ci.yml`), three times on 2026-12-19
(AUDIT.md, B-220 – B-222): the backend's tests ran there and what failed was fixed.
No AppImage, DEB or keyring result is claimed until the Ubuntu workflow completes.

## Packaged smoke test

The release gate must confirm:

1. the frozen backend starts on loopback;
2. the renderer reaches bootstrap;
3. onboarding can be skipped;
4. every launch opens a new Work task (there is no opening page, ADR-074);
5. a new task that is never sent leaves no session behind;
6. Research works with no search profile, through the built-in DuckDuckGo
   fallback and the key-free scholarly sources ("Limited sources");
7. the disconnected workbench opens with no external services;
8. Settings offers only Ollama and OpenRouter;
9. the AppImage starts;
10. the installed `.deb` starts;
11. provider keys use the Linux credential/keyring backend;
12. the backend stops with the desktop process.
13. `SHA256SUMS-linux.txt` verifies both distributable artifacts.
14. `CODECHAT_RUN_LIVE_FASTEMBED=1 npm run smoke:local-rag:packaged` passes
    from an isolated empty model cache.

## Ollama

Flow runs local models through Ollama (ADR-035, ADR-036). Default URL:

```text
http://127.0.0.1:11434
```

Example prerequisite checks:

```bash
ollama --version
ollama list
```

Flow never installs Ollama. When nothing answers at a loopback profile address
and Settings › Providers & models › Local model allows it, Flow starts
`ollama serve` itself: from `PATH`, then `/usr/local/bin` or `/usr/bin`, with an
argument list, the credential-scrubbed environment and its own session, and
stops it with its process group when Flow exits. An Ollama run as a systemd
service is used as it is. The Settings UI can discover, inspect, and pull a
model; the model chip in the message box loads and unloads it.

## Qdrant

Memory is off by default. Turned on, it runs Qdrant embedded in the
backend, with no server to install. To use a Qdrant you run yourself, choose the
server backend in Settings and give its address:

```text
http://127.0.0.1:6333
```

Flow does not start Qdrant through Docker. FastEmbed runs in the packaged
backend process and may prepare the configured embedding model on first use.

The Qdrant test must report healthy before Memory is enabled for release
acceptance. A later outage degrades memory only; it does not stop model output.

## Linux credential storage

Desktop builds install the keyring extras and use the available Secret Service
backend. The production readiness screen reports whether the credential store
is durable.

Headless systems without a usable credential service can use environment
credentials for development, but those values are not returned by APIs and are
not inherited by agent subprocesses.

## Linux CI outline

```yaml
steps:
  - checkout
  - setup Python
  - setup Node
  - create the clean backend release environment from the Ubuntu lock
  - run Ruff, compilation, pip checks, secret scan, audit, and backend tests
  - npm ci and generate API contracts
  - run dependency-tree/audit checks and frontend typecheck/tests/build
  - run desktop Linux packaging
  - run frozen-backend boot check
  - smoke-test AppImage in a Linux runner
  - install and smoke-test the .deb
  - verify and publish `SHA256SUMS-linux.txt` with the artifacts
```

Live OpenRouter, Ollama, Tavily, and remote-Qdrant tests are separate opt-in
jobs gated by `CODECHAT_RUN_LIVE_<SERVICE>=1` and explicit
prerequisites. Offline packaging tests must still pass without those external
services. FastEmbed/embedded Qdrant is a built-in feature, so its explicit
`CODECHAT_RUN_LIVE_FASTEMBED=1` qualification is mandatory before release.
