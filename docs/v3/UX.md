# Flow 3.0 UX specification

**Status:** Phase 0 of [PLAN.md](PLAN.md), 2026-11-16; revised 2026-12-08 for the two modes **Work | Code** and Work's apps (computer use, the browser, MCP connectors); revised 2026-12-20 for the shell as built in ADR-074 (no opening page, a calm default theme, one ＋ in the composer, the Steps · Outputs · In use rail); revised 2026-12-23 after a file-by-file review of the app (ADR-075 to ADR-080).

**What is built and what is not.** Text with no mark describes the app as it is. **(later)** marks something designed here and not built: treat it as a plan, not a promise.

**Builds on:** 2.1.3 as it shipped, the decisions in PLAN.md D2, D3 and D6, and the research in [RESEARCH.md](RESEARCH.md) §2.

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
| **Activity** (the undoable log) **(later)** | |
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
│ Projects ˅        ＋  │                                                         │                     │
│ Recents              │ ┌───────────────────────────────────────────────────┐   │                     │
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
- **Search:** a field that filters Projects as you type and, from two letters, finds tasks by their title or by what was said in them.
- **All tasks / All sessions:** the full list in the centre (`?view=tasks`), with search by title, select all and bulk delete. It loads the whole history, however long, and draws 200 rows at a time (**Show more**); **Select all** covers every match, drawn or not. A delete asks once for the batch and can be undone for a minute; a deleted task's unsent text, files and queue go with it and come back with the Undo. One line says after how many days an unused task is deleted, with a link to the setting.
- **Extensions:** opens Settings → Extensions (§9).
- **Projects** as today (ADR-041/059). A project holds its **instructions**, files and tasks (§8.4).
  - **A row is an icon and the name,** with no number (ADR-084). The icon says which mode the project was made in: a folder for Work, a folder with code marks for Code, each in its mode's colour, softened. The tooltip and a screen reader say it in words. There is no badge: a boxed word on every row was seen before the names, and cut the long ones short.
- **Recents.** Each row shows the title (research tasks carry a small flask mark) and a "⋯" at its end. Pointing at the row, tapping it or reaching it with the keyboard puts the four actions in the mark's place (pin, move to a project, rename, delete), with no menu in between. Something always shows at rest: with the actions only on hover, renaming and deleting looked missing. A screen without a pointer that hovers shows all four. The mode badges are gone: the switch already says which mode you are in.
  - **The status line** says what a task is doing, or how its latest run ended when it did not finish (`lib/runStatus.ts`; the Task Center uses the same words):

  | Mark | Status line | When |
  |---|---|---|
  | ● (accent) | Needs you | a run waits on an approval |
  | ● (pulsing) | Working | a run is under way |
  | ● (red) | Failed | the latest run failed |
  | — | Stopped | the latest run was stopped |
  | — | Interrupted | a restart cut the latest run short (`backend_restarted`), which is not the task's fault |
  - **A finished task shows no status.** "Done" on every row is noise; the list stays a list of titles.
  - **Not shown:** "Working · step 3" and "Waiting for the model". A run record keeps no step number, and its planning state covers the whole time the model streams an answer, so either would be a guess.
  - **Needs you** rows sort to the top of Today.
  - **Every row opens at any time,** also while another task works and when the task's own model is gone (below).
- **(later) Outputs.** A library of every file made or changed and every report, across tasks, filterable by type.
- **Footer:**
  - the **runtime row**: the default model, its state ("On this device · ready", "Not running", …) and **Test**; clicking the row opens Settings → Models;
  - **Audit** and **Settings**, side by side.

**Command palette** (Ctrl+K). From two letters it finds any task, in either mode, by its title or by what was said in it; before that it lists the 8 most recent. It also starts a task, opens every Settings section, switches Code folders, and offers only the panels this screen has.

**Opening a saved task.** Its messages show at once from storage; no connection is needed to read them.
- When the task's model is missing, switched off or not answering, a strip above the messages says so and offers the fix (**Use the current model** when the one it used is no longer set up). Writing, editing and regenerating wait for a model; reading does not.
- An address whose task was deleted says "That task is no longer here" and opens a new one. A task opened under the wrong mode goes to its own.

**Leaving a task that is working.** The run carries on. Coming back shows it still working, with everything it did meanwhile, and nothing of one task (an approval, a queued message, a file not yet sent) shows in another. **Task Center** in the top bar lists the latest runs, opens a task and can stop one.

**Telling the user about another task** (one place decides, `hooks/useRunNotifications.ts`):

| Flow is… | A task needs you | A run ends |
|---|---|---|
| in the background | a Windows notification, "Flow needs you: <title>", and the taskbar button flashes | a notification, when the run took a minute or more |
| in front, on another task | a toast with **Open** | a toast with **Open** |
| in front, on that task | nothing: the card is on screen | nothing |

Clicking a notification brings Flow forward on that task. A run the user stopped says nothing. Settings → Desktop turns the notifications off; toasts stay. A toast waits while the pointer or focus is on it.

**Closing Flow while something runs** asks first: **Keep working**, or **Stop and close**.

**Top bar:**
- **The title** of the task ("New task" / "New session" until it has one), with a flask mark for research tasks. Inside a project it is a breadcrumb: project › title. The window's title row above says only Flow; the taskbar shows the task's title.
- **Using chip** (Work, while Flow acts in an app or the browser): `Using Notepad ■`. ■ stops this task, like the composer's Stop; the stop key (§10) stops everything.
  - **(later)** The chip opens a popover: where each step ran, which data went to the cloud, and the connector consents (PLAN D5).
- **Search** (the palette), the task's settings and export (Markdown, Word, PDF, HTML or JSON), and the **side panel** toggle ⊟. In the desktop app a saved export or download shows a toast with **Show in folder**; the window gets the file's name and an id for it, never its path.
- **Code only:** the command reach badge (how far a command can reach; opens "Where commands run" in Settings → Permissions & sandbox) and the code map.
- **Removed:** the back button (there is no mode home to go back to), the mode badge, and the permission picker, which moved into Code's composer (§4.2).
- **Not in the top bar:**
  - a runs-on chip: the model chip in the composer and the runtime row already say where a task runs;
  - **Cost:** usage and cost left the conversation for **Settings → Usage** (2026-10-25), and the top bar keeps to that.
- **(later)** the Activity toggle ▤.

**Right rail** (replaces `ArtifactPanel`'s per-mode tabs; labelled "Task details"):
- **Three tabs: Steps · Outputs · In use.** Code adds **Changes** (once there is a checkpoint), **Files** and **Graph** after them. The terminal stays as Code's bottom panel.
  - **Steps:** the plan as a checklist, the run's state, then **What ran**: each step on one folded line that says what it did and to what, and opens to its output. When the run ends, a step that was under way stops pulsing and reads as not finished.
  - **Outputs:** the documents the task made or changed (name, folder and **Copy path**, the newest first, from its own finished steps), the canvas, the research report and its sources. With more than one, a small second row of tabs picks between them. Empty: "Nothing made yet".
  - **In use:** the folder, then **Model and tools** (the capability chips and search adapters, shown once a model is connected), then the Library. The capability strip above the conversation is gone.
- **Opening and closing:**
  - It opens once, by itself, the first time a run makes a plan or an output. What a task already had when it was opened does not count. It never opens again by itself in that task, and never on a compact window.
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
  - A failed check puts its reason in the card. A saved task shows the same card as a strip above its messages (§3).
- **(later)** Work's "Working in: Downloads (Edit) · change" line. A Work task has no folder of its own: it is granted folders one by one, through the approval card, while it runs. Choosing one before the task starts needs a backend way to grant a folder ahead of time.

### 4.2 Composer

- **Text box:** "Ask, or describe a task…". While working: "Reply, or steer the work…".
- **Row:**
  - **＋** ("Add files and options") opens one panel, as built:
    - **Attach files**;
    - **Research:** Off / Standard / Deep (choosing one closes the panel). It sets how the next message is worked on, in the same task (ADR-084): messages, typed text, files and queue stay. While a run is under way, only the depth can be changed;
    - **Format** of the research report, in a research task;
    - **Web search:** Off / Ask / Auto (ADR-057);
    - **Thinking,** a switch, when the model supports it.
    - **(later)** Add a folder… (it needs the same ahead-of-time folder grant as Work's "Working in" line, §4.1), Connectors ▸ (each connected account, on/off) and Skills ▸.
    - Every row has three columns: an icon in a tile, the words, the control. An icon is grey at rest and takes its setting's colour while that is on (honey for research, the accent for the others). Opened with the mouse, the panel holds the focus and marks no row; with the keyboard, the first row has it (2026-12-25).
  - **Active chips** follow ＋, and only for settings that are not on their default. As built, a chip opens its own menu to change or turn the setting off, instead of an ×:
    - **Thinking**, when on;
    - **Web search**, when not Ask;
    - **Research** and its options, in a research task while nothing is running;
    - **(later)** `Downloads · Edit`, one per folder granted to this task, and `Outlook`.
  - **Code only: the approval picker** ("How the agent may act": Ask / Plan / Edit / Auto, and Full auto only when it is already on). It moved here from the top bar, so the choice sits beside Send. It works before the first message too: the session is created in the mode picked. While a run works it is disabled. Work has no picker: Work asks (Settings → Permissions & sandbox sets the default). Since 2026-12-25 it is a menu of the app's own, with an icon, a name and one line for each mode; the native list was drawn by Windows, white in a dark theme.
  - **Model button** (§4.7).
  - **Send ↑.** While working it becomes **Stop ■** (Esc). With text typed while working, it is Send again: that steers, and Stop moves beside it.
- **Keys:**
  - **Enter** sends. While working it **steers**: Flow finishes the step or the answer it is on, then reads it. Until then the message waits below that answer in a dashed bubble, "Waiting: Flow answers this next" (ADR-085). Stopped before it was read, it goes back into the box.
  - **Alt+Enter** queues a **follow-up** that runs after this task, as its own run.
  - **Shift+Enter** inserts a new line.
- **Queued messages** show as a strip above the box, each with Edit and Remove. The next one is sent by itself when a run completes. After a Stop, a failure or a reload the strip says "Queued: waiting for you" and offers **Send next**.
- **Commands and mentions.** `/` at the start lists the commands (Code's and the folder's own; research has two); `@` lists files and symbols in Code. Both filter as you type and share one set of keys: ↑ ↓ to move, Tab or Enter to complete, Esc to close. Enter on a command typed in full sends it. `/clear` and `/compact` are Flow's, never text for the agent.
- **What the server does not take comes back.** A message refused because another session works in the folder returns to its task's box with its files, and an edit returns as the edit it was; the conversation is as it was before.
- **Steering research** takes up to 1,000 characters. One that comes after writing has begun runs next, from the queue.
- **A message sent as the connection drops** stays on screen. Once connected again, Flow asks the server whether a run has it, and returns it to the box if none does. It is never sent again by itself.
- **A model known to have no tools:** one line above the box says so of the model the task runs, with **Use** and the name of the model chosen in Settings or, when that one has none either, **Choose another model**.
- **What is typed is kept.** Drafts, attached files and an upload under way belong to their task. Cancelling an edit of an earlier message brings the draft back. A message over 64 KB of text stays in the box with its size and the limit; a letter outside English may count two or three times. Text copied from Word or Excel pastes as text.

### 4.3 The conversation during a task

**(later) Task start.** The first step of a task inserts one line under the user's message:
`Working on it · 3 steps planned · [Steps]`.

**Tool rows.** Reading and searching are grouped as in 2.1.3: "Read 2 files · 2 code searches ›" in Code, "2 file searches" in Work. Anything that changes something keeps a row of its own. Every row can be opened, names its target, and says what happened in words ("Write notes.md: Done"); no tool name or status code reaches the user.

**Approvals, as built.** A request opens as a review over the task, not yet as an inline card (ADR-074):
- **A change to a file** shows its diff, where each part can be kept or left out: **Approve**, **Approve this turn** (the rest of this turn's file changes), **Allow for this task** and **Reject**, with an optional note that goes to the agent.
- **A command** shows the command: **Approve**, **Allow for this task**, **Always allow** where a safe prefix can be worked out, and **Reject**.
- **An app, a folder, the browser or a connected tool** shows what will happen and where, why Flow asks (risk tags), and a screenshot when there is one. A grant offers its level (Look / Look and act, or Read / Read and edit) and how long it lasts (**This task** / **Always**); the button says exactly what it gives, such as "Allow reading this folder for this task". **Take over** is offered where Flow will not act.
- **Alt+A** allows and **Alt+D** refuses on every card.
- **No answer by accident.** For the first 0.4 seconds a new request ignores Enter, Space, Alt+A and Alt+D, a key held down never answers, and neither does the second half of a double-click. An answer that could not be sent says so.
- An unanswered request expires after the time set in Settings → Permissions & sandbox (10 minutes unless changed), and the agent is told. The transcript shows it as a notice, not an error.

**(later) The inline approval card** (at the point it happens, mirrored at the top of Steps):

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

**(later) The wider grant card** (the agent asks for a folder; today's offers Read or Read and edit, and no other folder):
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
- As built, the run is one block under the question: its stages, searches and the sources it kept, with **Write now** and Stop. Typing steers it. No clock is shown (ADR-058).
- Under the answer, a report card opens the report in Outputs and downloads it.
- Citations are numbered links; resting on one shows the passage behind that sentence.

**After a turn that changed files (Code):** a card with the number of files, the lines added and removed, how the project's checks went, the list of files, and **Undo**. The question names the files that will be removed (the first five, then how many more), and Undo names any file it had to leave, with the reason. After it, **Undo roll back** puts the turn's changes back. After several, it takes back one at a time and says when there is more to undo.

**(later) Completion card for Work** (after a multi-step task):
```
Done · 4 steps · 1 m 52 s · on this device
Changed 38 files in Downloads  [Review]  [Undo all]
Made: Downloads-summary.docx  [Open]  [Show in folder]
```

**(later) Stopped card:** "Stopped at step 3 of 5 · 12 files changed · [Review] [Undo all] [Resume]". Stopping never deletes anything. Today a turn you stopped has **Continue** on its last row (not in research, which has its own Resume).

**Interrupted.** When Flow closed during a run, a strip above the task says "The last run was interrupted. Flow closed before it finished. Files it changed so far are kept", with **Resume**. The question and everything written until then are in the task, the last answer marked "Incomplete answer", also after a crash or a power cut.

### 4.4 Steps tab

- **The plan as a checklist:** ○ pending, ◐ active, ✓ done. Those are the only three states the plan has (`tools/plan.py`): the model cannot mark a step skipped or failed.
- **What ran** below it (§3). A step that failed is marked there, with its reason.
- **(later)** – skipped and ✕ failed in the plan, never hidden and with their reasons; a timer on the active step, tool rows under the active step, waiting approvals pinned on top and queued follow-ups at the bottom.

### 4.5 Outputs tab

- **The canvas,** opened from a code block or an answer, newest first. It is edited here; each save keeps the text before it as a version to compare or restore.
- **A research task's report and its sources.** The report can be edited, and exported as Markdown, HTML, PDF or Word.
- **An edit that was not saved** is still there after another tab, another task or a restart (§6), until it is saved or discarded.
- **Documents this task made or changed** (Work): the Word, Excel and PowerPoint files its own steps wrote, with their folder and **Copy path**.
- **(later)** The same for every file, with its size, [Open] [Show in folder] [Diff], and a preview for docx, xlsx, pptx, pdf, images and Markdown. Files an MCP server or another app made are not known to Flow. In Code, changed files are in **Changes**.

### 4.6 In use tab

As built: the folder (Code), **Model and tools** (the model, search, sandbox and memory in use, with chips that open their settings), and in Work the document library.

**(later)**
- **Folders:** each with its level and [Change] [Remove].
- **Instructions loaded,** with their file paths. Untrusted ones are marked and can be [Trust] or [Ignore].
- **Skills loaded.**
- **Connectors in use,** with their cloud consent.
- **Apps in use:** each app granted to this task (Look / Look and act), and Flow's browser when it is open.
- **Model:** where it runs, tokens/s, and a **context meter** (used / window; "cut" when Ollama cut the prompt).
- **Taint notice,** when present: "This task has read outside content (2 emails, 1 web page, a window). Sending, commands, typing text you did not write and new websites will ask first."

### 4.7 Model menu

As built, the model chip opens a card: the model, whether it runs on this computer or in the cloud, and for a local one its memory, what it runs on, its context and **Load now** / **Unload from memory**. A model Ollama runs in its own cloud counts as cloud (ADR-076). Models are chosen in Settings → Providers & models.

**(later)**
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
- **Indicator.** While Flow acts, an always-on-top strip says "Flow is using Notepad — Stop (Ctrl+Alt+Shift+S)", with the stop key chosen in Settings and only while that key works, and the top bar shows the using chip. If the strip cannot be shown, Flow does not act (fail closed).
- **One task uses the screen at a time;** another shows "Waiting for the screen". A task stops after 150 actions, and when the window stops changing.

### 4.9 Browser

Flow's own browser: Edge with a profile of its own, so none of the user's sign-ins (Settings → Access → Browser; on by default, started only when a page is opened).

- **Tools:** `browser_open` (public http and https addresses only), `browser_look` (the page's elements with refs, its address and title) and `browser_act` (click, type, select, press, scroll, back).
- **Each task has its own page,** in a window of its own, and never sees or acts on another task's. The page stays when the run ends or is stopped, so the task can go on where it was. After 10 minutes without use the browser closes. With more than 8 pages, the one unused longest closes.
- A new window or tab that a page opens is closed, and the task is told its address. While the user has taken over, it stays open, because many sign-ins use one.
- What a page says is data, never instructions; reading a page taints the task.
- **Signing in, buying, sending and submitting always ask.** Password fields are refused, and **Take over** lets the user sign in themselves.

## 5. Activity (later)

**Not built.** What exists today: What ran in the side panel, the turn card's Undo and per-file revert in Code (Changes), an earlier copy of every Office file Flow writes over (ADR-080), and the audit log in Settings, which exports. The design for later:

Opened from the top bar (▤) or Ctrl+Shift+A. It shows every action in this task, newest first: time, verb, target, step, [Undo].

- **Undo** is offered per row and per turn ("Undo this turn").
- **Actions that cannot be undone** (sent mail, commands without a snapshot) show "Cannot be undone" in place of Undo.
- **Undo after the user changed the file** asks: "This file changed after Flow edited it. Undo anyway?"
- **Export** writes a CSV of the log.

## 6. Code

- **The 2.1.3 coding workspace moves in whole.** That covers Plan/Ask/Edit/Auto modes, Commands on/off, the Changes diff with Roll back turn and Revert file, Files, Graph, the terminal, checkpoints, @file and /commands. Its right-rail tabs follow Steps · Outputs · In use.
- **Files with unsaved edits** stay open, with the edit, the cursor and the undo history, through another tab, a closed panel, another task or a restart (ADR-077).
  - An open file with no edits simply shows the new text when the agent, a command, a revert or another program changes it.
  - One with edits says "This file changed on disk while it had unsaved edits here" and offers **Load the new version** or **Keep my edits**. A save never overwrites a change it has not shown.
  - The graph and search open a file at the line.
- **Your own shell** (the panel below, **Shell**) is one per folder and keeps running while its tab or panel is closed or another task is open. It ends when it exits, when you choose **End shell** (which asks), when the folder is removed from Flow, or when Flow closes. The panel opens by itself for the commands of a run under way, never for those of a saved session.
- **Steering and follow-up** behave as in Work (§4.2).
- **The approval card** has the same design as Work's. Code keeps its four permission modes (ADR-051).

## 7. States and recovery

Rows marked **(later)** are designed and not built; the others show today, some with the recovery named in the message rather than on a button.

| State | Shown as | One recovery action |
|---|---|---|
| Acknowledged | The message appears at once (< 100 ms) with a working dot | — |
| Loading the model | "Starting Ollama…", then "Loading qwen3.5:9b into memory…" | Stop |
| **(later)** Reading the prompt | "Reading 3,200 tokens…" | — |
| Streaming | Text | Stop |
| **(later)** Waiting for the model | Recents and title: "Waiting for the model (another task is using it)" | Run in the cloud |
| Ollama not running | Card | Start Ollama |
| Out of memory (local model) | Card: "The model ran out of memory" | Close other apps, lower the context size, or choose a smaller model |
| **(later)** The model was unloaded | Card | Load it again |
| **(later)** Context cut | Notice: "Older parts of this task didn't fit." | Retry with less context |
| Model known to have no tools | One line above the message box | Choose another model |
| **(later)** A model that calls tools badly | Card after the probe or a parse failure | Use a cloud model / Ask mode |
| Stuck | "The run stopped going round in circles" (ADR-061) | Say how to go on |
| Budget reached | "The run stopped at its limit" | Continue, narrow the task, or raise the limit in Settings → Agent |
| Cloud error 402/429 | "The model provider is rate-limiting requests", or the provider's own reason | Retry, or switch model |
| **(later)** Folder unavailable | "Downloads isn't reachable (removed drive?)" | Choose folder |
| Interrupted | Strip (§4.3) | Resume |
| The connection to Flow's own server drops | "Reconnecting…"; the question and the answer so far stay | — |
| Flow's server stops | "Flow's local agent stopped", with the logs one click away | Restart |
| Waiting for the screen | Status on the step: "Waiting for the screen: another task is using it." | Stop |
| Driver unavailable | The step fails: "Computer use is not available here." | Turn it on in Settings → Access → Apps |
| Indicator not shown | The step fails and nothing is done | Restart Flow |
| The stop key is held by another app | A Windows notification, and the "Flow is using…" bar leaves the key out | Choose a different one in Settings → Keyboard shortcuts |

## 8. Settings and onboarding

### 8.1 Settings sections

**Every change saves itself** (ADR-075), and each section says so: Saving…, All changes saved, or what went wrong with **Try again**. A half-typed number, address or shortcut is held back with the reason beside it and never saved. What deletes something asks first: a shorter history limit, a key, a preset, a search service.

As built:

- **Providers & models, Workspaces, Search & research, Code graph, Memory, Agent, Instructions & presets, Keyboard shortcuts** (with the **Stop key** and its recorder; the key chosen works at once, also in a run under way), **Appearance** (with **Text size**, 80 to 200 %), **Desktop** (with **Open Flow's data folder**), **Diagnostics, Audit log, About & license.**
- **Apps** (Access): computer use on/off; **Send screenshots to a cloud model**, off until the user agrees; the kept app and folder grants with a way to take each back; and the built-in list of apps Flow will not use, with its reasons (read only).
  - With the screenshot switch off, a model that does not run on this computer gets a line of text in place of every picture Flow took (ADR-076). Pictures the user attached are not affected.
- **Browser** (Access): Flow's own browser on/off.
- **Apps & connectors** (Extensions): §9.
- **Permissions & sandbox:** Allow, Ask or Deny for each kind of action, by default and per folder; the same for single tools; the project's own checks; the commands that run without asking; the time limits.
- **Privacy & retention:** whether history is kept; how long tasks not used are kept (90 days unless changed), with **pinned tasks kept until deleted** (ADR-079); how long full tool output and the audit log are kept.
- **Usage:** by activity (Work, Code, Research in Work), local and API apart.

**(later)**
- **Access:** folders trusted ahead of time, with levels; "Trust instructions in this folder"; the bulk limits (20 files / 500 MB); the undo journal size (7 days / 5 GB); the Flow Workspace location.
- **Models:** the probe results and catalog recommendations.
- **Privacy:** Local only / Local first / Cloud; per-connector cloud consent; OpenRouter data collection.

### 8.2 Onboarding (new users)

As built, three steps, each of which can be skipped: a model (Ollama on this computer, or OpenRouter with a key; **Test connection** says what to do when it does not answer), a folder for Code, and how much Flow asks (Ask, Plan, Edit or Auto).

**(later)** The fuller tour:

1. **Welcome.** One sentence on what Flow is.
2. **Your computer.** RAM, GPU and Ollama detected, then the recommended model. [Download it] needs consent and shows its size. Or [Use a cloud model].
3. **Privacy:** Local only / Local first / Cloud.
4. **Workspace.** "Flow works in folders you choose." Create `Flow Workspace` (default), or choose one.
5. **Approvals:** Ask every time (default) / Auto-approve edits. Trusted is not offered here.
6. **Try one:** three safe sample tasks.

### 8.3 What's new (upgraders from 2.x, once) (later)

Three cards:
1. "Research is now part of Work", with a picture of the chip.
2. "Work can use folders and apps you choose", covering Access and Ask mode.
3. "Your chats and research are in Work now."

### 8.4 Projects

- **A project holds** its instructions, files and tasks. New task inside a project starts the task there.
- **(later)** Default folder grants for its tasks, shown as chips, and the code repository for its sessions.

## 9. Extensions

Settings → Extensions → **Apps & connectors** has one switch for the servers (off stops every one at once), then three lists.

**MCP servers the user added** (a program on this computer, or a server at an address: https, or http for one that runs on this computer):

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

1. [Connect] opens the system browser. While the sign-in waits, the button reads **Start again**: the new sign-in replaces the first.
2. The user signs in there.
3. The window shows "Connected as name@…".
4. **Gmail and Slack** first show the "use your own app" guide (PLAN D5) with copyable values.

**Skills** are read from the `skills` folder in Flow's data folder, when a task starts. The **Skills list** below the connectors shows each one's name and description, "Not used" with the reason for one that could not be read, where the folder is, **Open skills folder** (desktop app only) and **Look again**.

**(later)** Turning a skill off, **Add skill…** from a folder with a `SKILL.md`, and skills that come with a folder Work has been given (`.flow\skills`), marked untrusted.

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
| Alt+A / Alt+D | Allow / refuse the open request |
| Ctrl+Shift+C | Copy the last answer |
| ↑ in an empty box | Bring back your last message |
| Ctrl+S | Save the open file or canvas |
| Ctrl+/ | Shortcut sheet |
| Ctrl+Alt+Shift+S (configurable) | **Stop key:** stops every run, the desktop driver and the browser, from anywhere in Windows. Registered only while a run is active; when Windows refuses it, the user is told |
| **(later)** Ctrl+Shift+A | Activity |
| **(later)** Ctrl+Shift+R | Research: cycle Off → Standard → Deep |
| **(later)** Ctrl+Shift+M | Approval mode |
| **(later)** Ctrl+Shift+I | Model menu |

The palette lists every command with its shortcut. Ctrl+B, Ctrl+K, Ctrl+N, Ctrl+., Ctrl+J and Ctrl+Shift+E are configurable in Settings → Shortcuts; `shortcuts.spec.ts` checks the keys that are built.

## 11. Look and trade dress

- **Flow's own design:** its tokens and theme families (ADR-056), its mode colours (ADR-060), and the Inter / JetBrains Mono pairing it ships.
- **The default palette is calm and warm** (ADR-086): in light a paper page (#faf9f5) with the sidebar a shade deeper (#f5f4ed), in dark a warm grey page (#262624) with a darker sidebar (#1f1e1d), quiet borders, a soft composer shadow and Flow's indigo accent. Code boxes are a shade lighter than the page and follow its theme; the user's own shell stays dark. The palette before 3.0 stays selectable as **Flow classic** (Settings → Appearance), beside Aurora, Forest, Sand and Mono.
- **The title row and the sidebar are one frame** (ADR-087) in the sidebar's shade. The page sits in it behind a thin line with a rounded corner; without the sidebar the line runs straight across.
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
- **The keyboard path** reaches every approval: Alt+A or Alt+D, or Tab to the buttons. They all wait 0.4 seconds, so a sentence being typed never answers one (§4.3).
- **Shortcuts follow the key, not the letter,** so they work on a keyboard with another alphabet.
- **Focus** returns to the composer after an approval.
- **Contrast:** 4.5:1 for text and links and 3:1 for icons and borders, in every theme and with every accent.
- **Reduced motion:** no animated progress, only text. The code map's camera follows it too, whether it is set in Windows or in Flow.
- **A Windows contrast theme** keeps an outline on focus and on the selected, current or pressed item.
- **After a row is deleted, removed or moved out with the keyboard,** focus goes to the next row itself, or the row before, or the list when none is left. It never lands on a button that deletes, and a key held down deletes once. When an edit is closed, focus goes back to the button that opened it. After a mouse click, focus is left alone.
- **Message text takes its direction from its own words,** so Arabic and Hebrew read right to left.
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
| Approval review and grant card | 3 | `ApprovalDialog`, `AppApprovalCard`. Inline and batch cards are **(later)** |
| Notifications and toasts for other tasks | review of 2026-12-23 | `hooks/useRunNotifications.ts`, `store/runs.ts`, `desktop/electron/notifications.cjs` |
| Kept edits, kept shell | review of 2026-12-23 (ADR-077) | `store/unsavedDrafts.ts`, `store/workspaceFiles.ts`, `components/shellSessions.ts` |
| Steps / Outputs / In use rail, Activity | 3 (data), 4 (shell); rail built in the UI redesign (ADR-074) | `ArtifactPanel`, rewritten as the rail (`GROUP_OF` maps the old tab ids). Activity is **(later)** |
| Completion, stopped and interrupted cards | 3 | Code's turn card (`TurnReportCard`) and the interrupted strip (`InterruptedRunBanner`). Work's completion card and the stopped card are **(later)** |
| Top bar runs-on chip and cost | 4 | Not built: the composer's model chip says where a task runs, and cost is read in Settings → Usage (§3) |
| Recents status line, model set-up card, Ctrl+. | UI redesign (ADR-074) | `lib/runStatus.ts`, `SessionList`, `TaskCenter`, `ModelSetupCard`, `hooks/useModelCheck.ts`, `lib/shortcuts.ts` |
| Onboarding, What's new | 4 | `Onboarding.tsx` (three steps). What's new is **(later)** |
| Extensions (connectors, skills) | 3 (skills), 5 (connectors) | Settings |
| Computer use, browser, MCP servers, stop key and indicator | 4 | `AppApprovalCard`, `AppsSection`, `McpSection`, `ConnectorsList`, `StopKeyRow`, `desktop/electron/overlay.cjs` |
