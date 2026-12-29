# Using Flow

What Flow can do and where to find it. If you have not started it yet, begin with the
[quick start](../README.md#quick-start). Before you let it act on your computer, read
[Use Flow safely](USE_FLOW_SAFELY.md).

- [The first start](#the-first-start)
- [Models](#models)
- [Tasks and modes](#tasks-and-modes)
- [Work](#work)
- [Research](#research)
- [Web search](#web-search)
- [Code](#code)
- [The document library and memory](#the-document-library-and-memory)
- [Exporting, and coming back after a crash](#exporting-and-coming-back-after-a-crash)
- [Settings](#settings)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [If something goes wrong](#if-something-goes-wrong)

## The first start

A short setup asks for a model and a folder. Every step can be skipped: Flow opens without a model,
a folder or a search service, and all of it is in Settings later. After setup, every start opens a
new task.

A new task shows a greeting, the message box and a few suggestions. Type, or pick a suggestion to fill
the box. No task is made until you send the first message.

## Models

Flow runs a model in one of two ways:

- **Ollama**, on this computer. (Ollama can also run models in its own cloud; Flow shows those as cloud.)
- **OpenRouter**, in the cloud, with one API key and a searchable list of models.

Both are in **Settings → Providers & models**. **Discover** lists the models. **Test** checks that one
answers, and saves what it can do: its context and output limits, tools, images, PDF files and
reasoning. Flow refuses an input the model is known not to support before anything is sent. Changing the
address or the model clears reasoning settings that no longer fit.

A model that reasons shows its thinking in a collapsed card with a token count, apart from the answer. A
`~` marks a count that is estimated. The thinking is not sent back to the model as part of the answer.

Keys are kept in the credential store of the operating system (Windows Credential Manager, or the keyring
on Linux), never in Flow's database.

Tasks made with a provider that Flow no longer offers (vLLM, Anthropic, other OpenAI-compatible
addresses) still open with everything in them. **Use the current model** carries on with Ollama or
OpenRouter.

### A model on this computer

Install Ollama from [ollama.com](https://ollama.com) and pull a model, for example:

```text
ollama pull qwen3.5:2b
```

Flow does the rest:

- **It starts Ollama** when nothing answers at the profile's address, and stops it when Flow closes. An
  Ollama that you run yourself is used as it is.
- **It uses the graphics chip.** An Ollama that Flow starts may use the integrated GPU, which Ollama
  otherwise leaves off (on an Intel Arc it read prompts about four times as fast as the CPU). A computer that
  also has an NVIDIA or AMD GPU runs the model on that one.
- **It loads the model when Flow starts**, keeps it in memory until Flow closes, and unloads it then.
- **It says what a reply is waiting for:** starting Ollama, loading the model, or reading the
  conversation.

The chip beside Send shows whether the model is loading, in memory, not loaded or offline, with its
memory, CPU or GPU, and context. **Unload from memory** frees it; a message or **Load now** brings it
back.

**Settings → Providers & models → Local model** changes each of these: starting Ollama, the integrated
GPU, loading at start, the context window, how long the model stays loaded (until Flow closes, until
you unload it, or 30 or 5 minutes after its last use), reading an open task ahead of the next message,
and thinking by default. Thinking is off by default, because on a CPU it is most of the wait.
**Thinking** in the ＋ menu of the message box turns it on for one task.

## Tasks and modes

A conversation is **Work** or **Code**. The switch is at the top of the sidebar, and Ctrl+1 and Ctrl+2 do
the same. The mode is fixed when a conversation is made, so switching opens a new one. Research is not
a mode: it is a choice for the next message of a Work task. Chat and Research conversations of Flow 2.x
open in Work.

```text
sidebar | conversation and message box                | side panel: Steps · Outputs · In use
        | Code: commands, your shell and problems     | (Code adds Changes, Files and Graph)
```

- **The sidebar** has New task (New session in Code), Search, All tasks, Extensions, your projects and
  the recent tasks of this mode. A row says when its task needs you, is working, or failed, stopped or was
  interrupted.
- **All tasks** lists every task. Tick rows, or Select all, to delete several after one question. A
  deleted task can be brought back with **Undo** for a minute.
- **A task goes on when you open another one.** Task Center, in the top bar, lists what is running and
  can stop it.
- **While Flow works, type to steer it:** Enter sends your message to the agent at its next step, and
  Alt+Enter queues it to run next.
- **The side panel** (Ctrl+.) shows **Steps** (the plan as a checklist, then what ran), **Outputs** (the
  documents, canvas, or report and sources) and **In use** (the folder, the model and tools, and in Work
  the document library). It opens by itself once per task, when a run first makes a plan or an output.
- **Projects** group tasks and sessions, with instructions and files that each of them starts with.

Text you typed and did not save, in a file, a canvas or a report, is still there after a restart, unless
you turned history off.

## Work

Work answers, writes and researches, and does things on the computer where you let it:

- **Folders.** You grant one as Read, or Read and edit, for this task or always. Flow reads Word, PDF,
  Excel and PowerPoint files, and writes Word, Excel and PowerPoint. The version before is kept for 30
  days.
- **Connected apps** (Settings → Apps & connectors). Any MCP server you add, and the built-in Outlook and
  Teams, which need a Microsoft Entra app (client) id on that page until Flow ships its own. Tools that
  send stay blocked until you turn on Sending, and then ask every time.
- **Flow's own browser** (Settings → Browser), for sites that need clicking or filling in. It is Microsoft
  Edge with a profile of its own, without your sign-ins. On Linux it is an Edge, Chromium or Chrome found
  on `PATH`.
- **Your desktop apps** (Settings → Apps; Windows only, off until you turn it on). Work looks at and acts
  in the apps you share, with a "Flow is using…" bar on screen. **Ctrl+Alt+Shift+S** stops everything
  Flow is doing, from any window.
- **Skills.** Folders of instructions with a `SKILL.md`, in the `skills` folder of Flow's data folder.
  Settings → Apps & connectors lists them, says why one could not be read, and opens the folder. New tasks
  use them.

Work asks before it uses anything you have not shared, and always before it sends, submits, deletes, pays,
installs or signs in. It never types into a password field.

## Research

Choose **Research** in the ＋ menu of a Work task: Off, Standard or Deep. It says how the next message is
worked on, so one task can go from talking to research and back.

|                                    | Standard                 | Deep                                                                                |
| ---------------------------------- | ------------------------ | ----------------------------------------------------------------------------------- |
| Searches                           | Up to three              | One for each of four to six sub-questions, then up to three rounds to fill the gaps |
| Sources kept                       | Up to 10                 | Up to 25                                                                            |
| Pages read in full                 | The best 4               | Up to 12                                                                            |
| Result, unless you choose          | An answer with citations | A report, written section by section                                                |
| Time limit, for a slow local model | 4 minutes                | 10 minutes                                                                          |
| Most it spends on Tavily           | 6 credits                | 40 credits                                                                          |
| Most it spends on an API model     | US$0.50                  | US$2, but no more than your cap (US$0.50 by default)                                |

A stage ends as soon as its work is done, and each one has a fallback, so a slow model or search makes the
answer thinner rather than missing. Greetings and rewording are answered directly. A follow-up that the
evidence already covers is answered from it.

- **Format.** **Answer** is a cited answer in the conversation. **Report** is a cited report to open and
  download, as Markdown, HTML, PDF or Word, with its sources as BibTeX or RIS. A report takes the shape its
  question asks for: a comparison, a review, or a fact-check with a verdict.
- **Evidence.** Each source's text is split into numbered sentences, and the model only says which
  sentences support which claim, so every quote is the source's own words. Flow then checks that the numbers
  and dates of each cited statement are in its evidence. Deep also has a model judge the riskiest claims, and
  marks the ones it cannot confirm _(unverified)_. Hover over a `[n]` to see the excerpt.
- **Your own sources.** Attach text or PDF files, or paste links: the run reads them first and cites them.
  A PDF you link may be up to 20 MB; a page or PDF that research finds itself is read up to 2 MB. When one
  of yours cannot be read, the answer says why.
- **While it runs,** a block under your question shows the stage, the searches and the sources found.
  **Write now** writes the answer from what is there; **Stop** ends the run. A message sent meanwhile steers
  it ("prefer official sources"). Once the answer is being written, the message waits as your next one. An
  interrupted run offers **Resume** when you open the task again.
- **Afterwards,** the block suggests up to three questions to research next; one click starts that run.
- **Limited sources** on a run or a report means that no search service of yours was used, or it failed, or
  web search is off. Check the sources yourself.

The default mode, the spend cap, the model for research workers and the source rules are in
**Settings → Search & research**. **Settings → Usage → Research runs** lists the time and credits of each run.

## Web search

One choice, in the ＋ menu and in Settings, the same in Work and Code:

| Choice        | What it does                                                                          |
| ------------- | ------------------------------------------------------------------------------------- |
| Off           | The model has no web tools. Research uses only your files and library                 |
| Ask (default) | Asks before each search or page read, and in Research once for each round of searches |
| Auto          | Searches when it helps, without asking                                                |

"Allow web access this turn" covers the rest of the turn's searches and reads. It never covers a command or
a file change.

**Search services** are in Settings → Search & research: **Tavily**, **Exa** and **Brave** (each needs an
API key, which is only sent to that service), **SearXNG** (a server you run) and the built-in
**DuckDuckGo**, which needs no key. DuckDuckGo also stands in when the chosen service does not answer; a
notice says so, and "Fall back to built-in DuckDuckGo search" turns that off. Research also searches arXiv,
OpenAlex, Semantic Scholar and Wikipedia, which need no key. OpenAlex allows only a little use a day without
one; when that is used up, research goes on with arXiv.

## Code

Open a project folder and ask for a change, a fix or an explanation. The menu in the message box says how
far the agent may go:

| Mode           | What it may do                                                                                                                                            |
| -------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Ask            | Read and answer. It changes nothing and runs nothing                                                                                                      |
| Plan           | Read and write a plan. You approve it, and it goes on as Edit or Auto                                                                                     |
| Edit (default) | Asks before each edit and each command                                                                                                                    |
| Auto           | Edits, and runs tests, formatters, linters and commands that only read. Asks about the rest                                                               |
| Full auto      | Runs edits and commands in the project without asking; the network still asks. Off until you turn it on for a folder, in Settings → Permissions & sandbox |

In every mode Flow asks before a command reaches outside the project, changes Windows or shows a file of
secrets. The chip in the top bar says where commands run. **Only Docker isolates them:** on your own computer the rules decide what runs, and a
program the agent starts has your rights. See [CODING_AGENT.md](CODING_AGENT.md) for what is enforced and
what is not.

- **Reviewing.** The review dialog shows the change. You can approve it, edit it first, approve the rest of
  this turn's file changes, **Always allow** a command in this folder, or reject it and say what to do
  instead.
- **Undo and Rewind.** After a turn that changed files, a card says what really changed and offers **Undo**.
  **Rewind** on one of your messages goes back in the files, the messages, or both; what came after is kept
  as another version. The Changes tab lists changes by turn and can revert a file or a whole turn. Reverting a turn starts with the newest change, stops at the first file
  that changed since, and says how far it got.
- **Checks.** After an edit, Flow runs the project's own tests and linters and gives new failures back to
  the model.
- **Long commands.** The agent can run a development server or a long test in the background. It stops when
  you leave the conversation.
- **Your own shell** is in the **Shell** tab below the conversation, in the project's folder. It keeps
  running until you end it or close Flow.
- **Files.** The Files tab creates, opens, edits, saves, renames and deletes files and folders. These are
  your own actions, recorded in the audit log; they do not change what the agent may do.
- **Mentions.** `@` completes file paths and code symbols.
- **Commands.** `/fix`, `/review`, `/explain`, `/tour`, `/init` (writes `CODE_CHAT.md`, which every run then
  reads), `/compact` and `/clear`. Your own go into `.codechat/commands/*.md` or `.claude/commands/*.md`.

### The code map

Flow parses a project with tree-sitter (Python, JavaScript, TypeScript, Rust, Go, Java, C and C++) into a
graph of files, symbols, imports, calls, inheritance and tests. This happens on your computer, without a model,
and the index is kept in Flow's data folder, never in the project. It follows changes to the files; Settings →
Code graph can turn that off. The agent asks the graph where something is defined, what calls it, and what
breaks if it changes.

The **Graph** tab has two views:

- **Map** draws the graph. Zoom from areas to folders, files and symbols. Select one for its code, callers,
  imports and tests; double-click it to open it at its line, or ask about it in the conversation. Select a link
  to see what it carries. **Filters** hides tests or external packages. **Impact** shows what a change would reach, and
  **Changes** what this conversation changed. **Open the code map** in the top bar uses the whole window.
- **Overview** is a first read of a project: where to start, its main areas, the files the rest leans on, its
  dependencies and any import cycles.

A **repository map** (the most connected files, about 1,500 tokens) can be added to each conversation in
Settings → Code graph. It is off by default: on a small local model it lost more tasks than it won
([the measurements](evals/2026-11-05-coding-comparison.md)).

## The document library and memory

Both need Memory, which is off until you turn it on in **Settings → Memory**.

**The library** is under In use in a Work task. Add text, Markdown, source code, PDF or Word files of up to
20 MB each, or a public web page by its address. Any later Work task can search them, and the passages it
uses appear as citations that name the document. The first document downloads the search model (about 130 MB),
so it takes longer. A document that could not be indexed stays in the list with the reason and a Reindex
button; reindexing asks for the file again, because only its text is stored.

**Recall** lets Flow find what was said earlier in this conversation, or in all of them when you ask.

Everything stays on your computer unless you choose a Qdrant server of your own
([details](DEVELOPMENT.md#memory-and-qdrant)).

## Exporting, and coming back after a crash

A task's settings export it as Markdown, Word, PDF, HTML or JSON. JSON keeps every version of the
conversation and can be imported again; Word, PDF and HTML take up to 5 MB of text. In the desktop app, a
saved file offers **Show in folder**.

After a crash or a power cut, your question and what was written until then are back in the task at the next
start, and the last answer is marked "Incomplete answer". A task with history turned off is not restored.

## Settings

Settings opens over the task you are in, which stays as it is. Every change is saved as you make it.

- **Appearance:** light, dark or the computer's theme, six theme families (Flow, Flow classic, Aurora,
  Forest, Sand, Mono), an accent colour, text size from 80 to 200 %, and reduced motion.
- **Desktop:** Launch on startup (the installed app on Windows), Reopen the window at its last size and place,
  Open logs when startup fails, and Notify me when Flow needs me, or a long run ends. **Open Flow's data
  folder** is here too; [Runtime data](DEVELOPMENT.md#runtime-data) says what is in it.
- **Privacy & retention:** how long tasks are kept (90 days by default, except pinned ones) and the audit log
  (30 days).
- **Diagnostics:** the state of the backend, and **Export diagnostics**.

Closing the window while something runs asks first, because closing stops it. Anything destructive asks in a
dialog whose safe choice is selected; Escape always means no.

## Keyboard shortcuts

| Action                                                             | Default              |
| ------------------------------------------------------------------ | -------------------- |
| Command palette: find a task, folder, setting or command           | Ctrl+K               |
| New task or session                                                | Ctrl+N               |
| Switch to Work, or to Code                                         | Ctrl+1, Ctrl+2       |
| Show or hide the sidebar                                           | Ctrl+B               |
| Show or hide the side panel                                        | Ctrl+.               |
| Show tool output                                                   | Ctrl+J               |
| Collapse or expand searching and thinking                          | Ctrl+Shift+E         |
| Send, or a new line                                                | Enter, Shift+Enter   |
| Queue a message to run next                                        | Alt+Enter            |
| Stop the reply in progress                                         | Esc                  |
| Copy the last response                                             | Ctrl+Shift+C         |
| The list of shortcuts                                              | Ctrl+/               |
| **Stop everything Flow is doing**, from any window, while it works | **Ctrl+Alt+Shift+S** |

The stop key and most of the others can be changed in Settings → Keyboard shortcuts.

## If something goes wrong

- **`npm start` fails with a Python error.** Check that `backend/.venv` exists and holds Python 3.12 or newer.
  If not, delete it and run setup again.
- **Flow says that the backend could not start.** Choose **Try again**, or **Open logs** to see why.
- **A card above a task asks you to set up or check a model.** The model it used was removed, or did not
  answer its last test. You can still read the task. Choose **Use the current model**, or pick and test one in
  Settings → Providers & models.
- **A run or a report says "Limited sources".** See [Research](#research). Add a search service in
  Settings → Search & research.
- **Code search is slow in a checkout.** The packaged app brings ripgrep. From source, install it
  (`winget install BurntSushi.ripgrep.MSVC`) or set `FLOW_RG` to an `rg` executable.
- **The stop key does nothing.** Another app holds that combination; Flow says so when it finds out. Choose
  another in Settings → Keyboard shortcuts.
- **Anything else.** Settings → Diagnostics → **Export diagnostics** writes a zip of logs, versions and health
  checks, without keys, conversations or search words, that you can attach to a report.
