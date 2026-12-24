# Flow 3.0: research findings

Research done 2026-11-16 by five research agents working in parallel:
- Pi harness;
- Cowork-style UX and research in chat;
- connectors;
- safe computer access and models;
- a map of Flow 2.1.3's code.

This file keeps the findings the plan in [PLAN.md](PLAN.md) rests on, with their sources.
- **UNVERIFIED:** a claim the agents could not confirm from a primary source.
- **Model names and benchmark numbers** come from vendor pages read on 2026-11-16 and change monthly. The app must not hard-code them (see PLAN.md, P1.6).

## 1. The Pi harness

- **What it is.**
  - Pi is a minimal coding-agent harness by Mario Zechner, MIT licensed ("Copyright (c) 2025 Mario Zechner").
  - On 2026-05-07 it moved from `badlogic/pi-mono` to [earendil-works/pi](https://github.com/earendil-works/pi), and npm moved from `@mariozechner/*` to `@earendil-works/*` ([pi.dev news](https://pi.dev/news/2026/5/7/pi-has-a-new-home)).
  - 1.0 shipped 2026-10-01 ([post](https://earendil.com/posts/pi-1-0/)). The latest release is 1.5.2 (2026-11-10), about one release every four days.
  - It needs Node 22.19 or newer. It is TypeScript.
- **The loop** ([agent-loop.ts](https://raw.githubusercontent.com/earendil-works/pi/main/packages/agent/src/agent-loop.ts), [agent README](https://raw.githubusercontent.com/earendil-works/pi/main/packages/agent/README.md)):
  - There are two loops. The inner loop runs model call → tools → model call while the model asks for tools or steering messages wait. The outer loop takes queued **follow-up** messages once the agent would otherwise stop.
  - **Steering** messages are injected after the current tools finish, before the next model call.
  - Hooks: `transformContext`, `prepareRequest`, `beforeToolCall` (block, with a reason), `afterToolCall` (patch the result), `finishTurn` (end), `prepareNextTurn`.
  - There is no turn limit: the loop "loops until the agent says it's done".
- **Events.** `agent_start`, `turn_start`, `message_start/update/end`, `tool_execution_start/update/end`, `turn_end`, `agent_end`. The session layer adds `agent_settled`, `queue_update`, `compaction_start/end` and `auto_retry_start/end`.
- **Tool calls.**
  - Each call is validated against its schema before it runs, and an unknown tool comes back to the model as an error result.
  - By default the calls in one batch run in parallel; results come back in source order.
  - A tool's result has two parts: `content` goes to the model, `details` goes to the UI.
- **Tools.** The defaults are `read`, `write`, `edit` and `bash`; `grep`, `find`, `ls` and `powershell` are opt-in.
  - `read`: 2000 lines or 50 KB, with an offset hint to read on.
  - `bash`: keeps the tail of the output, puts the full output in a temp file, and kills the process tree on abort.
  - `edit` takes a list of `{oldText, newText}`. Each match is made against the **original** file, must be unique, and may not overlap another. Matching is exact first, then fuzzy (NFKC, trailing whitespace, smart quotes). It keeps BOM and CRLF, and it tolerates malformed arguments from weak models ([edit.ts](https://raw.githubusercontent.com/earendil-works/pi/main/packages/coding-agent/src/core/tools/edit.ts)).
  - `powershell` runs with `-NoProfile -NonInteractive` and forces UTF-8.
- **System prompt.** Short and in sections: preamble, tools, rules, project context (`AGENTS.md`, `CLAUDE.md`), skills, cwd. The 2025 version was under 1000 tokens ([design post](https://www.mariozechner.at/posts/2025-11-30-pi-coding-agent/)).
- **Sessions.** A JSONL tree in which every entry has an `id` and a `parentId`; you can fork and resume.
  - **Compaction** starts when context exceeds the window minus a reserve (16k by default). It keeps the last 20k tokens verbatim and never splits a tool call from its result.
  - The summary has fixed sections (Goal, Constraints, Progress, Key decisions, Next steps, Critical context) plus lists of files read and changed ([compaction.md](https://raw.githubusercontent.com/earendil-works/pi/main/packages/coding-agent/docs/compaction.md)).
- **Extensions.** TypeScript modules subscribe to events (`tool_call` can block or change input, `tool_result` can patch it, `before_agent_start` can change the prompt) and can register tools and commands.
  - Sub-agents, plan mode, to-dos and permission gates are left out by design, and live in example extensions instead.
  - MCP is built in from 1.0.
- **Safety.** None by design: "YOLO" only, no permission system and no sandbox. Pi says to run it in a container ([security.md](https://raw.githubusercontent.com/earendil-works/pi/main/packages/coding-agent/docs/security.md)). This is the gap Flow already fills.
- **Embedding.**
  - Pi has an RPC mode (JSONL on stdin and stdout) and an SDK.
  - Embedding Pi is possible in two ways:
    - Electron's `utilityProcess` runs Node inside Electron and talks over a MessagePort; only its stdin is limited to `"ignore"` ([Electron](https://www.electronjs.org/docs/latest/api/utility-process)).
    - Flow starts its backend with `child_process.spawn`, so a separate `node.exe` could be started the same way.
  - The real costs are elsewhere:
    - shipping Node and Pi's packages;
    - a second set of providers;
    - every Python tool, approval and research call crossing a process boundary;
    - Pi's start-up ping to pi.dev unless it runs offline;
    - the downloads of `rg` and `fd` on first use (UNVERIFIED).
- **Ideas from other harnesses:**
  - From Claude Code: stop conditions on turns and money; parallel reads but sequential writes.
  - From Codex: a multi-file patch format.
  - From Aider: a ranked repository map, and whole-file edits for tiny models.
  - From SWE-agent: lint-on-edit.
  - From OpenHands: one typed event stream as the source of truth.

## 2. Cowork-style UX and research in chat

- **Anthropic made the same move Flow is planning.** On 2026-09-16 it merged Chat and Cowork into one "Claude", leaving two modes, Chat and Code ([blog](https://claude.com/blog/cowork-is-now-claude), [support](https://support.claude.com/en/articles/16761823)). You no longer pick a mode first: "Ask Claude for what you need, and it can decide which tool to use."
- **Folders and safety guidance.** Folders are granted as "Trusted folders", and the agent sees only those.
  - Claude always asks before permanently deleting files, in any mode.
  - The safety guidance: use a dedicated folder, keep backups, stay close to tasks that move money or send messages ([safety](https://support.claude.com/en/articles/13364135-use-claude-cowork-safely)).
- **Permission modes.** Ask before acting, Auto (each action screened), and Act without asking. Each connector tool can be set to Always allow, Needs approval or Blocked ([get started](https://support.claude.com/en/articles/13345190-get-started-with-claude-cowork)).
- **Layout at launch.**
  - Sidebar with "New task" and a list of tasks.
  - A right rail with Progress (a step checklist; "Steps will show as the task unfolds"), Artifacts (generated files) and Context (folders, connectors, files in use) ([Simon Willison](https://simonwillison.net/2026/Jan/12/claude-cowork/)).
  - Today the composer has a "+" menu (files, connectors, Research), a permission-mode selector, and a model, effort and thinking menu.
- **Research in chat.**
  - "+" → Research turns it on, shown by a marker under the box ([support](https://support.claude.com/en/articles/11088861-using-research-on-claude-ai)).
  - It searches several times, each search building on the last. It typically takes 5–15 minutes and at most 45, and writes a cited report.
  - Users report that links are lost when the report is exported.
- **Patterns elsewhere:**
  - Editable research plans before a run (ChatGPT, Gemini).
  - The report in a side panel (Gemini Canvas).
  - Live browser view and replay (Manus).
  - Approval before a purchase or a login (Perplexity Comet).
  - Arguments you can edit in the tool-approval dialog (LM Studio).
  - Per-tool Always allow / Ask / Never (Goose).
  - One model menu for local and cloud models (Jan).
- **Pitfalls users hit:**
  - Surprise usage.
  - Destructive file actions: an 11 GB deletion (UNVERIFIED); `cp -r` then `rm` on iCloud placeholder files; deleting a task to stop it deleted its files.
  - A file-stealing prompt injection within days of launch ([The Register](https://www.theregister.com/2026/01/15/anthropics_claude_bug_cowork/)).
  - Not knowing when a task had started.
  - A panel that opens by itself.
  - Local sessions dying when the PC sleeps.
- **Rule for Flow:** copy patterns, not names, logos or styling. Flow's own words are **Workspace**, **Outputs**, **Activity**, **Access** and **Extensions**.

## 3. Connectors

| Service | API and auth | Scopes | Burden on the owner | Verdict |
|---|---|---|---|---|
| **Outlook** mail and calendar | Microsoft Graph. MSAL public client: WAM broker on Windows, `http://localhost` loopback as the fallback, `/common` for personal and work accounts ([MSAL desktop](https://learn.microsoft.com/en-us/entra/identity-platform/scenario-desktop-app-configuration)). Entra's form refuses an http redirect on `127.0.0.1`; it takes `http://localhost` and ignores its port ([redirect URIs](https://learn.microsoft.com/en-us/entra/identity-platform/reply-url)) | `Mail.Read`, `Mail.ReadWrite`, `Mail.Send`, `Calendars.ReadWrite`, `offline_access`. Delegated, no admin consent ([Mail.Send](https://graphpermissions.merill.net/permission/Mail.Send)) | Free: an Entra app registration and publisher verification, which needs a Partner Program account and a domain ([publisher verification](https://learn.microsoft.com/en-us/entra/identity-platform/publisher-verification-overview)) | **First.** One shared client ID |
| **Teams** | Same Microsoft Graph app | `Chat.Read` and `ChatMessage.Send` need no admin consent; channel reads (`ChannelMessage.Read.All`) need admin consent. **Personal accounts are not supported** | As Outlook | Second: chats first, channels behind an admin-consent note |
| **Slack** | Web API, OAuth v2 with **PKCE** (generally available 2026-03-30). With PKCE on, `http://localhost:PORT` counts as a desktop redirect; no client secret; refresh tokens last 30 days ([PKCE](https://docs.slack.dev/authentication/using-pkce)) | User scopes: `search:read`, `*:history`, `*:read`, `users:read`, `chat:write` | The API Terms forbid commercial distribution outside the Marketplace; unlisted apps get 1 request a minute on history ([terms](https://slack.com/terms-of-service/api), [limits](https://docs.slack.dev/changelog/2025/05/29/rate-limit-changes-for-non-marketplace-apps)) | **Bring your own app** from a manifest Flow generates (5 minutes). It counts as an internal app, so full rate limits apply |
| **Gmail** | Gmail API. Desktop client, `127.0.0.1` loopback, PKCE ([native apps](https://developers.google.com/identity/protocols/oauth2/native-app)) | Reading mail always needs a **restricted** scope (`gmail.readonly`, `gmail.modify`) ([scopes](https://developers.google.com/workspace/gmail/api/auth/scopes)) | A shared client needs restricted-scope review (about 6 weeks) and a CASA assessment every year. In testing mode, tokens expire after 7 days ([testing](https://support.google.com/cloud/answer/15549945)). Limited Use rules apply: no training, an explicit prompt-injection protection, and a published disclosure ([policy](https://developers.google.com/workspace/workspace-api-user-data-developer-policy)) | **Bring your own client ID** with a guided setup (15–20 minutes). Consider a shared client only if demand pays for CASA |

- **MCP.**
  - The spec is at version 2026-07-28; HTTP transports use OAuth 2.1 with Protected Resource Metadata and PKCE ([spec](https://modelcontextprotocol.io/specification/latest/basic/authorization)).
  - Python SDK `mcp` 2.3.0 supports Python 3.14 ([PyPI](https://pypi.org/project/mcp/)).
  - Official servers: Gmail MCP is a developer preview with no send tool; Slack MCP admits only Marketplace or internal apps; Microsoft's Work IQ MCP is for work tenants only.
  - **Conclusion:** build the four connectors natively, and add a general MCP client for anything else.
- **Libraries.**
  - `msal` is 132 kB and `slack_sdk` is 334 kB with no dependencies.
  - Avoid `google-api-python-client` (17 MB of discovery documents) and `msgraph-sdk` (29 MB). Use `httpx` with google-auth or plain OAuth instead.
- **Token storage.** Windows Credential Manager holds at most 2,560 bytes, too small for token caches. So the backend keeps an encrypted vault whose key is protected by DPAPI, and tokens never reach the renderer.
- **Rules for sending.**
  - Send, post, reply, delete and calendar invitations always need approval.
  - The approval covers the exact final payload, is used once and expires.
  - Any edit cancels it. Nothing is sent from an offline queue.

## 4. Safe computer access

- **Path traps on Windows:**
  - prefix-match and symlink escapes (CVE-2025-53109/53110 in Anthropic's own filesystem MCP server, [Cymulate](https://cymulate.com/blog/cve-2025-53109-53110-escaperoute-anthropic/));
  - 8.3 short names that get past deny rules;
  - UNC paths that leak NTLM hashes ([VerSprite](https://versprite.com/blog/ai-development-plugin-security-risks/));
  - `\\?\` paths, device names (`CON`, `NUL`), `:` alternate data streams, and trailing dots or spaces ([naming rules](https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file)).
  - The fix: canonicalise through an opened handle, check against the granted roots, and check again at open.
- **Sandboxes on Windows:**
  - **Claude Code** has no native Windows sandbox; it uses WSL2 ([sandboxing](https://code.claude.com/docs/en/sandboxing)).
  - **Codex** uses restricted tokens and ACLs, or MXC ([Codex](https://learn.chatgpt.com/docs/windows/windows-sandbox)).
  - **Microsoft Execution Containers (MXC)** reached general availability on Windows 11 on 2026-10-07, with a Node SDK. It is OS-enforced file and network policy, not a VM. Support on Windows Home is UNVERIFIED ([Windows Report](https://windowsreport.com/microsoft-execution-containers-mxc-is-now-generally-available-on-windows-11/)).
  - **Windows Sandbox** is not available on Home.
  - **Job objects** limit resources and kill on close, but do not isolate files.
- **Undo.**
  - Claude Code's checkpoints miss changes made by shell commands ([checkpointing](https://code.claude.com/docs/en/checkpointing)). Gemini CLI keeps a shadow git repository outside the workspace ([Gemini](https://geminicli.com/docs/cli/checkpointing)).
  - Deletes go to the Recycle Bin (`IFileOperation`, as `send2trash` uses it).
- **Browser.**
  - Chrome 136 and later ignore remote debugging on the default profile, so agents use a separate profile ([Chrome](https://developer.chrome.com/blog/remote-debugging-port)).
  - Attaching to the user's real browser needs an explicit opt-in.
- **GUI computer use.**
  - Frontier cloud models now beat humans on OSWorld. Windows is harder: about 61% against a human 74.5% (secondary source).
  - Small local vision models are improving (a 4B model reports 66% on OSWorld-Verified, self-reported).
  - **Verdict:** a Labs feature at most, opt-in, with a per-app allowlist. Not in 3.0's default build.
- **Prompt injection.** It is not solvable by filtering: adaptive attacks broke 12 published defences ([arXiv 2510.09023](https://arxiv.org/abs/2510.09023)). The 2026 consensus is to contain it by design:
  - avoid the "lethal trifecta" of private data, untrusted content and a way to send ([Willison](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/)), or allow at most two of the three (Meta's "Rule of Two");
  - plan with a privileged model and read untrusted text with a quarantined one (CaMeL, [arXiv 2503.18813](https://arxiv.org/abs/2503.18813));
  - mark untrusted text with random delimiters (spotlighting);
  - block deterministic exfiltration channels such as markdown image URLs;
  - require a human approval to send ([MSRC](https://www.microsoft.com/en-us/msrc/blog/2025/07/how-microsoft-defends-against-indirect-prompt-injection-attacks)).

## 5. Models

- **Ollama's default context depends on VRAM:** 4K under 24 GiB, 32K at 24–48 GiB, 256K at 48 GiB or more. Ollama recommends at least 64K for agents ([docs](https://docs.ollama.com/context-length)).
- **Overflow is silent:** Ollama drops the **start** of the prompt, which holds the system prompt and the tool schemas (secondary source). So Flow must set `num_ctx` on every request and tell the user when context is cut.
- **Small models do better with fewer tools.** Stay under about 20 tools, and offer fewer still to small models ([MSR](https://microsoft.com/en-us/research/blog/tool-space-interference-in-the-mcp-era-designing-for-agent-compatibility-at-scale)).
- **Reported strong local agent models** (re-check before release): the Qwen 3.5–3.8 families (4B–35B), `gpt-oss:20b`, `devstral-small-2`, `glm-4.7-flash`, Gemma 4, Granite 4.
- **OpenRouter.** Auto Exacto routes tool calls to providers with low tool-call error rates. Send `require_parameters: true` with tools, and `data_collection: "deny"` for privacy ([routing](https://openrouter.ai/docs/guides/routing/provider-selection)).

## 6. Flow 2.1.3 today: what carries over

| Area | Lines | Notes |
|---|---|---|
| backend `app/` | 55,055 | `ws.py` 4,586; `api_v1.py` 2,518; `agent/loop.py` 1,541; `research/engine.py` 1,868 |
| backend tests | ~35,000 | 152 files, about 1,484 test functions |
| frontend | ~37,000 | 12.6k of it CSS; 98 Vitest files, about 720 cases |
| e2e | 3,734 | 15 specs, about 49 tests |

- **The loop.** `AgentLoop._run_turn` (`agent/loop.py:1041-1487`) already has:
  - steering (Code only);
  - compaction at 80%;
  - parallel read-only tools;
  - a repeat guard, stuck detection and a circuit breaker;
  - max-token continuation.
- **Missing compared with Pi:**
  - a follow-up queue (a busy chat is refused at `ws.py:3959`);
  - named hook points (hooks are ad-hoc callbacks on `ToolContext`);
  - steering in Chat;
  - extensions.
- **Research** already yields the same agent events, is chosen per prompt (`PromptMessage.research`), and routes to chat, evidence or research. But its state is built only when the socket opens in research mode (`ws.py:3298`, `3636-3718`).
- **Chat already has tools:** `web_search`, `fetch_page`, `search_documents` and `recall_memory`. It has no folder, shell, sandbox or checkpoints.
- **Reusable as they are:**
  - the code tools (`tools/code/*`) and the command policy (`policy.py`, `shell_parse.py`);
  - `protected.py`, shadow-git checkpoints, `job.py` and the Docker sandbox;
  - the keyring (`settings/secrets.py`), the `credential_refs` table, approvals (`ws.py:1698`) and the audit log.
- **The mode is spread across:**
  - `sessions.mode`;
  - `projects.origin_mode`;
  - the usage aggregates;
  - the frontend routes `/coding|research|chat`;
  - the mode lists in `ModeSwitcher`, `WorkflowLanding` and `CommandPalette`;
  - ADR-060's mode colours;
  - about 40 e2e cases that assume `/research/*`.
