# Flow 3.0 UX specification

**Status:** Phase 0 of [PLAN.md](PLAN.md), 2026-11-16; revised 2026-12-08 for the two modes **Work | Code** and Work's apps (computer use, the browser, MCP connectors); revised 2026-12-20 for the shell as built in ADR-074 (no opening page, a calm default theme, one ＋ in the composer, the Steps · Outputs · In use rail). Every new control in Phases 2–5 is built from this file, once, in this design.

Where this file still describes something not yet built, the text says **(later)**.

**Builds on:** 2.1.3 as it ships (the [Flow-video screenshots](../../../Flow-video/images/screens/)), the decisions in PLAN.md D2, D3 and D6, and the research in [RESEARCH.md](RESEARCH.md) §2.

## 1. Principles

1. **Say what is happening, always.**
   - Every task shows its state: idle, working, waiting for the model, needs you, done, failed, stopped or interrupted.
   - Every step shows what it touches.
   - Users said they could not tell when a task had started, so a task that starts says so in the conversation.
2. **Never surprise.**
   - Nothing is sent, deleted for good, run outside a granted folder, or sent to the cloud without the user seeing it first.
   - Panels never open by themselves in the middle of reading.
3. **Local first, and visibly so.** Every task shows where it runs, on this device or in the cloud, and what that has cost.
4. **Slow is fine; silent is not.** A 2B model on a CPU takes time, so each wait is named ("Loading model", "Reading 3,200 tokens") and offers one way out.
5. **One way to do each thing.**
   - One approval card design.
   - One composer.
   - One right rail.
   - The shortcut and command-palette entry for an action do the same thing.
6. **Flow's own look.** Copy patterns, never looks (trade dress rule, §11).

## 2. Words

| Use | Not |
|---|---|
| **Work** (the mode); a **task** (one item in it) | Chat, conversation (in UI strings) |
| **Code** (the mode); a **session** | |
| **New task** / **New session** | New conversation, New chat |
| The **new-task screen** (what Flow opens on) | Home, landing, start page |
| **All tasks** / **All sessions** (the full list, with search and bulk delete) | History, Archive |
| **Steps** (the plan and what ran) | Progress |
| **Outputs** (files made or changed, reports) | Artifacts |
| **In use** (folders, instructions, skills, connectors, model) | Context |
| **Activity** (the undoable log) | |
| **Access** (folders the agent may use) | Permissions |
| **Extensions** (connectors and skills) | Integrations, plugins |
| **Needs you** (an approval or question waiting) | |
| **Runs on this device** / **Runs in the cloud** | local/remote |
| **Apps** (the user's own programs Flow may look at or act in) | windows, processes |
| **Look** / **Look and act** (an app grant) | read, control |
| **Take over** (the user does a step themselves) | manual mode |
| **Apps & connectors** (MCP servers, Outlook, Teams) | integrations, plugins |

"Research" stays as a word for what Work does. It is never a mode: a task researches when Research is Standard or Deep (chosen from the composer's ＋, or from a research suggestion on the new-task screen).

## 3. App shell

```
┌ Sidebar 264 px ──────┬ Tidy my Downloads              ⌕  ⚙  ⊟ ─────────────────┬ Rail 360 px ────────┐
│ ≋ Flow           ⇤   │                                                         │ Steps│Outputs│In use│
│ ┌──────────────────┐ │                                                         │ ☑ Look at the files │
│ │  Work  │  Code   │ │      (conversation column, max 760 px, centred)          │ ◐ Sort by type      │
│ └──────────────────┘ │                           ┌───────────────────────────┐ │ ○ Report            │
│ ＋ New task   Ctrl N  │                           │ Tidy my Downloads by type │ │                     │
│ ⌕ Search projects…   │                           └───────────────────────────┘ │ What ran            │
│ ☰ All tasks          │   Read 2 files · 1 search ›                             │  Read Downloads\    │
│ ⧉ Extensions         │   answer text, no box                                   │                     │
│ PROJECTS ˅        ＋  │                                                         │                     │
│ RECENTS              │ ┌───────────────────────────────────────────────────┐   │                     │
│  Tidy my Downloads   │ │ Reply, or steer the work…                         │   │                     │
│        Needs you     │ │ ＋ [Web: Auto ˅] [Thinking]   ● qwen3.5:9b · local ↑│   │                     │
│  Q3 report draft ⚗   │ └───────────────────────────────────────────────────┘   │                     │
│  ● qwen3.5:9b        │                                                         │                     │
│    On this device ·  │                                                         │                     │
│    ready      [Test] │                                                         │                     │
│ ⛨ Audit   ⚙ Settings │                                                         │                     │
└──────────────────────┴─────────────────────────────────────────────────────────┴─────────────────────┘
```

**There is no opening page** (ADR-074). Flow opens on a new task. `/`, `/work` and `/audit` go to `/work/new` (Audit opens over it); `/coding` goes to `/coding/new`. Ctrl+1 / Ctrl+2 still return to each mode's last task. An unknown address shows "Nothing here" with **Start a new task**.

**Sidebar** (from 2.1.3's `SessionSidebar`, changed):
- **Mode switch: Work | Code.** A two-segment control (Ctrl+1 / Ctrl+2). The home button and the Chat and Research segments are removed. The 2.x routes `/chat/…` and `/research/…` open in Work (`/research/new` starts a task with Research on).
- **New task / New session** (Ctrl+N).
- **Search:** a field that filters Projects and Recents as you type. Ctrl+K opens the command palette.
- **All tasks / All sessions:** the full list in the centre (`?view=tasks`), with search, select all and bulk delete. It replaces the old mode home's list.
- **Extensions:** opens Settings → Extensions (§9).
- **Projects** as today (ADR-041/059). A project also holds **default folder grants** and **instructions** (§8.4).
- **Recents.** Each row shows the title (research tasks carry a small flask mark) and keeps the row actions as today. The mode badges are gone: the switch already says which mode you are in.
  - **The status line** says what a task is doing, or how its latest run ended when it did not finish (`lib/runStatus.ts`; the Task Center uses the same words):

  | Mark | Status line | When |
  |---|---|---|
  | ● (accent) | Needs you | a run waits on an approval |
  | ● (pulsing) | Working | a run is under way |
  | ● (red) | Failed | the latest run failed |
  | — | Stopped | the latest run was stopped |
  | — | Interrupted | a restart cut the latest run short (`backend_restarted`), which is not the task's fault |
  | — | Rebind required | a 2.x conversation with no current model |

  - **A finished task shows no status.** "Done" on every row is noise; the list stays a list of titles.
  - **Not shown:** "Working · step 3" and "Waiting for the model". A run record keeps no step number, and its planning state covers the whole time the model streams an answer, so either would be a guess.
  - **Needs you** rows sort to the top of Today.
- **(later) Outputs.** A library of every file made or changed and every report, across tasks, filterable by type.
- **Footer:**
  - the **runtime row**: the default model, its state ("On this device · ready", "Not running", …) and **Test**; clicking the row opens Settings → Models;
  - **Audit** and **Settings**, side by side.

**Top bar:**
- **The title** of the task ("New task" / "New session" until it has one), with a flask mark for research tasks. Inside a project it is a breadcrumb: project › title.
- **Using chip** (Work, while Flow acts in an app or the browser): `Using Notepad ■`. ■ stops this task, like the composer's Stop; the stop key (§10) stops everything.
  - The chip opens a popover: where each step ran, which data went to the cloud, and the connector consents (PLAN D5).
- **Search** (the palette), the task's settings and export, and the **side panel** toggle ⊟.
- **Code only:** the command reach badge (how far a command can reach; opens workspace settings) and the code map.
- **Removed:** the back button (there is no mode home to go back to), the mode badge, and the permission picker, which moved into Code's composer (§4.2).
- **Not in the top bar:**
  - a runs-on chip: the model chip in the composer and the runtime row already say where a task runs;
  - **Cost:** usage and cost left the conversation for **Settings → Usage** (2026-10-25), and the top bar keeps to that.
- **(later)** the Activity toggle ▤.

**Right rail** (replaces `ArtifactPanel`'s per-mode tabs; labelled "Task details"):
- **Three tabs: Steps · Outputs · In use.** Code adds **Changes** (once there is a checkpoint), **Files** and **Graph** after them. The terminal stays as Code's bottom panel.
  - **Steps:** the plan as a checklist, then **What ran** (the tool trace).
  - **Outputs:** the canvas, the research report and its sources. With more than one, a small second row of tabs picks between them. Empty: "Nothing made yet".
  - **In use:** the folder, then **Model and tools** (the capability chips and search adapters, shown once a model is connected), then the Library. The capability strip above the conversation is gone.
- **Opening and closing:**
  - It opens once, by itself, the first time a task produces a plan or an output. It never opens again by itself in that task, and never on a compact window.
  - Its width is remembered per mode, so Code's wider tab row does not inherit Work's width.
  - **Ctrl+.** toggles it ("Toggle the side panel", configurable in Settings → Shortcuts), as in §10. It was Ctrl+Shift+I, which browsers use for their developer tools.
- **Width:** 34% of the window in Work and 40% in Code by default; resizable.
- **On narrow windows** (< 1100 px) it becomes an overlay sheet.

## 4. Work

### 4.1 The new-task screen (what Flow opens on)

```
                            [Flow mark]
            Good evening. What should we work on?

   ┌──────────────────────────────────────────────────────────┐
   │ Ask, or describe a task…                                  │
   │ ＋                              ● qwen3.5:9b · local    ↑ │
   └──────────────────────────────────────────────────────────┘
   [Think through a decision]  [Research a topic, with sources]
   [Draft some writing]        [Compare approaches]
```

- **It is the same screen as a task,** not a separate page: the composer sits in the middle while the task is empty and docks to the bottom after the first message. Typing and focus carry over.
- **The greeting** follows the time of day. A research draft asks "What should we research?"; with no model ready it says "Connect a model to begin".
- **Suggestions** are short, safe sample tasks, one set per mode. A research suggestion turns Research on and fills the box.
- **Code** adds a **Working in** line above its suggestions: the folder and branch, with **Change folder** (or **Open a folder…** when none is chosen).
- **Model not ready** replaces the suggestions with one card (`ModelSetupCard`) that says why and offers the fix (§7):
  - Ollama not answering: "Ollama isn't answering", **Start Ollama** (the check starts the server first when Settings allows it; otherwise **Check again**) and **Use a cloud model**;
  - never checked: "Check qwen3.5:9b before the first task", **Check the model**;
  - OpenRouter with no key: "OpenRouter needs an API key", **Add the key**;
  - another provider that failed its check: **Check again**;
  - nothing chosen: "No model is ready yet", **Set up a model**.
  - A failed check puts its reason in the card. The workbench's model banner shows only once a task exists.
- **(later)** Work's "Working in: Downloads (Edit) · change" line. A Work task has no folder of its own: it is granted folders one by one, through the approval card, while it runs. Choosing one before the task starts needs a backend way to grant a folder ahead of time.

### 4.2 Composer

- **Text box:** "Ask, or describe a task…". While working: "Reply, or steer the work…".
- **Row:**
  - **＋** ("Add files and options") opens one panel, as built:
    - **Attach files**;
    - **Research:** Off / Standard / Deep (choosing one closes the panel);
    - **Format** of the research report, in a research task;
    - **Web search:** Off / Ask / Auto (ADR-057);
    - **Thinking,** a switch, when the model supports it.
    - **(later)** Add a folder… (it needs the same ahead-of-time folder grant as Work's "Working in" line, §4.1), Connectors ▸ (each connected account, on/off) and Skills ▸.
  - **Active chips** follow ＋, and only for settings that are not on their default. As built, a chip opens its own menu to change or turn the setting off, instead of an ×:
    - **Thinking**, when on;
    - **Web search**, when not Ask;
    - **Research** and its options, in a research task while nothing is running;
    - **(later)** `Downloads · Edit`, one per folder granted to this task, and `Outlook`.
  - **Code only: the approval picker** ("How the agent may act": Ask / Plan / Edit / Auto, and Full auto only when it is already on). It moved here from the top bar, so the choice sits beside Send. On a new session, before the first message, it shows the mode the session will start in, read only (dashed), because there is no session yet to change. Work has no picker: Work asks (Settings → Permissions & sandbox sets the default).
  - **Model button** (§4.7).
  - **Send ↑.** While working it becomes **Stop ■** (Esc). With text typed while working, it is Send again: that steers, and Stop moves beside it.
- **Keys:**
  - **Enter** sends. While working it **steers** (goes in after the current step).
  - **Alt+Enter** queues a **follow-up** that runs after this task, as its own run.
  - **Shift+Enter** inserts a new line.
- **Queued messages** show as a strip above the box: `Queued: "Then email it to Sam" [Edit] [×]`.

### 4.3 The conversation during a task

**Task start.** The first step of a task inserts one line under the user's message:
`Working on it · 3 steps planned · [Steps]`.

**Tool rows.** Grouped exactly as 2.1.3 does ("Read 2 files · 2 code searches ›"). Each row is expandable, and every row names its target.

**Approval card** (inline, at the point it happens, mirrored at the top of Steps):

```
┌ Needs you ─────────────────────────────────────────────────────────┐
│ Move 38 files                                     [Write · Undoable]│
│ From  Downloads\  →  Downloads\Images\, \Documents\, \Installers\   │
│ ▸ Show all 38                                                      │
│ Why: you asked "tidy my Downloads by file type".                    │
│ [Allow]  [Allow for this task]  [Deny…]                (Alt+A/Alt+D)│
└────────────────────────────────────────────────────────────────────┘
```

- **Header:** a verb plus an object, and **risk tags**: Read · Write · Undoable / Cannot be undone · Network · Sends outside · Command · Outside your folders.
- **Body:**
  - the exact target or arguments, editable where safe (paths, a command's arguments, a message body);
  - **Why**, quoting the user's request, or for an action prompted by untrusted content: `Suggested by: email from a@b.com — "…"` (the source shown).
- **Buttons:**
  - **Allow**;
  - **Allow for this task** (not offered for commands or sends);
  - **Always allow** (only for tools and prefix rules, never for sends);
  - **Deny…**, which takes an optional reason that goes to the agent.
- **Batch card.** Same-kind actions come together: "Rename 30 files", with a checkbox list and **Allow selected**.
- **Queue.** When several are waiting: "2 more waiting", in order. Approving one shows the next in place.
- **When the window is not focused:** a Windows notification ("Flow needs you: Move 38 files") and a taskbar flash.
- **Expiry.** "This request expired; the step was skipped." The agent is told.

**Grant card** (the agent asks for a folder):
```
┌ Needs you ─────────────────────────────────────────────┐
│ Use a folder?                                           │
│ Flow wants Edit access to  C:\Users\…\Downloads         │
│ Why: to sort the files you asked about.                 │
│ Level: (•) Edit  ( ) Read only  ( ) Edit + Commands     │
│ [Allow for this task]  [Choose another folder…]  [No]   │
└─────────────────────────────────────────────────────────┘
```

**Research card** (inline, collapsible; PLAN D2):
```
┌ Research · Deep ───────────────────────────── 2:14 ─┐
│ ✓ Plan (4 questions)   ◐ Searching · 18 sources      │
│ ○ Reading               ○ Writing                    │
│ [Steer…]  [Write now]  [Stop]                        │
└──────────────────────────────────────────────────────┘
```
- When it finishes, it collapses to "Research · 23 sources · report" with **[Open report]**, which opens Outputs.
- Citations stay as today's numbered links, and hover shows the snippet.

**Completion card** (after a multi-step task):
```
Done · 4 steps · 1 m 52 s · on this device
Changed 38 files in Downloads  [Review]  [Undo all]
Made: Downloads-summary.docx  [Open]  [Show in folder]
```

**Stopped card:** "Stopped at step 3 of 5 · 12 files changed · [Review] [Undo all] [Resume]". Stopping never deletes anything.

**Interrupted card:** "This task was interrupted (the app closed or the PC slept) · [Resume] [Review]".

### 4.4 Steps tab

- **The plan as a checklist:**
  - ○ pending, ◐ active (with a timer), ✓ done, – skipped (with reason), ✕ failed (with reason).
  - Failed or skipped steps are never hidden.
- **Under the active step,** its tool rows, expandable to full arguments and output (`details`).
- **Pinned on top:** waiting approvals (mirrors).
- **Queued follow-ups** at the bottom.

### 4.5 Outputs tab

- **Files this task created or changed** (with **Diff**), and **reports**.
- **Each row:** name, folder, size, made or changed, [Open] [Show in folder] [Diff].
- **Preview** for docx, xlsx, pptx, pdf, images and Markdown. Office previews are text and table renders, not full fidelity.

### 4.6 In use tab

- **Folders:** each with its level and [Change] [Remove].
- **Instructions loaded,** with their file paths. Untrusted ones are marked and can be [Trust] or [Ignore].
- **Skills loaded.**
- **Connectors in use,** with their cloud consent.
- **Apps in use:** each app granted to this task (Look / Look and act), and Flow's browser when it is open.
- **Model:** where it runs, tokens/s, and a **context meter** (used / window; "cut" when Ollama cut the prompt).
- **Taint notice,** when present: "This task has read outside content (2 emails, 1 web page, a window). Sending, commands, typing text you did not write and new websites will ask first."

### 4.7 Model menu

- **Grouped "On this device" and "Cloud".**
- **Each model shows badges:**
  - Tools ✓ / ✕ (from the probe);
  - Vision;
  - context (e.g. 32K);
  - speed (tokens/s measured here);
  - the size on disk for local models.
- **Recommended** is marked from `catalog.json`.
- **Models that failed the probe** say "Limited: can't use tools reliably", with a link.

### 4.8 Computer use

Work can look at and act in the user's own apps through Cua Driver (PLAN §3). It is **off until turned on** in Settings → Access → Apps, and works on Windows only. There is no VM: Flow's permission layer is the boundary.

- **What the model gets:** `computer_apps` (open windows; the titles of apps not shared with Flow are hidden), `computer_look` (one window's elements and a state id; a screenshot only when asked) and `computer_act` (click, type, key, scroll, focus, open an app, on an element from the latest look).
- **App grant card** the first time Flow wants an app: "Let Flow look at Notepad", with **Look** or **Look and act**, for **this task** or **always**.
- **Risk classes** decide each step:

  | Class | Example | Rule |
  |---|---|---|
  | Look | read a granted window | allowed; the task becomes tainted |
  | Act | click, scroll, focus | allowed with Look and act; otherwise asks |
  | Type | typing text | asks, showing the text, when the task is tainted and the user did not write it |
  | Consequential | Send, Submit, Delete, Pay, Install, Sign in, Enter in a messaging app | always asks, with the element shown |
  | Never | Flow itself, terminals, password managers, Windows Security, Task Manager, credential prompts, elevated windows, password fields | refused |

- **Take over** is offered where Flow will not act (password fields, sign-in): the user does the step, then tells Flow to go on.
- **Indicator.** While Flow acts, an always-on-top strip says "Flow is using Notepad — Stop (Ctrl+Alt+Shift+S)" and the top bar shows the using chip. If the strip cannot be shown, Flow does not act (fail closed).
- **One task uses the screen at a time;** another shows "Waiting for the screen". A task stops after 150 actions, and when the window stops changing.

### 4.9 Browser

Flow's own browser: Edge with a profile of its own, so none of the user's sign-ins (Settings → Access → Browser; on by default, started only when a page is opened).

- **Tools:** `browser_open` (public http and https addresses only), `browser_look` (the page's elements with refs, its address and title) and `browser_act` (click, type, select, press, scroll, back).
- What a page says is data, never instructions; reading a page taints the task.
- **Signing in, buying, sending and submitting always ask.** Password fields are refused, and **Take over** lets the user sign in themselves.

## 5. Activity

Opened from the top bar (▤) or Ctrl+Shift+A. It shows every action in this task, newest first: time, verb, target, step, [Undo].

- **Undo** is offered per row and per turn ("Undo this turn").
- **Actions that cannot be undone** (sent mail, commands without a snapshot) show "Cannot be undone" in place of Undo.
- **Undo after the user changed the file** asks: "This file changed after Flow edited it. Undo anyway?"
- **Export** writes a CSV of the log.

## 6. Code

- **The 2.1.3 coding workspace moves in whole.** That covers Plan/Ask/Edit/Auto modes, Commands on/off, the Changes diff with Roll back turn and Revert file, Files, Graph, the terminal, checkpoints, @file and /commands. Its right-rail tabs follow Steps · Outputs · In use.
- **Steering and follow-up** behave as in Work (§4.2).
- **The approval card** has the same design as Work's. Code keeps its four permission modes (ADR-051).

## 7. States and recovery

| State | Shown as | One recovery action |
|---|---|---|
| Acknowledged | The message appears at once (< 100 ms) with a working dot | — |
| Loading the model | "Loading qwen3.5:9b (6.6 GB) into memory…" with a progress bar | Use a cloud model |
| Reading the prompt | "Reading 3,200 tokens…" | — |
| Streaming | Text, plus tokens/s in In use | Stop |
| Waiting for the model | Recents and title: "Waiting for the model (another task is using it)" | Run in the cloud |
| Ollama not running | Card | Start Ollama |
| Out of memory, or model unloaded | Card: "The model ran out of memory." | Try a smaller model |
| Context cut | Notice: "Older parts of this task didn't fit." | Retry with less context |
| Model can't call tools | Card after the probe or a parse failure | Use a cloud model / Ask mode |
| Stuck | "Stopped going round in circles" (ADR-061) | Steer, or Retry |
| Budget reached | "Reached this task's step / money limit" | Continue (+N steps) |
| Cloud error 402/429 | "OpenRouter: out of credit / busy" | Retry, or switch model |
| Folder unavailable | "Downloads isn't reachable (removed drive?)" | Choose folder |
| Interrupted | Card (§4.3) | Resume |
| Waiting for the screen | Status on the step: "Waiting for the screen: another task is using it." | Stop |
| Driver unavailable | The step fails: "Computer use is not available here." | Turn it on in Settings → Access → Apps |
| Indicator not shown | The step fails and nothing is done | Restart Flow |

## 8. Settings and onboarding

### 8.1 Settings sections

Settings → **Access** (new):
- trusted folders with levels;
- "Trust instructions in this folder";
- the bulk limits (20 files / 500 MB);
- the undo journal size (7 days / 5 GB);
- the Flow Workspace location.

The other sections:
- **Models:** as today, plus the probe results and catalog recommendations.
- **Access → Apps:** Computer use on/off, the one-time consent to send screenshots to a cloud model, the kept app and folder grants with Revoke, and the built-in blocklist with its reasons (read only).
- **Access → Browser:** Flow's own browser on/off.
- **Extensions → Apps & connectors:** §9.
- **Privacy:**
  - Local only / Local first / Cloud;
  - per-connector cloud consent;
  - OpenRouter data collection.
- **Approvals:** the default mode, and the per-tool Always / Ask / Block list.
- **Usage:** by activity (Work, Code, Research in Work).
- **Appearance, About & license:** as today. **Shortcuts** adds the **Stop key**, with a recorder.

### 8.2 Onboarding (new users)

1. **Welcome.** One sentence on what Flow is.
2. **Your computer.** RAM, GPU and Ollama detected, then the recommended model. [Download it] needs consent and shows its size. Or [Use a cloud model].
3. **Privacy:** Local only / Local first / Cloud.
4. **Workspace.** "Flow works in folders you choose." Create `Flow Workspace` (default), or choose one.
5. **Approvals:** Ask every time (default) / Auto-approve edits. Trusted is not offered here.
6. **Try one:** three safe sample tasks.

### 8.3 What's new (upgraders from 2.x, once)

Three cards:
1. "Research is now part of Work", with a picture of the chip.
2. "Work can use folders and apps you choose", covering Access and Ask mode.
3. "Your chats and research are in Work now."

### 8.4 Projects

- **A project holds:** instructions, pinned files, default folder grants for tasks in it, and the code repository for sessions.
- **New task inside a project** starts with those grants already shown as chips.

## 9. Extensions

Settings → Extensions → **Apps & connectors** has one switch for all of it (off stops every server at once), then two lists.

**MCP servers the user added** (a program on this computer, or a remote https server):
- **Add a server.** A program's exact command line is shown and confirmed before it first runs.
- **Check its tools** lists them; each tool's description and schema are pinned, and a later change pauses the server's tools until **Review changes**.
- **Sign in** for a remote server that needs it: the system browser opens, and the result is kept in Windows Credential Manager.
- Per server, **Use** and **Sending**; per tool, **Always / Ask / Block**. A tool that sends or changes things runs only with Sending on, and still asks.
- Work reaches the tools through `find_tools` and `use_tool`; a server starts only when a task needs one of its tools.

**Connectors built into Flow** (Outlook, Teams), run inside Flow. Each row shows:
- the service icon (generic, not the vendor's logo, unless their brand guidelines allow it);
- the account;
- the status: Connected / Reconnect needed / Off;
- whether **data leaves the device: yes**;
- the per-tool **Always / Ask / Block**;
- **Sending:** off by default; turning it on asks for the send scope.

**Connect flow:**
1. [Connect] opens the system browser.
2. The user signs in there.
3. The window shows "Connected as name@…".
4. **Gmail and Slack** first show the "use your own app" guide (PLAN D5) with copyable values.

**Skills list:** name, description, where from (added by you / found in folder, untrusted), [Enable] [Remove]. **Add skill…** picks a folder with a `SKILL.md`.

## 10. Keyboard shortcuts

| Keys | Action |
|---|---|
| Ctrl+1 / Ctrl+2 | Work / Code |
| Ctrl+N | New task / session |
| Ctrl+K | Command palette |
| Enter / Alt+Enter / Shift+Enter | Send or steer / Queue follow-up / New line |
| Esc | Stop |
| Ctrl+B | Sidebar |
| Ctrl+. | Side panel |
| Ctrl+J | Tool output (the side panel's Steps) |
| Ctrl+Shift+E | Collapse or expand searching and thinking |
| Alt+A / Alt+D | Allow / Deny the focused approval |
| Ctrl+/ | Shortcut sheet |
| Ctrl+Alt+Shift+S (configurable) | **Stop key:** stops every run, the desktop driver and the browser, from anywhere in Windows. Registered only while a run is active |
| **(later)** Ctrl+Shift+A | Activity |
| **(later)** Ctrl+Shift+R | Research: cycle Off → Standard → Deep |
| **(later)** Ctrl+Shift+M | Approval mode |
| **(later)** Ctrl+Shift+I | Model menu |

The palette lists every command with its shortcut. Ctrl+B, Ctrl+K, Ctrl+N, Ctrl+., Ctrl+J and Ctrl+Shift+E are configurable in Settings → Shortcuts; `shortcuts.spec.ts` checks the keys that are built.

## 11. Look and trade dress

- **Flow's own design:** its tokens and theme families (ADR-056), its mode colours (ADR-060), and the Inter / JetBrains Mono pairing it ships.
- **The default palette is calm and neutral** (ADR-074): an off-white ground (#f8f8f6) and near-white surfaces in light, warm charcoal (#1a1a19) in dark, hairline borders, a softer composer shadow and Flow's indigo accent. The palette before 3.0 stays selectable as **Flow classic** (Settings → Appearance), beside Aurora, Forest, Sand and Mono.
- **The user's own message** is a soft bubble on the right; the assistant's text has no box. The conversation column is at most 760 px, centred.
- **The research colour** marks research activity (the chip, the card), not a mode.
- **Not used:**
  - Anthropic's typefaces, its clay or orange palette, asterisk or starburst marks;
  - copied wording;
  - the words "Cowork", "Claude", "Artifacts" or "Dispatch" in any product string.
  - The same holds for other vendors' marks: connector icons are generic unless the vendor's brand rules allow its logo.
- **Status is never colour alone:** every status has an icon and text.

## 12. Accessibility

- **Live regions:**
  - approvals and "Needs you" in an **assertive** live region;
  - steps and streaming in a **polite** one, throttled to one update per 2 seconds.
- **The keyboard path** reaches every approval: Tab into the card, Alt+A or Alt+D.
- **Focus** returns to the composer after an approval.
- **Contrast:** 4.5:1 for text and 3:1 for icons and borders, in every theme.
- **Reduced motion:** no animated progress, only text.
- **Screen readers** hear where a task runs: "Runs on this device".
- **The responsive grid** is tested at 6 widths × 3 heights (as today). The rail becomes an overlay under 1100 px, and the sidebar collapses under 800 px.

## 13. Where each piece is built

| Piece | Phase | Replaces or extends |
|---|---|---|
| Composer Enter/Alt+Enter, queue strip | 1 | `Composer.tsx`, `store/session.ts` |
| Research chip, research card, Outputs report | 2 | `ResearchOptions`, `ResearchWorkspace` |
| Mode switch (two), routes, Recents status | 2 (switch), 4 (status) | `ModeSwitcher`, `SessionList`, `lib/modeMemory.ts` (`homeRedirect`). `WorkflowLanding` and `ModeHome` were removed (ADR-074) |
| New-task screen, All tasks, runtime row | UI redesign (ADR-074) | `Conversation.tsx` (empty state), `TaskListPage`, `RuntimeRow`, `SessionSidebar` |
| ＋ panel and active chips | UI redesign (ADR-074) | `ComposerMenu`, with the hooks `useThinkToggle`, `useWebSearchChoice`, `useResearchChoice`, `useResearchFormat` |
| Calm default palette, Flow classic | UI redesign (ADR-074) | `styles.css`, `styles/themes.css`, `store/theme.ts` |
| Approval card, grant card, batch card, notifications | 3 | the 2.1.3 "Review needed" dialog |
| Steps / Outputs / In use rail, Activity | 3 (data), 4 (shell); rail built in the UI redesign (ADR-074) | `ArtifactPanel`, rewritten as the rail (`GROUP_OF` maps the old tab ids). Activity is **(later)** |
| Completion, stopped and interrupted cards | 3 | — |
| Top bar runs-on chip and cost | 4 | Not built: the composer's model chip says where a task runs, and cost is read in Settings → Usage (§3) |
| Recents status line, model set-up card, Ctrl+. | UI redesign (ADR-074) | `lib/runStatus.ts`, `SessionList`, `TaskCenter`, `ModelSetupCard`, `hooks/useModelCheck.ts`, `lib/shortcuts.ts` |
| Onboarding, What's new | 4 | `Onboarding.tsx` |
| Extensions (connectors, skills) | 3 (skills), 5 (connectors) | Settings |
| Computer use, browser, MCP servers, stop key and indicator | 4 | `AppApprovalCard`, `AppsSection`, `McpSection`, `ConnectorsList`, `StopKeyRow`, `desktop/electron/overlay.cjs` |
