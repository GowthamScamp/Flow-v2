# Flow 3.0 UX specification

**Status:** Phase 0 of [PLAN.md](PLAN.md), 2026-11-16. Every new control in Phases 2–5 is built from this file, once, in this design.

**Builds on:** 2.1.3 as it ships (the [Flow-video screenshots](../../../Flow-video/images/screens/)), the decisions in PLAN.md D2, D3 and D6, and the research in [RESEARCH.md](RESEARCH.md) §2.

## 1. Principles

1. **Say what is happening, always.**
   - Every chat shows its state: idle, working, waiting for the model, needs you, done, failed, stopped or interrupted.
   - Every step shows what it touches.
   - Users said they could not tell when a task had started, so a task that starts says so in the conversation.
2. **Never surprise.**
   - Nothing is sent, deleted for good, run outside a granted folder, or sent to the cloud without the user seeing it first.
   - Panels never open by themselves in the middle of reading.
3. **Local first, and visibly so.** Every chat shows where it runs, on this device or in the cloud, and what that has cost.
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
| **Chat** (the mode); a **chat** (one item in it) | task, conversation (in UI strings) |
| **Code** (the mode); a **session** | |
| **New chat** / **New session** | New conversation |
| **Steps** (the plan and what ran) | Progress |
| **Outputs** (files made or changed, reports) | Artifacts |
| **In use** (folders, instructions, skills, connectors, model) | Context |
| **Activity** (the undoable log) | |
| **Access** (folders the agent may use) | Permissions |
| **Extensions** (connectors and skills) | Integrations, plugins |
| **Needs you** (an approval or question waiting) | |
| **Runs on this device** / **Runs in the cloud** | local/remote |

"Research" stays as a word for what Chat does. It is never a mode.

## 3. App shell

```
┌──────────────────────┬──────────────────────────────────────────────────────┬─────────────────────┐
│ ≋ Flow        ☼  ⇤   │ ←  Tidy my Downloads     [● On this device]  $0.00   │ Steps Outputs In use│
│ ┌──────────────────┐ │                                       ⌕ Ctrl K  ▤  ⊟ │                     │
│ │ ◉ Chat  │  {} Code│ │ ───────────────────────────────────────────────────── │  ☑ Look at the files│
│ └──────────────────┘ │                                                      │  ◐ Sort by type 0:41│
│ ＋ New chat   Ctrl N  │   (conversation column, max 760 px, centred)          │  ○ Report          │
│ ⌕ Search             │                                                      │                     │
│                      │                                                      │  ── 2 waiting ──    │
│ PROJECTS ˅        ＋  │                                                      │  [approval mirror]  │
│ RECENTS              │                                                      │                     │
│  ● Tidy my Downloads │                                                      │                     │
│    Needs you         │                                                      │                     │
│  ◐ Q3 report draft   │                                                      │                     │
│    Waiting for model │                                                      │                     │
│  ✓ Hash map collis…  │ ┌──────────────────────────────────────────────────┐ │                     │
│                      │ │ Reply, or steer the work…                         │ │                     │
│ OUTPUTS              │ │ ＋  [Research: Deep ×] [Downloads · Edit ×]  Ask ˅ │ │                     │
│ EXTENSIONS           │ │                           ● qwen3.5:9b · local  ↑ │ │                     │
│ ⚙ Ollama · on device │ └──────────────────────────────────────────────────┘ │                     │
│ ⚙ Settings           │                                                      │                     │
└──────────────────────┴──────────────────────────────────────────────────────┴─────────────────────┘
```

**Sidebar** (from 2.1.3's `SessionSidebar`, changed):
- **Mode switch: Chat | Code.** A two-segment control (Ctrl+1 / Ctrl+2). The home button and the Research segment are removed. Home becomes the empty state of each mode (§4.1).
- **New chat / New session** (Ctrl+N), then **Search** (Ctrl+K opens the palette).
- **Projects** as today (ADR-041/059). A project also holds **default folder grants** and **instructions** (§8.4).
- **Recents.** Each row shows the title and a status line, and keeps the row actions as today. The status line is one of:

  | Icon | Status line |
  |---|---|
  | ● (accent) | Needs you |
  | ◐ | Working · step 3 |
  | ◔ | Waiting for the model |
  | ✓ | Done |
  | ✕ | Failed |
  | ■ | Stopped |
  | ↻ | Interrupted |

  - The mode chip (CHAT/CODE) shows only under "All" filters, because the switch already says which mode you are in.
  - **Needs you** rows sort to the top of Today.
- **Outputs.** A library of every file made or changed and every report, across chats, filterable by type.
- **Extensions:** connectors and skills (§9).
- **Footer:**
  - **runtime** (Ollama state and the default model; click to open Settings → Models);
  - **Audit** (as today);
  - **Settings.**

**Top bar:**
- Back, the title (click to rename), and the **runs-on chip**: `● On this device` or `☁ Cloud · OpenRouter · model`.
  - The chip opens a popover: where each step ran, which data went to the cloud, and the connector consents (PLAN D5).
- **Cost** (cloud only; hidden when $0 and local).
- Search, and the panel toggles: Activity ▤, right rail ⊟.
- **Code only:** the repository and branch, the permission mode (as today) and **Commands on/off**.

**Right rail** (replaces `ArtifactPanel`'s per-mode tabs):
- **Three tabs: Steps · Outputs · In use.** Code adds **Changes · Files · Graph · Terminal** after them, as today.
- **Opening and closing:**
  - It opens once, by itself, the first time a chat produces a step list or an output. It never opens again by itself in that chat.
  - It remembers open or closed per mode (local storage).
  - Ctrl+. toggles it.
- **Width:** 360 px by default; resizable from 300 to 640 px.
- **On narrow windows** (< 1100 px) it becomes an overlay sheet.

## 4. Chat

### 4.1 Empty state (the old home)

```
            Good evening. What should we work on?

   ┌──────────────────────────────────────────────────────────┐
   │ Ask, or describe a task…                                  │
   │ ＋                              ● qwen3.5:9b · local    ↑ │
   └──────────────────────────────────────────────────────────┘
   Try:  [Summarise the PDFs in a folder]  [Research a topic, with sources]
         [Turn notes into a Word document]  [Tidy a folder by file type]
   Working in: Flow Workspace (Edit) · change
```

- **Suggestions** are short, safe sample tasks. Those needing a folder use the Flow Workspace.
- **Model not ready** replaces the suggestions with one card (§7), e.g. "Ollama isn't running. [Start Ollama] [Use a cloud model]".

### 4.2 Composer

- **Text box:** "Ask, or describe a task…". While working: "Reply, or steer the work…".
- **Row:**
  - **＋ menu:**
    - Attach files;
    - Add a folder…;
    - Research ▸ (Standard, Deep);
    - Web ▸ (Off, Ask, Auto);
    - Connectors ▸ (each connected account, on/off);
    - Skills ▸;
    - Approval ▸ (Ask every time, Auto-approve edits, Trusted).
  - **Active chips** follow, and only those (each has an ×):
    - `Research: Deep`;
    - `Web: Ask` (shown only when it differs from the default);
    - `Downloads · Edit`, one per folder granted to this chat;
    - `Outlook`;
    - the approval chip, shown only when not on the default (Ask).
  - **Thinking toggle,** when the model supports it.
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
│ [Allow for this chat]  [Choose another folder…]  [No]   │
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

- **Files this chat created or changed** (with **Diff**), and **reports**.
- **Each row:** name, folder, size, made or changed, [Open] [Show in folder] [Diff].
- **Preview** for docx, xlsx, pptx, pdf, images and Markdown. Office previews are text and table renders, not full fidelity.

### 4.6 In use tab

- **Folders:** each with its level and [Change] [Remove].
- **Instructions loaded,** with their file paths. Untrusted ones are marked and can be [Trust] or [Ignore].
- **Skills loaded.**
- **Connectors in use,** with their cloud consent.
- **Model:** where it runs, tokens/s, and a **context meter** (used / window; "cut" when Ollama cut the prompt).
- **Taint notice,** when present: "This chat has read outside content (2 emails, 1 web page). Sending, commands and new websites will ask first."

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

## 5. Activity

Opened from the top bar (▤) or Ctrl+Shift+A. It shows every action in this chat, newest first: time, verb, target, step, [Undo].

- **Undo** is offered per row and per turn ("Undo this turn").
- **Actions that cannot be undone** (sent mail, commands without a snapshot) show "Cannot be undone" in place of Undo.
- **Undo after the user changed the file** asks: "This file changed after Flow edited it. Undo anyway?"
- **Export** writes a CSV of the log.

## 6. Code

- **The 2.1.3 coding workspace moves in whole.** That covers Plan/Ask/Edit/Auto modes, Commands on/off, the Changes diff with Roll back turn and Revert file, Files, Graph, the terminal, checkpoints, @file and /commands. Its right-rail tabs follow Steps · Outputs · In use.
- **Steering and follow-up** behave as in Chat (§4.2).
- **The approval card** has the same design as Chat's. Code keeps its four permission modes (ADR-051).

## 7. States and recovery

| State | Shown as | One recovery action |
|---|---|---|
| Acknowledged | The message appears at once (< 100 ms) with a working dot | — |
| Loading the model | "Loading qwen3.5:9b (6.6 GB) into memory…" with a progress bar | Use a cloud model |
| Reading the prompt | "Reading 3,200 tokens…" | — |
| Streaming | Text, plus tokens/s in In use | Stop |
| Waiting for the model | Recents and title: "Waiting for the model (another chat is using it)" | Run in the cloud |
| Ollama not running | Card | Start Ollama |
| Out of memory, or model unloaded | Card: "The model ran out of memory." | Try a smaller model |
| Context cut | Notice: "Older parts of this chat didn't fit." | Retry with less context |
| Model can't call tools | Card after the probe or a parse failure | Use a cloud model / Ask mode |
| Stuck | "Stopped going round in circles" (ADR-061) | Steer, or Retry |
| Budget reached | "Reached this task's step / money limit" | Continue (+N steps) |
| Cloud error 402/429 | "OpenRouter: out of credit / busy" | Retry, or switch model |
| Folder unavailable | "Downloads isn't reachable (removed drive?)" | Choose folder |
| Interrupted | Card (§4.3) | Resume |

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
- **Extensions → Connectors / Skills:** §9.
- **Privacy:**
  - Local only / Local first / Cloud;
  - per-connector cloud consent;
  - OpenRouter data collection.
- **Approvals:** the default mode, and the per-tool Always / Ask / Block list.
- **Usage:** by activity (chat, coding, research).
- **Appearance, Shortcuts, About & license:** as today.

### 8.2 Onboarding (new users)

1. **Welcome.** One sentence on what Flow is.
2. **Your computer.** RAM, GPU and Ollama detected, then the recommended model. [Download it] needs consent and shows its size. Or [Use a cloud model].
3. **Privacy:** Local only / Local first / Cloud.
4. **Workspace.** "Flow works in folders you choose." Create `Flow Workspace` (default), or choose one.
5. **Approvals:** Ask every time (default) / Auto-approve edits. Trusted is not offered here.
6. **Try one:** three safe sample tasks.

### 8.3 What's new (upgraders from 2.x, once)

Three cards:
1. "Research is now part of Chat", with a picture of the chip.
2. "Chat can work in folders you choose", covering Access and Ask mode.
3. "Your research chats are in Chat now."

### 8.4 Projects

- **A project holds:** instructions, pinned files, default folder grants for chats in it, and the code repository for sessions.
- **New chat inside a project** starts with those grants already shown as chips.

## 9. Extensions

**Connectors list.** Each row shows:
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
| Ctrl+1 / Ctrl+2 | Chat / Code |
| Ctrl+N | New chat / session |
| Ctrl+K | Command palette |
| Enter / Alt+Enter / Shift+Enter | Send or steer / Queue follow-up / New line |
| Esc | Stop |
| Ctrl+. | Right rail |
| Ctrl+Shift+A | Activity |
| Ctrl+Shift+R | Research: cycle Off → Standard → Deep |
| Ctrl+Shift+M | Approval mode |
| Ctrl+Shift+I | Model menu |
| Alt+A / Alt+D | Allow / Deny the focused approval |
| Ctrl+/ | Shortcut sheet |

The palette lists every command with its shortcut. `shortcuts.spec.ts` checks every key.

## 11. Look and trade dress

- **Flow's own design:** its tokens and five theme families (ADR-056), its mode colours (ADR-060), and the Inter / JetBrains Mono pairing it ships.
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
- **Screen readers** hear where a chat runs: "Runs on this device".
- **The responsive grid** is tested at 6 widths × 3 heights (as today). The rail becomes an overlay under 1100 px, and the sidebar collapses under 800 px.

## 13. Where each piece is built

| Piece | Phase | Replaces or extends |
|---|---|---|
| Composer Enter/Alt+Enter, queue strip | 1 | `Composer.tsx`, `store/session.ts` |
| Research chip, research card, Outputs report | 2 | `ResearchOptions`, `ResearchWorkspace` |
| Mode switch (two), routes, Recents status | 2 (switch), 4 (status) | `ModeSwitcher`, `WorkflowLanding`, `ModeHome`, `SessionList` |
| Approval card, grant card, batch card, notifications | 3 | the 2.1.3 "Review needed" dialog |
| Steps / Outputs / In use rail, Activity | 3 (data), 4 (shell) | `ArtifactPanel` |
| Completion, stopped and interrupted cards | 3 | — |
| Top bar runs-on chip and cost | 4 | `TopBar` |
| Onboarding, What's new | 4 | `Onboarding.tsx` |
| Extensions (connectors, skills) | 3 (skills), 5 (connectors) | Settings |
