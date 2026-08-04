# Orion (CODE_CHAT)

Orion is a local-first desktop workspace for coding, research, and general AI
assistance. It combines a FastAPI agent runtime, React workbench, Electron
desktop shell, transactional SQLite storage, and optional Qdrant semantic
memory.

## Supported model providers

Only these providers can be configured for new runs:

- **OpenRouter** — fixed official API endpoint, searchable model catalog, API
  key stored in the OS credential store.
- **Ollama** — loopback-only local daemon, model discovery/details/pull,
  streaming, and native tool calls.
- **vLLM** — external OpenAI-compatible endpoint or managed safetensors runtime
  on Ubuntu/Linux and Windows WSL.

Unsupported historical profiles are archived and hidden. Existing conversations
and provider snapshots remain readable and can be explicitly rebound.

## Core behavior

- Onboarding can be completed with no provider and no workspace.
- Every launch opens a Coding/Research workflow chooser.
- Selecting a workflow opens its mode home instead of creating a blank session.
- Sessions are created lazily only when the first prompt is sent.
- The full workbench is available while disconnected.
- General and educational questions are answered in coding or research mode.
- Research works without Tavily/SearXNG and labels the answer Model knowledge.
- Active runs continue while navigating and are visible in Task Center.
- Settings opens as a drawer over the mounted current screen.
- Coding tools remain workspace-bounded and approval-controlled.
- Research sources are fetched, persisted, and citation-validated.
- Qdrant is the only optional vector database; SQLite remains the relational
  store.
- Secrets never enter SQLite, agent subprocesses, normal logs, or API responses.

See [workflow.md](workflow.md) for the complete high-level and low-level runtime
workflow and [ARCHITECTURE.md](ARCHITECTURE.md) for subsystem boundaries.

## Using Orion

Every launch opens the workflow chooser. Coding Assistant and Research
Assistant each open a mode home with New Task, recent conversations,
background tasks, and the current provider/search capability. Opening a mode
does not create a database session; Orion creates it only when the first prompt
is sent. Conversations can be opened, renamed, and deleted from every list that
shows them — the mode homes, the launch screen, and the workbench sidebar. The
mode home lists every conversation and scrolls; tick the checkbox on any row (or
Select all) to delete a batch after a single confirmation that names the count.

Inside a task:

```text
conversation sidebar | primary transcript | contextual artifacts
                     | terminal/test/problems panel below
```

**Modes.** A conversation is either **Coding** or **Research**. Its mode is
immutable after creation. Coding and Research mode homes and sidebars list only
their own sessions.

**Context and runtime.** Plan, Files, Changes, Sources, Report, and Trace share
the contextual panel. Approved commands, tests, and Problems use the resizable
runtime panel. Both become drawers on narrow windows.

**Working with the project.** Once a project folder is open, the Files explorer
can create, open, edit, save, rename, and delete files and folders. Deleting
asks first and says what goes; deleting a folder takes its contents. Every one
of these is a direct action by you, recorded in the audit log — they are not
agent tools and do not change what the agent may do without approval.

**Settings and tasks.** Settings opens as a right-side drawer over the screen
you were on, which stays mounted — so streaming, transcript scroll, and composer
text survive opening and closing it. Task Center shows runs that remain active
while navigating between screens.

**Getting around.** The command palette (`Ctrl K` by default) searches
conversations, workspaces, artifact surfaces, runtime output, and Settings.
Every shortcut shown in the interface reflects the configured binding.

Default keys:

| Action | Default |
| --- | --- |
| Command palette | `Ctrl K` |
| New conversation | `Ctrl N` |
| Toggle conversation sidebar | `Ctrl B` |
| Toggle artifact panel | `Ctrl Shift I` |
| Show tool output | `Ctrl J` |

**Appearance.** Theme, accent colour, font scale, and reduced motion are under
Settings > Appearance and apply across the whole interface. The smallest text
in the product is 11px at 100% scale. Reduced motion disables every transition
and animation, including the hover feedback on controls.

**Confirmations.** Anything destructive or trust-changing — deleting a
conversation, removing a provider or workspace, discarding unsaved edits,
enabling full permissions, trusting a workspace for host execution — asks first
in an in-app dialog. Focus lands on the safe choice, and Escape always means no.

## Source development on Windows

Prerequisites:

- Python 3.11 or later;
- Node.js 22.12 or later;
- Windows build tools required by Electron/PyInstaller;
- optional Ollama, Qdrant, WSL/vLLM, and GPU drivers.

Backend:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.lock
.\.venv\Scripts\python.exe -m pytest
```

Frontend:

```powershell
cd frontend
npm ci
npm run generate:api
npm run typecheck
npm test
npm run build
```

Desktop development:

```powershell
cd desktop
npm ci
npm start
```

The production desktop provides the authentication token. For a direct
headless backend run, set a token and start on loopback:

```powershell
$env:CODE_CHAT_AUTH_TOKEN = "replace-with-a-random-development-token"
cd backend
.\.venv\Scripts\python.exe -m app.server
```

## Headless provider environment

The desktop uses persisted Settings profiles. Environment variables are only
for source/headless development.

```text
LLM_PROVIDER=openrouter | ollama | vllm

OPENROUTER_API_KEY=
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
OPENROUTER_MODEL=openrouter/free

OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=

VLLM_API_KEY=
VLLM_BASE_URL=http://127.0.0.1:8000/v1
VLLM_MODEL=
```

No explicit headless provider keeps the deterministic development mock.
Selecting a real provider never falls back to the mock.

## vLLM

External mode needs a `/v1` endpoint and served model name. The API key is
optional.

Managed mode needs a Hugging Face-style model directory with:

- `config.json`;
- one or more `.safetensors` files or an index;
- tokenizer artifacts;
- optional UTF-8 chat template;
- optional vLLM tool-call parser.

On Ubuntu, `vllm` must be on `PATH`. On Windows, vLLM must be installed inside
the selected/default WSL distribution. Orion starts it on an ephemeral loopback
port and exposes status, bounded logs, restart, and stop controls.

Orion detects prerequisites but never installs vLLM, WSL, drivers, or models.

## Qdrant memory

Qdrant is disabled by default. Configure it in **Settings → Memory & privacy**:

```text
URL: http://127.0.0.1:6333
Collection prefix: orion_memory
FastEmbed model: BAAI/bge-small-en-v1.5
Timeout: 10 seconds
```

The optional Qdrant API key is stored in the OS credential store. Collection
names are namespaced by embedding-model identity. Recall is filtered to the
current session, and session deletion removes associated points.

If Qdrant is unavailable, chat continues and the workbench shows a degraded
memory warning. No fallback vector database is used.

## Production verification

Backend:

```powershell
cd desktop
npm ci
npm run prepare:backend
cd ..
.\backend\.release-venv\Scripts\python.exe -m pytest -q backend\tests
```

Frontend:

```powershell
cd frontend
npm run generate:api
npm run typecheck
npm test
npm run build
```

Windows desktop:

```powershell
cd desktop
npm ci
npm run dist:win
npm run smoke:packaged
npm run smoke:portable
Get-Content .\release\SHA256SUMS-win32.txt
```

Use `smoke:packaged` rather than `npm run boot-check -- --packaged`. The `--`
forwarding is shell-dependent, and a dropped flag silently boots the checkout
instead of the built app — a pass that proves nothing about the artifact. The
verdict line names the target it actually launched; confirm it reads `packaged`
or `portable`.

Three gates run without being asked for, because each covers a mistake that
reached a shipped build:

- **Test isolation.** `tests/conftest.py` redirects `DATA_DIR` and `WORKSPACE_DIR`
  to a throwaway directory before `app.config` snapshots the environment, so a
  test can never open the real `code_chat.db`, `settings.db`, or audit log.
  `test_data_isolation.py` fails if that redirect is removed or reordered.
- **Source encoding.** `src/test/encoding.test.ts` rejects byte-order marks and
  double-encoded UTF-8 across every `.ts`/`.tsx`/`.css` file. A Windows
  PowerShell read/write round-trip mangles non-ASCII characters into still-valid,
  still-compiling mojibake; prefer an editor or a UTF-8-aware script when editing
  files in bulk.
- **Always-mounted modals.** `SettingsDrawer.test.tsx` asserts the drawer puts
  nothing in the document while it is closed — no dialog element, no scroll lock,
  no `aria-hidden` sweep. Radix gates focus trapping and pointer events on `open`
  but not those three, so a `forceMount`ed modal rendered on every screen takes
  the whole document over permanently. That is what disabled the mouse wheel
  app-wide and, separately, every workbench shortcut. Do not `forceMount` a modal
  dialog that is rendered outside a route.

Never edit source with `Get-Content` piped into `Set-Content`. In Windows
PowerShell 5.1 the read decodes BOM-less UTF-8 as Windows-1252 and the write
re-encodes it, corrupting every non-ASCII character in the file.

Build outputs are written under `desktop/release/`. The installer and portable
executable must be smoke-tested on Windows. Packaging uses the dedicated
`backend/.release-venv`; it is rebuilt from the reviewed lock whenever its
Python version, inputs, or installed package set changes. It never falls back to
the checkout virtual environment or an arbitrary global package set.
Set `ORION_BUILD_PYTHON` to an absolute Python executable when the standard
Windows `py -3` launcher is unavailable.

Ubuntu `.deb` and AppImage artifacts are built natively on Ubuntu or Linux CI.
See [UBUNTU.md](UBUNTU.md). Do not cross-compile the Python backend from Windows.
The native pipeline launches the unpacked app, AppImage, and installed Debian
package and writes `SHA256SUMS-linux.txt`.

### Status of the last full run (2026-08-03, Windows 11 x64)

| Gate | Result |
|---|---|
| Backend `pytest -q` (checkout `.venv`) | 416 passed, 3 skipped |
| Backend `pytest -q` (packaged `.release-venv`) | 416 passed, 3 skipped |
| Frontend Vitest | 159 passed (33 files) |
| Frontend `tsc -b --noEmit` | clean — includes the API contract assertions |
| Frontend `vite build` | succeeded |
| API contract (`generate:api`) | regenerated byte-identical — no drift |
| `npm audit` (frontend, desktop) | 0 vulnerabilities each |
| `pip check` (both environments) | no broken requirements |
| Electron `node --check` (main, preload, boot-check) | clean |
| `dist:win` (NSIS + portable) | built |
| `smoke:packaged` | PASS (packaged) — frozen backend, authenticated transport, renderer |
| `smoke:portable` | PASS (portable) — same gates from the extracted portable |
| Artifact/source parity | no bundled source newer than the build; recorded checksums match the bytes on disk |

Two skips are the opt-in live gates below. The third is the symlink refusal in
`test_workspace_entries.py`: creating a symlink on Windows needs Developer Mode
or elevation, so the end-to-end case cannot run here. The same refusal is
covered directly by `test_symlink_refusal_branch_holds_without_creating_one`,
which drives the branch rather than leaving the rule unverified on the machine
the release is built on. Set `CODE_CHAT_TEST_SYMLINKS=1` on a host that can
create them to run both.

Checksums for the current artifacts are in
`desktop/release/SHA256SUMS-win32.txt`; treat that file as authoritative rather
than any hash quoted in prose.

Both executables report `Status: NotSigned` under `Get-AuthenticodeSignature`.
Note that `electron-builder` logs `signing with signtool.exe` even when no
certificate is configured — that line records intent, not a signature, so verify
with `Get-AuthenticodeSignature` rather than trusting the build log.

### Gates that require something this machine does not have

These are reported as unavailable, never as passing:

- **Code signing.** The Windows executables are unsigned local builds; SmartScreen
  will warn until an Authenticode certificate is supplied. Signing needs a
  purchased certificate or HSM token and cannot be self-issued for public trust.
- **Ubuntu `.deb` / AppImage.** PyInstaller cannot cross-compile the backend, so
  these must be built and smoke-tested on Ubuntu or Linux CI.
- **Live provider/service integration.** Ollama, vLLM, and Qdrant are not
  installed here and no OpenRouter key is configured, so those suites skip.
  Adapter behavior is covered by contract tests against mock transports, which
  is not a substitute for one real streamed tool round per provider.

## Runtime data

The application data directory contains:

- `settings.db` — application/provider/workspace/search settings and opaque
  credential references;
- `code_chat.db` — sessions, messages, runs, plans, approvals, reports, sources,
  notes, citations, and checkpoints;
- rotated audit JSONL files;
- exports and bounded desktop/backend logs.

Qdrant vectors remain in the configured Qdrant service. Provider and Qdrant
secret values remain in the OS credential store.

## Security defaults

- loopback-only backend;
- per-launch REST/WebSocket authentication;
- strict request schemas and body limits;
- protected WebSocket origins;
- Electron navigation/permission denial;
- supervised approval posture;
- no host execution until a workspace is explicitly trusted;
- separate network approval;
- secret-scrubbed subprocess environments;
- atomic, hash-checked workspace writes;
- SSRF-safe research fetching;
- no shell-composed vLLM paths or options.
