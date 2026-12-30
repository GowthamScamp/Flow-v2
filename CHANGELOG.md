# Changelog

All notable changes to Flow. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). 3.0.0-beta.1 is not
released yet. 2.1.3 is the build of 2026-11-16, the production overhaul
([docs/OVERHAUL_SPEC.md](docs/history/overhaul/OVERHAUL_SPEC.md)).

## [3.0.0-beta.1] - Unreleased

Flow 3.0: one agent loop with two modes, **Work** and **Code**, that can work in the user's folders, apps
and accounts through permissions the user grants. See [docs/v3/PLAN.md](docs/v3/PLAN.md), the decisions
ADR-062 to ADR-087 and the [threat model](docs/v3/THREAT_MODEL.md).

### Ready for GitHub (2026-12-29)

- **Clearer documents.** The README is a short front page with pictures. What it held is in
  [Using Flow](docs/USING_FLOW.md), [Development](docs/DEVELOPMENT.md) and [Verification](docs/VERIFICATION.md), and the
  README of every folder says what each file in it does and how to test it.
- **Full auto asks about more:** other ways to close programs by name (`kill $(pgrep x)`), a command that Perl, PHP or Ruby
  code starts, and `cp`, `mv` or `sed -i` onto a file that asks before it is written, such as `CLAUDE.md`. It no longer
  asks because code prints a line such as `[1/3] Building`.
- **Deep research reads your own files and links first,** however many sources it finds.
- **Opening a report that is already open keeps your unsaved edits.**
- Smaller ones: a task's title never shows `**` or backticks; a formula that reads another workbook is refused whatever its
  sheet is called.
- **For contributors:** templates for issues and pull requests, a monthly update of the pinned GitHub actions, and
  `E2E_BROWSER_CHANNEL=chrome` to run the browser tests in an installed browser. What was found is in the
  [AUDIT](AUDIT.md) as B-332 to B-338, and what the first checks on GitHub found as B-339 and B-340.

### Final check (2026-12-27)

The code was gone through once more before release. What it found is in the [AUDIT](AUDIT.md) as B-312 to B-331.

- **Pictures are shown.** Attached images and screenshots stayed empty, also on the card that asks before Flow clicks in
  an app.
- **Flow opens on every Windows computer.** Where another program had changed what Windows says a `.js` file is, the
  window stayed empty.
- **A failed edit no longer shows the model what is in a secret file** such as `.env`. Reading one still asks you.
- **Full auto asks about more:** a command hidden in inline code (`python -c "os.system('…')"`), inline code that writes into
  `.git`, and closing programs by name, which could close yours.
- **Research keeps your own files and links.** Search results could push them out.
- **With history off, what you type and queue is not stored** on the computer either.
- **Notices are in front of Settings,** so importing a conversation says how it went.
- **Code pasted after `/explain`, `/fix` and the others** keeps its lines and indentation.
- **A waiting message comes back to the box on Stop** also after you looked at another task, and Stop works while Flow is
  reconnecting.
- Smaller ones: renaming a file to change only its case works; a workbook cannot be given a link to another one; the code
  map starts over in another folder; Ctrl+Shift+C in your own shell is the shell's.
- **Links are easier to read in light mode** in Sand and Forest, and in every theme with the amber, teal, rose or blue
  accent. Buttons keep the accent you chose (B-312).
- **Corrected:** several edits in one step do not save time or tokens. The saving measured on 2026-12-12 came from one
  task ([report](docs/evals/2026-12-12-phase1-engine.md)).

### One frame around the page (2026-12-27)

- **The title row and the sidebar are one frame (ADR-087),** and the page sits in it a shade lighter, behind a thin line
  with a rounded corner. The title row had the page's colour and ran into the bar below it.
- The task's title is no longer shown twice. It stays in the top bar, and in the Windows taskbar.
- **The other theme families have their own light colours again.** In light mode, choosing Aurora, Forest, Sand, Mono or
  Flow classic changed only the accent (B-311).

### Softer light and dark (2026-12-27)

- **New default colours (ADR-086):** warm paper in light and a soft warm grey in dark, instead of near-black. If you use
  another theme family, choose **Flow** in Settings → Appearance to see them.
- **Code boxes follow the theme.** They were blue-black in light mode too. The words in them are coloured to match, and
  comments are easier to read in dark.
- **Diagrams are drawn for the dark page** in dark mode. They stood on a bright box.
- The message box no longer sits on a band of another shade.

### A message sent while Flow is writing (2026-12-26)

- **The answer being written stays in one piece (ADR-085).** Your message waits below it, marked "Waiting: Flow answers
  this next", and is answered as soon as that answer is finished. It used to appear in the middle: the rest of the old
  answer then stood below your message as if it were the reply.
- An answer that reached the output limit and goes on by itself is finished first, too.
- If you press Stop before Flow has read your message, it goes back into the box.
- The typing cursor is drawn at the end of the line. It was a character that looked like a missing letter (▯).

### Research in the same chat (2026-12-26)

- **Research turns on and off in the task you are in (ADR-084).** It used to start a new task. Your messages, what is
  typed in the box, attached files and queued messages stay, and it works in both directions as often as you like.
- **Research understands the chat above it.** "Research this further" used to be searched for as those three words. The
  question is now written out in full first. Its searches can therefore hold words from earlier messages; with web
  search on Ask you see them before they are sent.
- **After a Deep report, ask about any part of it.** With research off, the model reads the whole report, not only the
  summary in the chat.
- The report, its sources and the research steps stay where they were when research is turned off, also after a restart.
- What research read on the web makes Flow as careful with your apps afterwards as reading a page in its own browser.
- A new task with research on is still that after you look at All tasks or a project.
- Research that finished while you were in another task no longer says "Research stopped" when you come back.
- Research that was resumed after a restart shows its report card, and an edited report stays with its own answer.
- "Resume" for interrupted research shows only in the task it belongs to.
- **No more numbers beside names:** projects in the sidebar, a project's page, the search (Ctrl+K), All tasks and the
  Outputs tab.

### Safer, faster, open source (2026-12-25)

- **Flow is open source (ADR-081).** The MIT License replaces the End User License Agreement: anyone may use, change
  and share Flow. Setup no longer asks you to accept a license, and first-run setup says what Flow can reach and how to
  stop it. `SECURITY.md` says how to report a security problem.
- **Full auto no longer reaches past your project unasked (ADR-082).** Earlier builds of 3.0.0-beta.1 would run commands
  such as `rm -rf "$USERPROFILE/Documents"`, disguised or nested commands, new scheduled tasks and registry changes
  without a question. Flow now follows a command to what it really starts, and asks where that cannot be told. **If you
  use Full auto, update.**
- **Secrets stay out of the model's sight.** Other spellings of `.env`, and Git history that ever held a secret file, ask
  first. Values from the project's own secret files are replaced in the output of commands, tests and Git.
- **Safer hands on your apps.** Flow never presses a Windows-key combination, Alt+Tab or its own stop key. After you
  approve a step it looks again, and does nothing if the window or the button is no longer the same. More buttons ask
  first (Yes, Replace, Authorize, Subscribe…, in ten languages), and so does Enter in more chat apps.
- **After reading a web page,** Flow's browser asks before it opens an address that carries your data.
- **Faster local models (ADR-083).** They have a context limit of their own, 32,768 tokens unless you change it in
  Settings → Local model. A large limit meant for cloud models made a small local one take several gigabytes more.
- **Changing Ask, Plan, Edit or Auto is immediate.** The chat stays on screen, and a message sent meanwhile waits until the
  new mode holds.
- **Code makes several edits to a file in one step,** Work opens without waiting for Docker, and saving an answer as it
  arrives takes a fraction of the time.
- **Code works with models whose service refused its edit tool,** such as Claude's.
- A message sent just as Flow closes is back in its task's box at the next start.
- **A clearer ＋ menu.** Every row lines up: an icon in a tile, the words, the control. An icon takes its colour while its
  setting is on, the chosen option stands out in dark themes too, and opening it no longer puts a thick ring around
  "Attach files".
- **Ask, Plan, Edit and Auto have a menu of Flow's own,** with an icon and a line on what each does. It was a list drawn
  by Windows, white with pale text in a dark theme. The lists in Settings that Windows still draws have readable
  colours.
- **Holding Alt+A no longer answers the next request.** A new request ignores Alt+A and Alt+D for its first 0.4 seconds
  and while they are held down, as it does Enter and Space.
- **A double-click on Delete removes one task,** not the next one too, which had moved up under the pointer.
- In the approval window, the buttons beside a change are the app's own, and everything ends at one edge. The sidebar's
  search box no longer sticks out in a narrow window, and the side panel's edge is one line.

### Final check before the beta (2026-12-24 and 25)

Eight reviewers looked for what the tests and the earlier reviews miss, and eight more then looked for faults in the
fixes. What both rounds found was fixed. The builds of 3.0.0-beta.1 made before this have the faults below; use the
newest. The most serious have a row in [AUDIT.md](AUDIT.md) (B-263 onward).

**Your work is safer**

- **A task with a failed or stopped step opens again.** In the build of 2026-12-24 at `e4b829a` it stayed at
  "Restoring the history…". Nothing was lost.
- **When Flow closes in the middle of a run,** the task gets back its question and everything written until then, and
  Resume knows what it is about. Closing Flow right after an answer no longer loses that answer.
- **"Roll back turn" changes only what it can give back.** A file its snapshot had left out, such as an ignored `.env`,
  one that has grown too large to keep, or one another program holds open stays as it is, and Flow names it. The
  question names the files it will remove. A rollback can be undone, one step at a time after several.
- **A download in Flow's browser never replaces a file** of the same name; it is saved as `Budget (1).xlsx`.
- A message Flow could not take goes back into the box with its files, and an edit that was refused brings the later
  messages back. One sent just as the connection dropped is either answered or back in the box, never lost and never
  sent twice. A message with a file attached and not sent yet is no longer deleted at the next start.
- With the keyboard, deleting or removing something moves to the next row and not to its Delete button, and a key held
  down deletes one. Removing a file from a project asks first.
- Undo after deleting a task stays for a minute. A deleted task is no longer quoted from memory.
- Edit and Rewind act on your own message after automatic checks failed in Code.

**Privacy and safety**

- In Flow's browser, Enter or Space on a button such as "Delete account" asks as a click does. On the desktop, Enter,
  Space, Alt+S and Delete ask where Flow cannot tell what they would do.
- Approval cards show all of what will be typed or sent, or say how much is not shown.
- Commands that would print a file with secrets without naming it (`cat .env*`, a search through the whole folder) ask
  first, and so do redirects into protected files. To decide, Flow looks in such a file, on this computer only, for the
  words the search is for. A command that reaches out of the project after a `cd` that fails asks too.
- Stop ends everything a command started, also on a busy computer. Before, a server it had just started could go on.
- What Flow starts (git hooks, MCP servers, the Shell panel) no longer sees where Flow keeps its own data.
- A Work task remembers that it has read outside content when you come back to it, and "Allow for this task" for an app
  or a folder holds while Flow is open.
- Flow no longer writes search words, request addresses or the sites research visits to its logs, and "Export
  diagnostics" leaves out what earlier versions wrote.
- A web page can no longer make Flow contact a network share.
- The stop key you choose in Settings is the one that works, and Flow says so when another app holds it.

**Models and research**

- Models that think work through OpenRouter: long thinking no longer ends the answer or fills the context. "Check the
  model" works for OpenAI's models.
- Long tasks with Claude through OpenRouter go on after many screenshots and long thinking. The summary of older
  messages also works on models that think first, and a refused request is booked at its real cost.
- Research writes its answer on models that think first, and does not switch thinking on where it is off. It opens when
  its worker model has no key, and stops at once. A direction you type while it runs is kept for Resume. Citations after
  a full stop count, and a report is named after its question.
- A model that does not fit in memory, a refusal and a spending limit are each named as that, with what to do.
- An Ollama that Flow started ends with Flow on Windows, even after a crash. Yours is never touched.

**Office files and connected apps**

- Signing in to Outlook and Teams uses the address Microsoft accepts, and the setup text says exactly what to register.
  A sign-in can be started again when its page was closed.
- Text in table cells, tables inside tables and speaker notes is read, and Flow says which parts of a file it did not
  read, and where a replaced word is still left. A line that looks like a formula stays text.
- Checking a local MCP server that does not start says why; one on `http://localhost` can be added. Fixed: newsletters
  read as "(no text)", Teams chats in the wrong order, meetings an hour off across a clock change, valid calls refused.
- When an MCP server refuses one call, other tasks keep their connection to it, and no call is sent twice. One that takes
  up to 90 seconds to start works in tasks as it does in Settings.

**New**

- Export a task or session as Word, PDF or HTML, beside Markdown and JSON. File names keep letters of every script.
- Outputs lists the documents Work made or changed, with Copy path.
- "Show in folder" after an export or download, "Open Flow's data folder", and a list of the installed skills with the
  reason for each one that could not be read.
- Continue on a turn you have just stopped, and a line above the message box when the chosen model can't use tools.
- Text size in percent, and All tasks says after how many days unused tasks are deleted.

**Also**

- Flow opens at once with a long history or audit log, when a project's drive is locked, and when another program has
  set `LOG_LEVEL` or `QDRANT_URL`. A project that cannot be opened says why. The window comes back in the right place
  with several monitors or high scaling, and "Disabled" in Task Manager stays disabled.
- The side panel opens by itself only for something this turn made. Large text no longer cuts off the sidebar, the
  fields in Settings or the list of changes, and a PDF with damaged characters can be attached.
- A calmer sidebar. A project's row is an icon, its name and a faint count; the boxed WORK and CODE are gone, and the
  icon says which mode a project was made in. A task's title has the room its four buttons took: a "⋯" stands for them
  until you point at the row, tap it or reach it with the keyboard. Headings are no longer in capitals.
- A diagram is shown at its own size; a small one was stretched over the whole answer.
- Code: file names in the Files tab can be read on a 1920-pixel screen, where they were cut to three letters. The
  Changes tab offers "Roll back turn" as soon as a turn ends, and not only once the session is opened again.
- Keyboard focus keeps its place after deleting, renaming or moving a task. Windows contrast themes show focus and
  selection. Arabic, Hebrew and other right-to-left text reads from the right.
- Code map: an open area stays the same when a file is saved, `import logging` is Python's own, and open panels follow
  edits.

### Review of every file (2026-12-23)

The project was reviewed file by file, and what was wrong or got in the way was fixed. The most serious
defects have a row in [AUDIT.md](AUDIT.md) (B-223 onward).

**Before you update**

- The first launch after this update starts once with an empty layout and no unsent drafts. From then on both are
  kept (see Desktop app).
- Long sign-ins for connected apps are now stored in several pieces, because Windows limits the size of one. An
  older Flow cannot read them, so going back means signing in to those apps again.
- Commands that Flow runs no longer receive environment variables that hold an address with a password, such as a
  private package index. Put such an address in the tool's own settings file instead.
- In a folder where an older Flow already kept snapshots, and whose `.gitattributes` has `text=auto`, undoing a turn
  can still give restored files Windows line endings. New folders are restored exactly.

**Your work is safer**

- Unsaved edits to files, the canvas and reports stay when you change tab, close the panel, open another task or
  restart Flow. If a file changes on disk meanwhile, you choose between the new version and your edits. When there is
  more than Flow can store, the edit you are typing is kept and the oldest last only until you close Flow.
- Undo in the editor no longer brings another file's text into the open one after you switch files, and text typed
  while a file was saving is no longer marked as saved.
- Word, Excel and PowerPoint files that Flow changes in Work are copied first. The version before is kept for 30
  days, and a document that cannot be copied is not changed.
- In Word, replacing a word with text that holds it ("Flow" with "Flow 3.0") no longer replaces it twice, and a
  replacement keeps the formatting around it, and a picture or page break beside it. In Excel, "02134" stays "02134".
- A commit the agent makes no longer takes files you had staged yourself.
- The agent's edits keep a file's byte order mark, and a line replaced by number no longer joins the next one.
  Undoing a turn keeps each file's line endings.
- If the connection drops in the middle of an answer, your question and the answer so far stay.
- Attached files, uploads and drafts belong to the task you added them to; they could end up in whichever task was
  open. A message that is too long stays in the box with the reason, instead of being cleared and refused.
- Typing "30" as the history limit no longer deletes everything older than 3 days on the way. The limit is saved
  when you finish, and a shorter one asks first. **Pinned tasks are kept** until you delete them.
- One damaged setting no longer makes all of them unreadable.

**Privacy and safety**

- **Screenshots are sent to a cloud model only if you turned that on** (Settings → Apps). The switch was shown and
  saved, but not checked. Models that Ollama runs in its own cloud count as cloud and are labelled so.
- An approval applies what the card shows. When the agent proposed the same change twice, the card could show the
  part you had chosen while the whole change was applied.
- "Allow for this task", "Always allow" and "Take over" now do what they say; the answer did not reach the tool.
- A new approval ignores Enter and Space for the first 0.4 seconds, and the second half of a double-click, so
  typing never answers one.
- More commands ask first: `git -C x push`, `git.exe push`, `git reset -q --hard`, and package installs such as
  `npm ci` and `uv add`. Full auto will ask a little more often. `.envrc`, `.pgpass` and `.kube` files count as
  secrets.
- In an app you shared, one "allow" no longer covers later steps. A key pressed on Send or Delete is judged like a
  click on it.
- What Work reads on the web or in your library counts as outside content, so typing text you did not write asks
  first afterwards.
- A connected app you remove, turn off or sign out of stops at once, and an offline moment no longer signs you out.
- **Each Work task has its own page in Flow's browser.** Two tasks that browsed at once shared one, and could read or
  click in each other's.
- Before Flow sends an Outlook draft, the approval shows everyone it goes to, Bcc included, and what it says. A draft
  that changes after you agreed is not sent. A send that got no answer is no longer offered as "try again", which
  could have sent it twice.
- A "deny" for the terminal in the general rules now also covers folders without a rule of their own.
- The parts of Flow that read PDFs and draw diagrams and formulas were updated for security problems published in
  December.
- Opening a folder someone shared with you no longer lets its Git settings start programs, not even those of a project
  inside it.
- Support bundles leave out your custom instructions and presets. Pictures from the web in an answer are shown as
  links and never loaded.
- Deleting a task also deletes its attached files and the full output of its tools.

**Tasks and search**

- **All tasks** lists your whole history, not the newest 50, and Select all covers every match. An older task opened
  as an empty new one.
- **Ctrl+K** finds any task by its title or by what was said in it, opens every Settings section, and offers only
  what the screen you are on has.
- **Open another task while one is working.** It carries on, and is still working and up to date when you come back.
- **Flow tells you about your other tasks:** a notification when it is in the background, a message with Open when
  it is in front. A task that waits for your approval shows "Needs you" in the sidebar even when it is not open.
- A saved task can be read when its model is gone or not running, with a button to carry on with your current
  model. It used to stay on "Restoring the history…".
- `/` commands filter as you type and work from the keyboard. Turning Research on or off keeps what you typed, and
  a draft already waiting in the other box.
- Queued messages no longer get stuck after a reload, and a message sent with Alt+Enter goes to its own task.
- **A name you give a task stays.** Flow's own suggestion, which comes a few seconds after the first answer from a
  cloud model, could replace it.
- **Flowcharts, state, class and entity diagrams are drawn.** They only showed their source.
- Text copied from Word or Excel pastes as text, not as a picture.
- You can choose how a Code session may act before its first message.
- Steps say what they did in plain words, and a step that failed is still shown as failed when you reopen the task.

**Desktop app**

- **Copy buttons work.** The desktop app refused every one of them.
- **Flow remembers** its layout, your unsent drafts and the task you had open from one launch to the next.
- Closing Flow after a computer-use task closes it. It kept running with no window, and opening it again did nothing.
- Closing Flow while something runs asks first. If its local part or its window stops by itself, Flow offers to
  restart it, also when that happens in the middle of a start, and a failed restart no longer stays on the start screen.
- A right-click menu with spelling suggestions, copy and paste. On Linux the spelling check is off, because it would
  download a dictionary first.
- With update checks turned on, Flow looks once a day while it stays open, not only when it starts.
- "Launch on startup" works with the portable version. It pointed to a temporary folder that is deleted on closing.

**Files and terminal**

- **Your own shell keeps running** when you change tab, close the panel or open another task. **End shell** ends it.
- The code graph and the search open a file at the right line. The map no longer blinks each time the agent writes.
- Files in deep folders can be opened and mentioned, one very large folder no longer hides the rest, and names with
  accents open from the Git list.
- Diffs show the file's own line numbers. "What ran" lists each step on one line that opens to its output.
- A damaged code graph index is built again by itself, one unusual file no longer ends the whole index, and renamed
  folders move in the graph.
- Very long lines and very large code blocks no longer freeze an answer.
- Tests and checks run with your project's own Python (`.venv` or `venv`) when it has one, and the approval shows it.
  They used the first Python on the computer, often without the project's packages.

**Settings**

- **Every change saves itself, and no longer undoes a newer one.** Changing the theme from an older copy could bring
  back a rule you had just changed.
- Command lists accept spaces and new lines. Numbers, addresses and shortcuts that are not finished are held back
  with the reason and do not block other settings.
- Permissions lists what is really enforced, in plain words: Flow's browser, connected apps, your own shell and the
  apps on this computer were called unavailable or left out. "Research tools in Code" is gone, because it did nothing.
- Removing a search service, a preset or a key, and restarting the local part, ask first.
- Shortcuts work on keyboards with another alphabet. Teal buttons are readable, and in dark mode so are the line
  numbers and the text cursor of a change you review.
- **In use** says in plain words what is off, instead of names such as `no-exec`.

**Models**

- Flow talks to Ollama directly, never through your system's proxy, and a model download no longer fails after 90
  seconds of silence.
- Several tools asked for at once stay separate, and an answer cut off in the middle of one no longer makes the task
  impossible to continue.
- Messages name the real cause: a request too long for the model, a limit on the account, or a refused text, instead
  of blaming the API key.
- An installed model is found when it is written without `:latest`.
- Closing Flow stops the local model even when another part fails to stop.

**Research and exports**

- **Research works in any language.** Questions in Russian, Hindi, Tamil, Arabic or Chinese, among others, found no
  evidence.
- Each numbered citation opens the passage behind its own sentence, not the page's first one, and addresses are
  shown as they were found.
- Stop keeps the part of the answer already written. One failed section, an odd reply or a damaged page cache no
  longer ends a run or stops Flow from starting.
- The time you take to allow a search is not taken from the research. A spending limit of 0 means "spend nothing",
  and local models carry on.
- With a Tavily service, pages are read through it as intended, within the credit limit per run, so a run may use more
  credits than before. A search service that hangs gives way to the next one.
- Up to 500,000 characters of a file you attach are read, instead of the first 20,000.
- PDF exports keep symbols such as ≤ and −, and long tables no longer stop them. A PDF cannot yet show Arabic, Hebrew
  or Indian scripts; it says so and suggests Word or HTML. Word exports keep links and list numbers.
- Text files in UTF-16, saved web pages and Word tables are read properly.

**For developers**

- `GET /sessions` pages with `cursor` and `cursor_id`; `GET /sessions/{id}?history=false` leaves out the messages;
  the folder tree goes up to 64 levels deep.
- A stored socket event, `approval_resolved`, follows every approval that was answered, expired or stopped.
- The backend holds its port alone on Windows, exits with code 3 when it cannot start, and sends the page with
  `Cache-Control: no-cache`.
- The desktop app asks for the same port at each launch (`desktop/electron/port.cjs`).
- The secret scan also knows Anthropic, OpenAI, Slack, Google and fine-grained GitHub keys, and pre-commit covers
  `backend/evals`.
- New decisions: ADR-075 (settings), ADR-076 (where a model runs, and screenshots), ADR-077 (kept edits and shells),
  ADR-078 (the fixed port), ADR-079 (pinned tasks) and ADR-080 (previous versions of documents).

### Added

- **Work and Code** replace Chat, Coding and Research (Ctrl+1 / Ctrl+2). A Work item is a task. Research is
  a chip in Work's composer: Off, Standard or Deep. 2.x conversations open where they belong, and the old
  `/chat/…` and `/research/…` links open in Work (ADR-063).
- **Steering and a follow-up queue:** type while the agent works. A message sent now is read at its next
  step; a queued one is sent when the turn ends.
- **Folder grants** for Work: Read, or Read and edit, for this task or always, given from the
  approval card; kept grants are listed in Settings → Apps (ADR-064).
- **Office files** in Work: read Word, PDF, Excel and PowerPoint; create Word, Excel and PowerPoint files
  from Markdown; change a Word document.
- **Skills:** folders with a `SKILL.md` in the `skills` folder of Flow's data folder, offered to Work.
- **Connected apps over MCP** (Settings → Apps & connectors): add any MCP server, local (its command line is
  shown first) or remote with sign-in. Each tool is pinned when checked, set to Always, Ask or Block, and
  paused if it changes; tools that send stay blocked until Sending is on (ADR-073).
- **Outlook and Teams** as built-in connectors, signed in through Microsoft's own page; they need a
  Microsoft Entra app (client) id in Settings until Flow ships its own (ADR-066).
- **Flow's browser:** Edge with a profile of its own, none of your sign-ins, for websites that need
  clicking or filling in (Settings → Browser; ADR-072).
- **Computer use (Windows, off by default; Settings → Apps):** Work can look at and act in apps you share,
  through a bundled, pinned Cua Driver, with a "Flow is using…" indicator, app approval cards with risk
  tags, Take over, and a never list for terminals, password managers, security tools and elevated windows
  (ADR-071).
- **One stop for everything:** the global stop key (Ctrl+Alt+Shift+S, changeable in Settings → Keyboard
  shortcuts) and the overlay's Stop end every run, the desktop driver, the browser and MCP servers; Esc and
  the using chip's ■ stop the task on screen (ADR-070).
- Screenshots on tool cards, with a lightbox.

### Changed

- **A new look, and no opening page** (ADR-074). Flow opens on a new task: a greeting, the message box in
  the middle and a few suggestions; the Work / Research / Code page and the mode home pages are gone.
  The sidebar has New task, Search, All tasks (search, select all, delete), Extensions, Projects, Recents
  with a status line (Needs you, Working, Failed, Stopped or Interrupted; a task that needs you leads
  Today), and the model's state with a Test button. With no model ready, the new task's card says why and
  offers the fix, such as **Start Ollama** or **Add the key**. One ＋ in the message
  box holds Attach files, Research, Format, Web search and Thinking; a chip shows only a setting that is
  not on its default. The side panel has three tabs, Steps, Outputs and In use (Code adds Changes, Files
  and Graph), opens by itself once per task, and toggles with **Ctrl+.** (it was Ctrl+Shift+I, which
  browsers use for their developer tools). Code's permission mode sits beside the model, and
  Settings opens as a centred window. The default theme is a calm off-white and charcoal; the earlier
  colours are kept as the **Flow classic** theme (Settings → Appearance).
- **The engine** is a port of Pi's agent loop: steering, follow-ups, hook points, a tool result's details
  and `terminate`, reads paged to the model's window, and a structured summary when a cloud model's
  conversation is compacted (ADR-062). Code's prompts, tools and recorded traces are unchanged.
- Settings move to schema 17 (grants, apps and MCP servers). The settings file is backed up to
  `backups\settings-v*-*.db` before the upgrade. From 2.1.3 conversations need no migration, and
  going back means restoring that backup: 2.1.3 refuses the newer file. From 2.0.0 – 2.1.2 the
  conversations are migrated too and backed up to `backups\code_chat-v*-*.db`; going back means
  restoring **both** backups, because 2.0.0 and 2.1.0 would open the newer conversation file instead
  of refusing it (B-218). Data written by 2.0.0, 2.1.0, 2.1.2 and 2.1.3 was upgraded and served in
  testing.
- **The app's words follow the two modes** (UX.md §2, B-219): Work holds tasks and Code holds sessions, so
  lists, searches, dialogs, toasts and empty states say "task" or "session" instead of "conversation";
  the launch screen and Code's home say **Code** instead of "Coding Assistant"; Settings' **Chat** section
  is now **Instructions & presets** (its link, `?settings=chat`, still works); "Research tools in coding
  mode", "Coding run finished" and the shortcut "Toggle conversation sidebar" are renamed to match.
- Building from source needs **Python 3.12** or later, the oldest version CI tests; 3.11 was claimed but
  could not delete a folder (B-215). The setup scripts now refuse an older Python and say what to do.
- The 2.x overhaul's working files moved from the repository root to `docs/history/overhaul/`, and
  README's 2.1.3 verification tables to `docs/history/2.1-verification.md` (B-217).

### Fixed (final verification of the new look, 2026-12-21)

- A new research task said "No web search is set up" even with Tavily or the built-in DuckDuckGo
  search ready: it asked a connection that does not exist before the first message. It now reads the
  settings, and with no web search at all says what research does read (key-free scholarly and
  reference sources) instead of "model knowledge".
- The side panel no longer opens by itself on an empty Outputs tab when a reopened Code task runs
  again: Code's rollback points were counted as something the task made.
- Choosing a folder for a Code session no longer matches a registered folder whose name differs only
  in case on Linux, where those are two folders.
- A side panel that fails to draw says "Task details could not be displayed", not "Artifacts".
- A new task's title reaches the top bar as soon as its first message is accepted. It read "New task"
  through the whole first run unless a model-written title replaced it.
- A task with no title yet reads "Untitled task" (or "Untitled session"), not "(untitled)".
- On a phone, All tasks shortens a long title instead of pushing every row's Open, Rename and Delete
  off the screen; a research task says so on its second line, so every title starts at one edge.
- The research mark in All tasks and in a new research task's note sits in its line of text, not on a
  line of its own above it. The responsive check now fails on any icon that breaks its line of text.
- On a narrow window, a setting's checkbox stays beside its label instead of on a line of its own.
- A Code session with no folder says, before its first message, that Code reads and changes files only
  in a folder you open.
- The command palette names a task's mode (Work, Code, Research), not its style class ("work").

### Security

- Text reaches a field on screen only by naming it, and never a password field, after the Work eval found
  a route through the focus (`203595c`).
- `computer_use`, `browser_automation` and `mcp_servers` are never allowed without asking, in any
  permission preset; in Work, sending, submitting, deleting, paying, installing and signing in always ask.
- `dompurify` 3.5.1, through mermaid, for two `SAFE_FOR_TEMPLATES` bypasses (GHSA-qm7q-q8h9-jg8q,
  GHSA-hrxw-jjj6-2g2j). Neither Flow nor mermaid sets that option, so 2.1.3 was not exposed (B-211).
- `filelock` 4.3.0 and `lxml_html_clean` 0.4.7, for 31 advisories in the shipped Python lock. Those in
  `filelock` need another local account writing to a shared lock folder; the `lxml_html_clean` one
  needs `comments=False`, which its one caller does not set (B-213).
- `semver` 7.8.6, through `electron-updater`, for a ReDoS in range parsing (GHSA-rfgr-cjwv-66j6), and
  `vite` 8.1.7 for the development server (GHSA-p4f5-76q4-ffq7; the app ships no Vite server) (B-214).
- A task that has read a screen, a page, mail or an MCP result stays tainted; typing text the user did not
  write then asks first.

### Known limits

- With a small local model, Work does not always look at an open window when asked what it shows. With
  thinking on, the same model called a tool in 30 of 32 first steps (Work eval, "The first step, probed").
- Work has no check after the model says it is done; Code's test run has no Work equivalent yet.
- Computer use is tested on a simulated desktop, not yet against live apps.
- Computer use and the global stop key are Windows only.

## [2.1.3] - 2026-11-16

### Changed (license, 2026-11-15)

- The End User License Agreement (effective November 15, 2026) adds section 10, "Outcomes of use:
  yours alone": every result of using Flow, good or bad, belongs to the user; the author claims no
  credit and takes no responsibility for it; AI output and third-party services are the user's to
  check; and users release the author and agree not to bring claims. It also disclaims any warranty
  on output (8.3), covers direct damages (9.1), extends the indemnity to output (11.2) and limits
  disputes to individual claims (13.4). Later sections are renumbered 11 – 15. Setup, the files
  installed beside the app and Settings → About & license all show the new text.

### Security (final verification, 2026-11-14)

- Pillow 13.0.0 and FastEmbed 0.9.1, the first FastEmbed to allow it, replace Pillow 12.3.0 and FastEmbed
  0.8.0: every Pillow 12 image-codec advisory is fixed, and the Python audit has no reviewed exception left
  (B-204). The same embedding and reranking models are used, so stored memory stays valid.

### Fixed (final verification, 2026-11-14)

- The coding agent notices when it changes files back to a version that already failed and the tests fail
  the same way again: it is told once, then stopped, instead of spending its steps going back and forth
  (B-207, ADR-061).
- A run stopped for going round in circles ends there, named as such in the chat, instead of being sent
  straight back to work by the project's automatic checks (B-208).
- Deleting a folder in the file explorer on Windows removes it whole even when it holds read-only files,
  as every git clone does, instead of stopping partway with "The entry could not be deleted". The coding
  eval no longer leaves each run's git objects in Temp (B-209).
- A coding run that reaches its step or context limit says so ("The run stopped at its limit", with
  how to continue or raise the limit) instead of "The model provider returned an error". The same
  for a run stopped because every tool call kept failing, and for an empty answer (B-206).
- A new conversation opened for a project that was deleted afterwards (Back to its link) starts
  outside any project, as its screen shows, instead of its first message failing with "project not
  found" (B-202).
- Code comments, the research eval's notes and the live-acceptance script no longer quote the old
  60 s / 180 s research limits; ADR-040 now points to ADR-058, which replaced its timings.
- The coding eval lays out each task without the `__pycache__` folders earlier runs leave in it, so
  the agent's workspace matches a fresh clone (B-205).

### Fixed (owner's use of the installed app, 2026-11-14)

- The model's ready dot, the web search chip, the "healthy" labels in Settings and the connected
  dot on the mode pages follow the accent colour, as Think and web search already did (B-195).
- Each mode has its own fixed colour wherever it is drawn: coral Chat, honey Research, plum Code.
  Changing the accent no longer changes them, and Code's badge in the sidebar is no longer grey (B-200).
- A code block's Wrap, Canvas and Copy buttons sit together on the right of its bar (B-196).
- A conversation started from a project's page stays in that project, also when another
  conversation was open when the project was opened; it no longer lands in Recents (B-197).
- Inside a project, New conversation (sidebar, Ctrl+N, `/clear`, palette) starts the next one in the
  same project; "Start outside the project" on the new conversation leaves it (B-198, ADR-059).
- The top bar reads "project / conversation" inside a project, and the project's name opens it; the
  desktop title strip reads the same (B-198).
- A long project name no longer pushes the sidebar's project rows past their column (B-199).
- The answer column was checked centred in the desktop window at every size, with the sidebar open
  or closed and with or without a scrollbar; `e2e/specs/layout.spec.ts` now holds it there.

### Fixed (last verification, 2026-11-11)

- `THIRD_PARTY_NOTICES.txt` now matches what ships (B-193): `uvicorn` and two other packages
  added, nested packages show their own licence, every entry carries its licence text, MPL
  packages say where their source is, and a new section covers Python, OpenSSL, zlib-ng, SQLite,
  the PyInstaller bootloader, Microsoft's C runtime and `elevate.exe`. A Windows release fails if
  the file is out of date.
- The type checker (mypy) is no longer frozen into the backend (B-193).
- The report card's download links no longer run together (B-194).
- Two tests no longer depend on a fixed date inside a recency window (B-192).

### Added (last verification, 2026-11-12)

- A `README.md` in every folder, saying what it holds and how to work on it, and a repository layout in
  the main README. Eval task contents and `frontend/public/` have none, as a file there would change a
  task or ship in the app.
- Ignore rules for `.env.*`, certificates and private keys, `PROMPT.md`, and editor and OS files.

### Removed (last verification, 2026-11-11)

- Dead code: an older claim verifier, unused helpers, prompt sections and constants, and CSS for
  classes nothing renders. Behaviour is unchanged.

### Added

- **Signed Windows releases, ready for a certificate** ([docs/CODE_SIGNING.md](docs/CODE_SIGNING.md)).
  `npm --prefix desktop run dist:win:signed` signs with a certificate on a token or cloud HSM,
  found by its thumbprint, and fails unless every executable's signature validates.
- **The coding agent understands code in one call.** `graph_query` gains `explain`: a symbol's
  definition, signature, callers, callees, the tests that touch it and how far a change
  reaches. The repository map now ends by saying how many files it left out and where to find
  them.
- **Research goes as deep as its mode says, not as far as a clock allows (ADR-058).** Standard
  reads its best four pages in full before answering; Deep has the model plan the question,
  reads twelve pages in full and searches again for up to three rounds until no gap is left,
  then writes an outlined report. A run ends when its work is done, within about four minutes
  for Standard and ten for Deep on a slow local model, and the chat never shows a time.
- **A link to the report under the answer.** A card with the report's title, its sources and
  how well they back it, Open (the Report panel, on that report) and MD, DOCX or PDF
  downloads. It is rebuilt from the stored report when the conversation reopens.
- **Write now.** While a run is still searching, Write now stops the search and writes the
  answer from what has been found, rather than Stop's nothing.
- **Web search: Off, Ask or Auto, in every mode (ADR-057).** A globe in the chat box sets it
  for Chat, Research and Code, and so does Settings → Search & research. Ask asks before each
  search, and in Research before each round of searches, listing them; Off hides the web tools
  and Research reads only your files; Auto never asks. The coding agent can now look up
  documentation and errors on the web. The choice travels with each message, so changing it
  never reopens the conversation.
- **A title bar in the app's own colours (ADR-056).** On Windows and Linux the system bar is
  gone, and with it the line along the top of the window. A slim strip shows Flow and the
  open conversation's title, moves the window, and keeps the system's own minimise, maximise
  and close buttons, which follow the theme. Dialogs and drawers open below it.
- **License (ADR-055).** Flow's End User License Agreement is `LICENSE.txt`. Setup shows it
  and installs only once it is accepted. It ships beside the app, Settings → About & license
  shows it with the version and opens the third-party notices, and first-run setup links it.
- **Modes as they should read (ADR-051):** Ask only reads, Plan reads and proposes then
  waits for a card to continue as Edit or Auto, Edit asks before writes and commands, and
  Auto runs what is safe. Full auto moves to a workspace option in Settings.
- **Always allow a command in this folder**, from the review dialog. Flow works out the
  prefix from the command, offers it only for a single plain command that is not
  destructive, protected or reaching the network, and lists it in Settings to remove.
- **Reject with a message:** what you type in the review dialog reaches the agent.
- **Rewind** a coding conversation to any of your messages: its files, its messages, or
  both. What came after stays as another version of the conversation.
- **Type while the agent works.** Your message reaches it at its next step (ADR-053).
- **Background commands:** the agent can start a dev server or long test run, read its
  output later and stop it. They stop when you leave the conversation.
- **A report after each turn** that changed files, counted from what really changed, with
  how the checks went and Undo.
- **Your own slash commands** from `.codechat/commands` and `.claude/commands`, plus
  `/init` (writes `CODE_CHAT.md`, which every run then reads), `/compact` and `/clear`.
- **One line per tool:** "Edit a.py +3 −1", with the detail a click away.
- **Where commands run** is always in the top bar: on this computer, in Docker, or off.

### Changed

- **The repository map is off by default (ADR-054).** Measured over 168 runs on a small
  local model, it lost more tasks than it won and doubled the first answer's wait on a large
  repository ([the report](docs/evals/2026-11-05-coding-comparison.md)). Settings > Code graph
  turns it on, and an existing install is moved to the new default once.
- **Edits forgive what small models get wrong (ADR-052):** trailing spaces, indentation,
  and small differences when one place clearly fits. A miss shows the closest real text,
  and a success shows the changed lines, so neither costs a step reading.
- **A read returns 400 lines** unless it asks for more, and one output takes at most a
  quarter of the model's window, so one large read can no longer end a run.
- **A run going round in circles** is told once, then stopped, rather than using up its
  steps.
- **Checks come from the project nearest each changed file**, so a repository with
  `backend/` and `frontend/` gets checks at all. What was already failing is labelled, and
  is not the agent's to fix.
- **Faster on local models:** a plan update no longer makes the model re-read the turn,
  summarizing older context no longer evicts the conversation from Ollama's cache, and the
  coding prompt is about half its size.

- **Research, a staged engine (ADR-040):** two modes on a fixed timeline,
  Standard (an answer within a minute) and Deep (a cited report within three).
  Every stage ends by its second and falls back to a deterministic result, so
  a run always delivers. Tavily fast/advanced search with passages and
  `/extract`, a cross-encoder reranker, evidence quoted from numbered
  sentences, live `[n]` citations, a check of tags, numbers and dates, and
  key-free papers from OpenAlex and arXiv. Credits and API spend are capped
  per run.
- **Research menus:** Mode (Standard, Deep) and Format (Chat answer, Detailed
  report, Comparison, Literature review, Fact-check) as menus that say what
  each choice does, in place of the native drop-downs.
- **Research progress in the conversation:** one block under the question
  with the stage against the clock ("0:23 of 1:00"), Stop, the sources kept by
  tier, your own sources, the check of the answer, and what to research next.
- **Settings › Usage › Research runs:** each run's time against its mode's,
  the stages whose time ran out, searches, extracts and Tavily credits.
- **Projects everywhere (ADR-041):** a Projects section in the sidebar of
  Chat, Research and Code, searchable with conversations; each project shows
  the mode it was created in, and conversations can be moved into one.
- **One activity block per reply (ADR-042):** thinking, searching and reading
  between answers collapse into one line; Mod+Shift+E toggles every block.

- **Providers:** two ways to run a model, a local Ollama or OpenRouter with
  one API key (ADR-035); per-model capability flags that hide unsupported
  options; one retry policy with backoff and `retry-after` for every adapter.
- **Local models (ADR-036):** Flow starts Ollama when it is not running, with
  the integrated GPU, loads the selected model as it starts, and keeps it in
  memory until Flow closes (or for as long as you choose), then unloads it.
  - A model chip in the top bar shows whether the model is loading, in memory,
    not loaded or offline, with its memory, CPU or GPU, and context, and with
    Load and Unload.
  - While a reply waits, the conversation says why: "Starting Ollama…",
    "Loading qwen3.5:2b into memory…", "Thinking…".
  - Thinking is off by default for local models; the Think button beside the
    message box turns it on for a conversation.
  - An opened conversation is read into the model's cache before you send. On
    the test machine a first answer now begins in 7.7 s (49.5 s before) and a
    follow-up in 1.8 s (30.5 s before).
  - Settings › Providers & models › Local model.
- **Context and cost:** real token counts (offline o200k tokenizer, native
  counting where available), visible model-written compaction, a warning near
  the context limit, and a per-call usage and cost ledger, read in Settings →
  Usage.
- **Chat:** branching conversations (edit any message, regenerate, ‹ n/m ›
  navigation); attachments (images, PDFs, text and code) by picker, drag and
  paste; KaTeX and sandboxed Mermaid; full-text search with snippets; pin,
  rename, undoable delete; projects with shared instructions and files; a
  canvas panel with versions; Markdown and JSON export, JSON import.
- **Code:** a real terminal (PTY + xterm); Plan, Ask, Auto-edit and Full auto
  permission modes; per-hunk diff review; checkpoints before every turn with
  atomic rollback; automatic verification after edits; `glob`, `git` and
  ripgrep-backed search; AGENTS.md / CLAUDE.md project instructions.
- **Code graph:** a local tree-sitter index for eight languages, kept current
  by a file watcher, with a WebGL map (semantic zoom, path, impact, cycles,
  insights, PNG/SVG/JSON/GraphML export) and a `graph_query` agent tool.
- **Research:** an orchestrated pipeline: clarify, editable plan, parallel
  read-only workers, reflection, evidence-only writing, and a check of every
  cited claim against its excerpt. Adds Quick, Standard and Deep presets with
  budgets; steering mid-run; resume after interruption; Exa, Brave, arXiv,
  OpenAlex, Semantic Scholar and Wikipedia sources; DOCX export; URL and DOCX
  library ingest.
- **Code map:** what each import brings in (names, aliases and the lines
  that use them); calls resolved through each file's imports, module
  aliases, re-exports, TypeScript path aliases and Go modules. A full-window
  map with an Areas · Folders · Files level; click a link to see the names
  and calls behind it with their code lines; a code preview, call hierarchy
  and outline for any file or symbol; colour by churn or by what this
  conversation changed, with the files that depend on those changes; "Ask in
  chat" for any node. Open it from the top bar or the command palette.
- **Coding agent:** a repository map (the most-connected files and their main
  symbols, about 1,500 tokens) in the agent's instructions once the code graph
  is ready, switchable in Settings › Code graph; `graph_query` answers
  imports, importers and hotspots; `/fix`, `/review`, `/explain` and `/tour`
  commands; a desktop notification when a long run ends or a research plan
  waits while the window is in the background.
- **Research:**
  - report styles: detailed, brief, comparison, literature review and
    fact-check;
  - source rules per run (only these sites, prefer, never use, how recent),
    passed to every search engine as its own filters and enforced again on
    every result, page and paper;
  - attached text and PDF files, and links in the question or added in the
    plan review, read first as sources and cited ("your file");
  - a `read_source` tool that reads on in a long document or finds the
    passage that answers;
  - up to three follow-up suggestions from the report's open questions;
  - the report's sources as BibTeX and RIS.
- **Shell:** a mode switcher on every screen with per-mode state, a command
  palette and shortcut reference, design tokens, and shared dialog, menu,
  toast and tooltip primitives.
- **Operations:** structured rotating logs with redaction, diagnostics export,
  versioned migrations with automatic backups, typed error codes end to end.
  A watchdog writes every thread's stack to `logs/stall-*.log` when the
  backend's event loop stops responding for 30 s, and logs the stall when it
  ends.
- **Packaging:** a bundled, checksum-verified ripgrep; a backend
  `--self-check` run on every frozen build; opt-in updates through
  electron-updater (off unless a feed is configured); generated
  `THIRD_PARTY_NOTICES.txt`.
- **Quality gates:** ESLint, Prettier, Ruff and strict mypy; Playwright suites
  for accessibility (axe), performance and screenshots; security gate tests.
  A console walk through every mode fails on any console error or warning,
  against the production build and a development build
  (`npm --prefix e2e run test:dev`), and the screenshot matrix fails on
  content that runs past the window edge.

### Changed

- **Chat's web search stops at 45 seconds** and four pages per reply, then the
  model answers with what it found; searches return passages, pages time out
  at 8 s, video and social sites are skipped, and read-only calls run side by
  side (ADR-042).
- **The composer:** the model picker sits in it, beside Send; "Jump to
  latest" is a round button centred over the conversation.
- **Settings › Research:** Default mode (Standard or Deep) and a spend cap per
  run for API models; the plan-review and clarify switches are gone.
- A "deny" for network tools in Permissions now also stops research's own
  searches, extracts and paper look-ups.
- **Research starts answering sooner.** On a local model, Standard writes
  from the sources' sentences at once, and Deep streams its summary before
  the report (first token 6–26 s on `qwen3.5:2b`, was 130–140 s); the model
  reads its instructions into its cache while the web is searched. On an API
  model the question is searched while the route is decided.
- **Renamed from open Friday to Flow,** with a new wave icon. Conversations,
  provider keys, settings, preferences and indexed documents carry over; old
  `OPEN_FRIDAY_*` variables and `open-friday/1` exports are still accepted
  (ADR-031).
- The code graph no longer depends on the external graphify CLI and no longer
  writes `graphify-out/` into repositories; its index lives in app data.
- Research reports are built from verified evidence only and always end with
  "Limitations and confidence"; runs without a search profile are labelled
  "Limited sources".
- Faint text, status colours and filled accent controls were darkened or
  re-inked so every theme meets WCAG AA contrast (4.5:1).
- Long conversation lists render in pages; file-tree folders render their
  contents only when opened.
- Research plans cover the main perspectives on a question, and reports are
  written in the question's language. The plan review lists the files and
  pages to be read and states the run's source rules.
- A code map view is computed once per graph version: 0.44 s for the first
  view of this repository, 0.013 s after.
- The code map fills its panel. It folds its list and details into a sheet
  when the panel is narrow, keeps display and help options in floating cards,
  colours a selected node's links by direction (uses, used by) with a key, and
  shows a card for the node under the pointer.
- You can scroll up while an answer streams; the view follows again at the
  bottom or with "Jump to latest".
- The sidebar has its own close button, and the top bar's button reopens it.
- The composer and the top bar no longer show token counts or a usage meter.
- The recollections and the plan travel with the newest message rather than
  as system messages, which keeps a local model's prompt cache valid.
- **One composer, in the style of Claude's, in every mode:** a rounded box
  holding the chips, the text and a toolbar: + to attach, the Think pill and,
  in Research, the run's depth, report style, sources and budgets as pills.
  The send control is one round button, which becomes Stop while a turn runs.
  The research options' panels open above the box like menus. The Enter hint
  is the send button's tooltip and the box's description.
- **Usage moved to Settings → Usage.** Two cards that are never added
  together, Ollama (on this computer) and API (OpenRouter), each split by
  Chat, Coding and Research as shares of its own tokens, with requests and,
  for the API, US$. A 7 days / 30 days / All time switch, and custom pricing
  for API models below them. The conversation shows no usage or cost: not
  under answers, in Task Center, in the conversation dialog, in the Plan tab
  or in a research run (a run's Max cost cap stays, hidden for a local model).
- **The code map keeps what explains code:** levels, search, details,
  connections, Impact, this conversation's changes and Ask in chat, filters
  for tests and external packages, and one Overview (where to start reading,
  main areas, most-used files, dependencies, import cycles).
- **The harness, held to Claude Code's** (B-122 – B-127): an existing file is
  overwritten only after it was read, and never from a stale view; a call
  repeated unchanged is not run a third time; an answer cut off by the output
  limit is continued; an empty reply is asked for again; a code fence, a
  trailing comma or a double-encoded object around tool arguments is undone,
  and a misspelled tool gets the closest name; one research worker failing no
  longer fails the run.
- **The first reply after a local model loads is faster:** the load now
  evaluates one token, so the GPU's one-time setup happens then. On the test
  machine's Intel Arc the first chat reply went from 10.0 s to 3.1 s.

### Fixed

- **Deep research on a local model plans with the model, as intended (B-191).** The plan's output
  allowance cut a 4–6 sub-question plan short, so the built-in plan stood in every time.
- **Every keyboard shortcut works, and a test presses them all (B-189, B-190).** Ctrl+Shift+E
  now opens the activity blocks when all are folded, as they are after a reply, and Ctrl+J
  shows tool output in Chat too, on the artifact panel's Output tab.
- **A command that named a path outside the workspace ran unasked in Full auto (B-188).** It now
  asks in every mode: `type ..\secret.txt`, `cat ~/x`, `type %USERPROFILE%\x`, `git -C ../other`
  and the like, with `cd` followed.
- The sidebar reads as one column: every row starts where New conversation's icon does, and
  counts, badges and shortcuts end on one edge (B-186).
- The answer column has exactly the chat box's edges, with or without a scrollbar (B-187).
- The startup screen is readable in a light theme (B-185).
- **A closed lid no longer reads as a frozen app (B-176).** The stall watchdog reported sleep as "the event loop
  was blocked", because on Windows the clock keeps counting through it. The long-open 44-minute freeze (B-059) was
  the same thing: the computer was asleep, as the Windows power log shows.
- A command that leaves a child running now releases its output pipes when it ends (B-177).
- A plain chat or research run no longer waits for a coding run in the selected folder (B-178).
- When a second coding conversation is refused because another is working in the folder, its composer comes back,
  instead of staying on Stop and "Thinking…" (B-179).
- The screen audit fails on a screen it could not reach, rather than recording it and passing (B-180), and audits the
  real onboarding screen at every size, not the home page (B-181).
- A client that disconnects at the wrong moment no longer logs a crash, and a browser run now fails if the backend
  logs an error (B-182).
- A research run with no web search set up no longer says "Web-verified" when its citations match. It says
  "Limited sources" and explains why, as the docs always said it did (B-183).
- Research, found in live runs (B-137 – B-144):
  - an answer the model did not write is the sources' own words, cited,
    instead of a false "No source could be read";
  - "latest" or "recent" no longer filter every result out as too old;
  - quotes are sentences, without page Markdown, menus or titles;
  - a Deep report has one Summary heading, and a report the model wrote
    without citations is labelled mixed, not model knowledge;
  - one source cited twice in a row shows one number;
  - a pasted link is read within the mode's search time.
- A provider failure is saved as a failed run with its specific error, and an
  interrupted answer is kept in the transcript and the model's context.
- Fenced code without a language renders as a block; Ctrl+N works in the
  composer; closing Settings no longer discards edits; HTML/PDF export keeps
  tables.
- An imported conversation is bound to the current provider and can be
  reopened (it stayed on "Restoring this conversation…").
- The code map no longer crashes the side panel when the graph refreshes.
- Closing a dialog opened by a shortcut returns focus to where it was.
- Hidden file inputs, search-profile radios and diff editors have accessible
  names; small row actions meet the 24px target size.
- OpenRouter models that do not accept `temperature` (Claude 5.x, GPT-5) no
  longer fail every tool-using request with "could not find model".
- Settings can change section below 820px, and the top bar's actions stay
  reachable in a 360px window.
- A research run's time budget now interrupts a model call that has stalled,
  instead of waiting on it indefinitely.
- Ollama is asked for only the context a conversation can use (32k by
  default) instead of the model's maximum, which reserved gigabytes of memory
  and slowed every local call.
- Starting the desktop app no longer creates and deletes a probe conversation
  or logs a storage error on every launch.
- A tool refused by its own permission setting says so and where to change
  it, instead of blaming a capability ("the 'None' capability").
- Tool cards say how a call was allowed ("Approved for this session") instead
  of showing the audit code.
- Closing the side panel, the tool output or the sidebar gives the remaining
  panel the full space directly, instead of relying on the layout library to
  correct sizes that did not add up.
- The home screen calls Chat, Code and Research modes; "workspace" means a code
  folder everywhere.
- Failures that were handled silently (unreadable settings, an unavailable
  document library or credential store, a PDF reader that could not be
  memory-capped) are now logged.
- **Windows links:** rolling back a turn that created a junction no longer
  deletes the files the junction points at; deleting or renaming a junction in
  the code explorer no longer acts on the real folder; file search and the code
  graph no longer reach outside the workspace through one. A rollback lists
  what it left as it was.
- Editing a file with CRLF line endings keeps them, for the agent's edits, your
  own saves and reverts; the agent's file hashes now match across read and
  edit, so its edits to such files are accepted.
- Search results through the bundled ripgrep name files relative to the
  workspace (they were absolute, with your profile path), honour `.gitignore`
  outside git repositories, and skip `node_modules`; a full path inside the
  workspace is accepted.
- A malformed message or a storage error no longer closes the conversation's
  connection; a failure saving usage no longer fails the turn.
- The agent is told not to retry a tool you denied or declined; a denied
  capability is named instead of "read-only mode"; the usage breakdown books
  titles, research workers and the claim check as themselves.
- A second prompt that fails the same way as an earlier one shows its own
  error.
- A message sent while its file is still uploading to a new conversation is
  sent once the file is in; the press was ignored and the typed question
  erased (B-089).
- Answering research's clarifying questions with "No preference -- but…" no
  longer counts as "skip" (B-083), and a follow-up that earlier evidence
  cannot answer is researched instead of answered from model knowledge
  (B-084).
- The code map links calls through a module to the right function, never to
  a same-named one in another language or a test, and shows TypeScript path
  aliases as code, not packages (B-088); `graph_query` no longer turns
  `.github/…` into `github/…` (B-086).
- Sending a prompt to a local model no longer shows a frozen conversation for
  up to a minute: the model is loaded first and the wait is described (B-091).
- Test connection loads an Ollama model with the context a conversation uses,
  instead of its 262k maximum, which made the next message reload it (B-092).
- An Ollama model stays loaded between messages; it was unloaded five minutes
  after each use (B-093).
- A local turn reading a long prompt is no longer failed and retried after 90 s
  of silence (B-094).
- The accent swatches in Settings › Appearance each show their own colour; all
  of them showed the active one (B-095).
- A 500 from Ollama is reported as a server error, not as the broad
  `ollama_error` (B-096).
- **Research on a local model (ADR-038):**
  - research workers on a local model take turns, as intended; each run used
    to start three at once (B-097);
  - a worker that read the right pages but quoted none no longer leaves the
    report with no evidence: the best verbatim passages of those pages become
    its notes (B-098);
  - one page kept from automated readers no longer announces that web
    verification is unavailable (B-099);
  - DuckDuckGo searches are spaced two seconds apart, and a rate-limited one
    waits and asks again instead of failing every later search; while it
    stays blocked, research is pointed to Wikipedia and scholarly search
    (B-100);
  - a search a worker already ran points to its results instead of asking
    the engine again (B-101).
- **Final production review (B-102 – B-111):**
  - an Ollama that Flow starts no longer receives the backend's launch token
    or any provider key from its environment (B-102);
  - a slow-starting Ollama is waited for instead of started twice, so no
    server outlives Flow; an IPv6 loopback address works; and stopping Flow's
    Ollama at exit fits in the desktop's wait on Linux and macOS too
    (B-103 – B-105);
  - a repository map that fails to build no longer fails every later turn
    of the conversation (B-106);
  - the repeat-search guard lasts one turn, so a conversation can search a
    query again after an edit, a regenerate or a compaction (B-107);
  - a research worker keeps at most four quotes from pages it read, as
    documented (B-108);
  - Settings and the "no graph" chip no longer mention graphify, and the
    Linux package no longer names vLLM (B-109);
  - the research options under the message box sit on one row, with what the
    chosen depth and report style mean on the line below, and the attach icon
    lines up with the text (B-111).
- **Last verification (B-112 – B-118):**
  - on a computer with a discrete GPU beside an integrated one, the model runs
    on the discrete GPU: the integrated GPU Flow enables could otherwise take
    it and run it several times slower. A message sent while Ollama starts
    waits for that start to finish (B-112);
  - `THIRD_PARTY_NOTICES.txt` lists pywinpty, which the Windows backend ships
    (B-115);
  - in a small window (900 – 1100 px) the coding top bar no longer cuts the
    workspace name to a letter or wraps "no git" and the search key onto two
    lines (B-116);
  - code-graph updates are no longer written into a run's log, and an event
    sent before a run is recorded no longer fails to store (B-117);
  - a question typed while a first file creates the conversation stays in the
    box, so an Enter sends it once the file is in, instead of doing nothing
    (B-118).
- From the owner's review of the interface (2026-10-25):
  - the chat home's Projects section sits on the page's column instead of
    spanning the window (B-119);
  - eight buttons that rendered as bare browser buttons, including Projects'
    Create, are styled, and a test now fails on any class name without a rule
    (B-120);
  - toggling Think no longer reconnects the conversation and redraws the whole
    chat (B-121), and two quick clicks are saved in the order they were made
    (B-129);
  - an answer continued after the output limit streams as one message with
    Think on, as it is saved (B-128);
  - custom pricing offers only API models, and its button is styled (B-130);
  - jumping to a symbol from the code map's search no longer leaves the map
    blank until "Fit the whole map".

### Removed

- Research's Quick depth (a stored Quick becomes Standard), the plan review,
  clarifying questions, the Sources (site rules) and Budgets popovers, the run
  dock and its cost meters, and the "Model knowledge" strip above research
  conversations (ADR-040). Attached files and pasted links are still read
  first.
- The "Earlier messages summarized" panel in conversations (ADR-042);
  compaction itself is unchanged.
- The vLLM provider (managed and external) and its runtime routes, the native
  Anthropic adapter and generic OpenAI-compatible endpoints (ADR-035). Settings
  migration v12 archives such profiles, so their conversations still open and
  ask to be rebound, and their stored keys are deleted.
- Perplexica search, with its model and corpus settings and the
  "synthesized answer" path (ADR-037); settings migration v13 removes its
  profiles.
- From the code map: export (PNG, SVG, JSON, GraphML) and the
  `/codegraph/export` endpoint; the layout, colour, size and hops choices; the
  minimap; edge-kind toggles; "Path from here" and the `/codegraph/path`
  endpoint (the agent's `graph_query` still finds paths); the churn metric;
  and the Insights tab, with its hotspots and "unreferenced" lists.

### Security

- Content Security Policy on every response, redaction of secrets in every log
  handler, SSRF-guarded fetching with robots.txt and per-host pacing, and
  Electron fuses verified at build time. npm and pip audits are clean.
- Advisories published since 2026-10-25 (B-145):
  - `pypdf` is 6.21.4, against seven crafted-PDF hangs and memory blow-ups.
  - Two Pillow decoder advisories join B-114's reviewed list.
  - `minimatch` below 11.0.1, which is in the lint and build tooling only, is reviewed by ID in the new
    `scripts/audit-node.mjs`. CI now runs that script instead of plain `npm audit`; it fails on any
    other advisory, and on this one if it reaches a shipped dependency.
- Dependency advisories published since the review (B-113, B-114): DOMPurify
  3.4.17, Zod 4.6.7, Electron 43.8.3, Vite 8.1.6, Vitest 4.1.12, undici and
  fast-uri; pypdf 6.21.2, certifi 2026.10.23, filelock 4.2.4, setuptools and
  virtualenv. Pillow stays at 12.3.0: its fixes are in 13.0, which fastembed
  does not allow yet, and Flow never gives it an image to decode; the audit
  lists each of its advisories as a reviewed exception.
