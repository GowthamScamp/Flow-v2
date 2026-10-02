# Ubuntu Build and Runtime Guide

Ubuntu artifacts must be built and smoke-tested on Ubuntu or Linux CI. The
Python backend must not be cross-compiled from Windows.

## Supported release artifacts

- `open Friday-2.1.3-ubuntu-x64.AppImage`
- `open Friday-2.1.3-ubuntu-x64.deb`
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

Release qualification pins Node.js 22.16.0. Use that version (or the exact
version configured by the release workflow), not merely any newer local Node.
The release workflow also pins Python 3.14.x to match the Windows frozen
backend; the native Ubuntu run must confirm that every locked dependency has a
compatible Linux wheel.

Optional runtime prerequisites are not installed by open Friday:

- Ollama daemon and models;
- Qdrant endpoint;
- vLLM environment;
- CUDA/ROCm drivers and compatible GPU runtime.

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
`OPEN_FRIDAY_BUILD_PYTHON=/absolute/path/to/python3` when the intended Python 3.11+
interpreter is not the first `python3` on `PATH`.

Then:

```bash
cd frontend
npm run generate:api
npm run typecheck
npm test
npm test
npm run build
```

Finally:

```bash
cd ../desktop
export OPEN_FRIDAY_PROJECT_HOMEPAGE="https://github.com/your-account/your-repository"
export OPEN_FRIDAY_LINUX_MAINTAINER="Your Name <you@example.com>"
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

As of the 2026-09-26 v2.1.3 verification, this native Ubuntu pipeline was not
executed from the Windows release host. No AppImage, DEB, keyring, or Linux
backend result is claimed until the Ubuntu workflow completes.

## Packaged smoke test

The release gate must confirm:

1. the frozen backend starts on loopback;
2. the renderer reaches bootstrap;
3. onboarding can be skipped;
4. every launch opens the Coding/Research workflow chooser;
5. mode homes do not persist abandoned draft sessions;
6. model-knowledge Research works with no Tavily/SearXNG profile;
7. the disconnected workbench opens with no external services;
8. Settings shows only OpenRouter, Ollama, and vLLM;
9. the AppImage starts;
10. the installed `.deb` starts;
11. provider keys use the Linux credential/keyring backend;
12. the backend stops with the desktop process.
13. `SHA256SUMS-linux.txt` verifies both distributable artifacts.
14. `CODECHAT_RUN_LIVE_FASTEMBED=1 npm run smoke:local-rag:packaged` passes
    from an isolated empty model cache.

## Managed vLLM on Ubuntu

Managed mode expects `vllm` to be available on `PATH`. open Friday does not create a
Python environment or install GPU packages.

Select a model folder containing:

```text
config.json
*.safetensors or *.safetensors.index.json
tokenizer.json, tokenizer.model, or tokenizer_config.json
```

Optional:

```text
chat template file
tool-call parser name
tensor parallel size
GPU memory utilization
```

open Friday launches:

```text
vllm serve <canonical-model-folder>
  --host 127.0.0.1
  --port <ephemeral-port>
  --load-format safetensors
  --served-model-name <configured-name>
```

Every argument is passed separately. The supervisor captures bounded output,
polls `/v1/models`, reports crashes, and terminates the process group on stop.

Validate the host before the live acceptance test:

```bash
command -v vllm
vllm --version
nvidia-smi
```

Use the driver/runtime checks appropriate for non-NVIDIA vLLM deployments.

## External vLLM

External mode does not need a local safetensors path. Configure:

- a loopback/private endpoint or public HTTPS endpoint ending in `/v1`;
- served model name;
- optional API key.

The connection test performs model discovery and a real streamed inference with
a tool schema.

## Ollama

Default URL:

```text
http://127.0.0.1:11434
```

Example prerequisite checks:

```bash
ollama --version
ollama list
```

The Settings UI can discover, inspect, and pull a model. open Friday does not install
the daemon.

## Qdrant

Qdrant is optional and disabled by default. Point Settings to an existing local
or cloud endpoint:

```text
http://127.0.0.1:6333
```

open Friday does not start Qdrant through Docker. FastEmbed runs in the packaged
backend process and may prepare the configured embedding model on first use.

The Qdrant test must report healthy before vector memory is enabled for release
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
  - run dependency-tree/audit checks and frontend typecheck/tests twice/build
  - run desktop Linux packaging
  - run frozen-backend boot check
  - smoke-test AppImage in a Linux runner
  - install and smoke-test the .deb
  - verify and publish `SHA256SUMS-linux.txt` with the artifacts
```

Live OpenRouter, Ollama, vLLM, Tavily/search, and remote-Qdrant tests are
separate opt-in jobs gated by `CODECHAT_RUN_LIVE_<SERVICE>=1` and explicit
prerequisites. Offline packaging tests must still pass without those external
services. FastEmbed/embedded Qdrant is a built-in feature, so its explicit
`CODECHAT_RUN_LIVE_FASTEMBED=1` qualification is mandatory before release.
