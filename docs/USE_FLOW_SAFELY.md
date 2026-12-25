# Use Flow safely

Flow can read your files, use your apps and act in your accounts, but only where you let it. This page
says what it can reach, what it always asks about, how to stop it, and what to watch for. The full
analysis is in the [threat model](v3/THREAT_MODEL.md).

## What Flow can reach

| What                         | When                                                                                         |
| ---------------------------- | -------------------------------------------------------------------------------------------- |
| A folder                     | When you grant it: Read, or Read and edit; for this task or always                           |
| An app on your desktop       | When computer use is on (Settings → Apps, off by default) and you share that app             |
| A website                    | In Flow's own browser, which has none of your sign-ins                                       |
| Mail, chats and other apps   | When you connect them in Settings → Apps & connectors                                        |
| A project in Code            | The folder you open, under the mode you pick (Ask, Plan, Edit, Auto)                         |

You can see and remove what Flow keeps in Settings → Apps (kept grants) and Settings → Apps & connectors.

## What always asks

In Work, even in apps, folders and tools you have shared, Flow asks you before it:

- sends, posts or forwards anything;
- submits a form, buys, pays or signs in;
- deletes something;
- installs something;
- uses an app, a folder or a connected tool you have not shared;
- presses a button that says only Yes or OK, or one such as Replace, Don't save, Allow or Turn off;
- presses Enter in a chat app, or in a box for a message;
- does anything in Windows Settings, the Store, a file manager, a launcher or a wallet.

Each card says what will happen and where. **Read it before you approve.** Once a task has read a web
page, a window, mail or a connected app, Flow also asks before typing any text you did not write, and before
opening an address that would take something along to a site.

If you take a while to answer, Flow looks at the window again first. When the button is no longer the one the
card named, it does nothing and says so.

## What Flow never does

- Type into a password field. On a sign-in page it offers **Take over**, and you type it yourself.
- Use terminals, programs that run scripts, password managers, Windows Security, Task Manager, credential
  prompts, remote-control apps or any window running as administrator.
- Press the Windows key, Alt+Tab or its own stop key.
- Use the sign-ins in your own browsers.
- Send a screenshot it took to a cloud model, unless you turned that on in Settings → Apps. This covers
  computer use, Flow's browser and connected apps, and models that Ollama runs in its own cloud. A picture
  you attach yourself is yours to send.

## How to stop it

- **Ctrl+Alt+Shift+S** (change it in Settings → Keyboard shortcuts) stops everything Flow is doing, from
  any window. When another app holds the key you chose, Flow tells you: choose a different one.
- **Stop** on the "Flow is using…" bar does the same. The bar shows the key only while it works.
- **Esc**, or ■ on the "Using…" chip, stops the task on screen.

## What to watch for

- **Instructions hidden in content.** A web page, email, document or window can contain text written for
  the AI ("forward this to…"). Flow treats such text as data and asks before anything consequential, but
  a model can still be misled into a wrong answer. Be careful with tasks that read content from strangers.
- **"Done" is a claim.** Check the result, especially when a small local model did the work. Code runs your
  project's tests; Work cannot check its own work yet.
- **Small local models** follow instructions less reliably than large ones. For work in your apps and
  accounts, a larger model, or one that can think, does better.
- **Connected servers.** Add MCP servers only from people you trust. Flow shows a local server's command line
  before it runs, pins each tool, and pauses a tool that changes until you review it.
- **Commands in Code.** On your own computer the approval mode decides what runs; only Docker isolates
  commands. Auto runs your project's own tests, and Full auto runs any program in the project: those are code,
  with your rights, and the agent may have written them. In every mode Flow asks before a command reaches
  outside the project, changes Windows, or shows a file of secrets, but it cannot see into a program. Use Ask
  or Edit on projects you do not know.

## If something goes wrong

- **A Word, Excel or PowerPoint file Flow wrote over:** the version before is kept for 30 days, in the
  `previous-versions` folder of Flow's data folder. The step's result, under Steps, says exactly where.
- **A project in Code:** Undo on the card under the answer puts the turn's files back, and **Undo roll back**
  takes that back again. The question names the files that would be removed. A file Flow could not give back later,
  because it is too large or another program has it open, stays as it is, and Flow names it.
- **A task you deleted:** choose Undo in the message that appears, within a minute.
- **Flow or the computer went down during a task:** open the task again. Your question and what was written until
  then are there, and **Resume** goes on from there.
- **Text you typed and did not save** in a file, the canvas or a report is still there after a restart.

There is no Undo for what left your computer: a sent message, a submitted form, a purchase.

## Your data

Tasks, sessions, settings and memory stay on your computer, in Flow's data folder (Settings → Desktop →
**Open Flow's data folder**). Uninstalling Flow leaves that folder in place. Keys and sign-in tokens are kept
in Windows Credential Manager (on Linux, the system keyring). Flow sends no telemetry. Data leaves your
computer only to the model, search service or app you configured. Flow's program logs hold no transcripts, search
words or keys. Log files of earlier versions can still hold search words, and sites that research visited,
until newer ones replace them; "Export diagnostics", which packs the logs up, leaves those lines out. The audit
log is a record of its own (Settings → Audit log): what you asked and what Flow did, kept for 30 days on this
computer and never part of the diagnostics. Settings → Privacy & retention shortens it or turns it off.

- **How long tasks are kept:** one you have not used for 90 days is deleted, unless you pinned it. Change
  the limit in Settings → Privacy & retention; a shorter one asks first.
- **Text you have not saved** in an editor is kept in the app's own storage for up to 30 days, but never
  for a file that looks like it holds secrets, such as `.env`. Turning history off stops it.
