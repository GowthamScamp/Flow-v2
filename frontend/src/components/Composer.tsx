import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowUp, FileCode, Library, Loader2, Paperclip, Pencil, Square } from "lucide-react";
import { toBase64 } from "../api/base64";
import { backend } from "../api/client";
import { useSession } from "../store/session";
import { appModeOf, requestNewItem } from "../lib/modeMemory";
import { ResearchOptions } from "./research/ResearchOptions";
import { ResearchChip } from "./research/ResearchChip";
import { draftFor, FOCUS_COMPOSER_EVENT, NO_FILES, useComposer } from "../store/composer";
import type { AttachmentInfo } from "../ws/events";
import { AttachmentChip } from "./MessageControls";
import { FollowupQueue } from "./FollowupQueue";
import { useFollowups } from "../store/followups";
import { ComposerMenu } from "./ComposerMenu";
import { ThinkToggle, useThinkToggle } from "./ThinkToggle";
import { useWebSearchChoice, WebSearchMenu } from "./WebSearchMenu";
import {
  applyMention,
  completedMentions,
  flattenTree,
  mentionAt,
  rankPaths,
  removeMention,
  type MentionCandidate,
  type MentionToken,
} from "./mentions";

/** Mirrors backend/app/attachments.py; the server re-checks every limit. */
const MAX_ATTACHMENTS = 10;
const MAX_UPLOAD_BYTES = 32 * 1024 * 1024;
/** Mirrors PromptMessage in backend/app/realtime/schemas.py. */
const MAX_PROMPT_KB = 64;
/** Mirrors ResearchControlMessage there: a direction for research under way. */
const MAX_DIRECTION_CHARACTERS = 1_000;
const ATTACH_ACCEPT =
  "image/png,image/jpeg,image/gif,image/webp,application/pdf,text/*," +
  ".md,.markdown,.txt,.csv,.json,.yaml,.yml,.toml,.ini,.log,.py,.js,.jsx,.ts,.tsx," +
  ".go,.rs,.java,.c,.h,.cpp,.cs,.rb,.php,.sh,.sql,.html,.css";

/** Tallest the prompt box may grow before it scrolls its own content. */
const MAX_COMPOSER_HEIGHT = 216;

/**
 * Grow the prompt box to fit what has been typed, and no further.
 *
 * A `<textarea rows={1}>` keeps its one-line intrinsic height forever and
 * scrolls its own content, so a two-line prompt was read through a slot barely
 * taller than the caret. The height has to be measured and assigned; there is
 * no CSS-only equivalent.
 *
 * The reset before measuring is `0px`, not `auto`. `scrollHeight` never reports
 * less than the element's own padding box, so it can only be trusted once that
 * box has been collapsed — and `auto` does not collapse it: it resolves through
 * `rows`, `min-height`, and intrinsic sizing, any one of which can hold the box
 * open and make an *empty* textarea measure its way straight to the ceiling.
 * That is what happened here. From `0px` the reading is content plus padding
 * and nothing else, and the bounds are applied in JS rather than left to CSS,
 * so the height is decided in one place that a test can pin.
 */
function useAutoGrow(ref: React.RefObject<HTMLTextAreaElement | null>, value: string): void {
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;

    const apply = () => {
      element.style.height = "0px";
      const content = element.scrollHeight;
      element.style.height = `${Math.min(content, MAX_COMPOSER_HEIGHT)}px`;
      // Only scroll once there is genuinely more text than fits, so a short
      // prompt never shows a scrollbar it does not need.
      element.style.overflowY = content > MAX_COMPOSER_HEIGHT ? "auto" : "hidden";
    };

    apply();

    // One pass is not enough. At mount the composer is measured before the
    // resizable panels have taken their stored sizes and before the webfont has
    // swapped in, and a reading taken then can be wildly too large — it landed
    // on the ceiling and stayed there, because the only trigger to re-measure
    // was the text changing and an untouched prompt never changes. Re-measure
    // once the frame has settled, and again whenever the window resizes, since
    // a narrower composer rewraps the same text onto more lines.
    const frame = requestAnimationFrame(apply);
    window.addEventListener("resize", apply);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", apply);
    };
  }, [ref, value]);
}

/** How many completions the menu offers at once. */
const MAX_MENTION_CANDIDATES = 8;

/** How long the workspace's file list is reused before @ asks for it again. */
const PATHS_FRESH_MS = 15_000;

/** Keep the highlighted row of a completion menu in view as the keys move it. */
function useRowInView(id: string | undefined): void {
  useEffect(() => {
    if (id) document.getElementById(id)?.scrollIntoView?.({ block: "nearest" });
  }, [id]);
}

/** The prompt input at the bottom of the conversation. Enter sends; Shift+Enter newlines. */
export function Composer({
  workspaceId,
  modelChip,
  approval,
}: {
  workspaceId?: string;
  /** The conversation's model, beside Send (Workbench supplies it). */
  modelChip?: React.ReactNode;
  /** How the agent may act (Code's permission picker), before the model. */
  approval?: React.ReactNode;
}) {
  const text = useComposer((state) => state.draft);
  const setText = useComposer((state) => state.setDraft);
  const clearDraft = useComposer((state) => state.clearDraft);
  const carryDraft = useComposer((state) => state.carryDraft);
  const setDraftContext = useComposer((state) => state.setContext);
  const setFiles = useComposer((state) => state.setFiles);
  /** Files being uploaded, by the task they are for. */
  const [uploads, setUploads] = useState<Record<string, number>>({});
  /** Every upload under way, whichever task it is for. */
  const uploadsInFlight = useRef(0);
  /** The new task's box a first file is being attached in: the upload creates
   * the task, and the box carries on as that task's. */
  const [creating, setCreating] = useState<string | null>(null);
  /** A send asked for while files were still uploading (the ref for the
   * upload in flight, which closes over an older render). */
  const [sendQueued, setSendQueued] = useState(false);
  const sendQueuedRef = useRef(false);
  const queueSend = (queued: boolean) => {
    sendQueuedRef.current = queued;
    setSendQueued(queued);
  };
  const [dragging, setDragging] = useState(false);
  const [attachmentStatus, setAttachmentStatus] = useState("");
  // Files the prompt could not carry whole -- binary, or larger than the inline
  // caps. They used to be dropped with a note, or attached as a fragment with
  // nothing said about the rest; the library can hold all of it.
  const [libraryCandidates, setLibraryCandidates] = useState<File[]>([]);
  const [libraryBusy, setLibraryBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const busy = useSession((s) => s.busy);
  const submitting = useSession((s) => s.submitting);
  const stopping = useSession((s) => s.stopping);
  const connected = useSession((s) => s.connected);
  const sessionId = useSession((s) => s.sessionId);
  const transportEnabled = useSession((s) => s.transportEnabled);
  const mode = useSession((s) => s.mode);
  // One box for a new task, research on or off.
  const draftContext = sessionId ? `session:${sessionId}` : `draft:${appModeOf(mode)}`;
  const draftContextRef = useRef(draftContext);
  draftContextRef.current = draftContext;
  const attachments = useComposer((state) => state.files[draftContext] ?? NO_FILES);
  const uploading =
    (uploads[draftContext] ?? 0) +
    (creating !== null && creating !== draftContext ? (uploads[creating] ?? 0) : 0);
  const { on: thinkOn } = useThinkToggle();
  const { value: webValue } = useWebSearchChoice();
  const steerResearch = useSession((s) => s.steerResearch);
  const steerAgent = useSession((s) => s.steerAgent);
  const enqueueFollowUp = useFollowups((s) => s.enqueue);
  const compactNext = useSession((s) => s.compactNext);
  const sendPrompt = useSession((s) => s.sendPrompt);
  const stop = useSession((s) => s.stop);
  const editing = useSession((s) => s.editing);
  const cancelEdit = useSession((s) => s.cancelEdit);
  const ensureSession = useSession((s) => s.ensureSession);
  // The project's own commands; a built-in keeps its name.
  const [customCommands, setCustomCommands] = useState<readonly CustomCommand[]>([]);
  useEffect(() => {
    if (mode !== "coding" || !workspaceId) {
      setCustomCommands([]);
      return;
    }
    let current = true;
    backend
      .workspaceCommands(workspaceId)
      .then((result) => {
        if (current) setCustomCommands(result.commands);
      })
      .catch(() => {
        // Only a convenience: the built-in commands still work.
        if (current) setCustomCommands([]);
      });
    return () => {
      current = false;
    };
  }, [mode, workspaceId]);
  const builtIn = SLASH_COMMANDS[mode] ?? [];
  const taken = new Set(builtIn.map(([name]) => name));
  const available = customCommands.filter((item) => !taken.has(`/${item.name}`));
  const commands: readonly (readonly [string, string])[] = [
    ...builtIn,
    ...available.map((item) => [`/${item.name}`, item.description] as const),
  ];
  // -- / commands ---------------------------------------------------------
  // Open while the text is one word starting with "/", narrowed by what is
  // typed: that very name, then names that start with it, then the rest that
  // contain it.
  const typedCommand = /^\s*(\/\S*)$/.exec(text)?.[1].toLowerCase() ?? null;
  const [commandsClosed, setCommandsClosed] = useState(false);
  const [activeCommand, setActiveCommand] = useState(0);
  const commandRank = (name: string): number => {
    const known = name.toLowerCase();
    if (typedCommand === null || !known.includes(typedCommand.slice(1))) return -1;
    return known === typedCommand ? 0 : known.startsWith(typedCommand) ? 1 : 2;
  };
  const matchingCommands = commandsClosed
    ? []
    : commands
        .filter(([name]) => commandRank(name) >= 0)
        .sort(([a], [b]) => commandRank(a) - commandRank(b));
  const commandsOpen = matchingCommands.length > 0;
  const commandAt = Math.min(activeCommand, matchingCommands.length - 1);
  useAutoGrow(inputRef, text);
  const keysId = useId();

  // -- @ mentions --------------------------------------------------------
  const [mention, setMention] = useState<MentionToken | null>(null);
  const [candidates, setCandidates] = useState<MentionCandidate[]>([]);
  const [activeCandidate, setActiveCandidate] = useState(0);
  // The file list is fetched once per workspace and filtered locally: the tree
  // is already capped at 2,000 entries server-side, and a request per keystroke
  // would be both slower and noisier than filtering an array.
  const pathsRef = useRef<{ workspaceId: string; paths: string[]; at: number } | null>(null);

  /** The same token stays the same object, so the highlight is not reset. */
  const updateMention = useCallback((next: MentionToken | null) => {
    setMention((current) =>
      current &&
      next &&
      current.query === next.query &&
      current.start === next.start &&
      current.end === next.end
        ? current
        : next,
    );
  }, []);

  const refreshMention = useCallback(() => {
    const element = inputRef.current;
    if (!element) return;
    updateMention(mentionAt(element.value, element.selectionStart ?? element.value.length));
  }, [updateMention]);

  useEffect(() => {
    if (!mention || !workspaceId) {
      setCandidates([]);
      return;
    }
    let cancelled = false;
    setActiveCandidate(0);

    void (async () => {
      const known = pathsRef.current;
      // Asked for again as a new @ is typed: the agent adds files as it works,
      // and a list kept for good never offered them.
      const stale = mention.query === "" && known && Date.now() - known.at > PATHS_FRESH_MS;
      if (known?.workspaceId !== workspaceId || stale) {
        try {
          const tree = await backend.workspaceTree(workspaceId);
          pathsRef.current = { workspaceId, paths: flattenTree(tree.entries), at: Date.now() };
        } catch {
          // A workspace that cannot be listed still allows symbol mentions.
          pathsRef.current = {
            workspaceId,
            paths: known?.workspaceId === workspaceId ? known.paths : [],
            at: Date.now(),
          };
        }
      }
      if (cancelled) return;
      const files: MentionCandidate[] = rankPaths(
        pathsRef.current?.paths ?? [],
        mention.query,
        MAX_MENTION_CANDIDATES,
      ).map((path) => ({ value: path, label: path, kind: "file" }));

      // Symbols cost a graph query, so they are only worth asking for once
      // enough has been typed to narrow them.
      let symbols: MentionCandidate[] = [];
      if (mention.query.trim().length >= 2) {
        try {
          const found = await backend.codeGraphSearch(workspaceId, mention.query, 5);
          symbols = found
            // Files already come from the path list above; only symbols inside
            // a file add anything here.
            .filter((symbol) => symbol.path && symbol.kind !== "file" && symbol.kind !== "package")
            .map((symbol) => ({
              value: symbol.line ? `${symbol.path}:${symbol.line}` : symbol.path!,
              label: symbol.qualname ?? symbol.label ?? symbol.id,
              detail: symbol.path ?? undefined,
              kind: "symbol" as const,
            }));
        } catch {
          // The graph is still building or switched off. Files alone are still useful.
          symbols = [];
        }
      }
      if (cancelled) return;
      // Files first: a path is what the user is usually reaching for, and a
      // symbol expands to a path anyway.
      setCandidates([...files, ...symbols].slice(0, MAX_MENTION_CANDIDATES));
    })();

    return () => {
      cancelled = true;
    };
  }, [mention?.query, workspaceId, mention]);

  const mentionOpen = mention !== null && candidates.length > 0;
  const activeRow = mentionOpen
    ? `composer-mention-${activeCandidate}`
    : commandsOpen
      ? `composer-command-${commandAt}`
      : undefined;
  useRowInView(activeRow);
  const mentioned = useMemo(
    () => (workspaceId ? completedMentions(text) : []),
    [text, workspaceId],
  );

  function chooseCandidate(candidate: MentionCandidate) {
    if (!mention) return;
    const result = applyMention(text, mention, candidate.value);
    setText(result.text);
    setMention(null);
    setCandidates([]);
    // Restore the caret after React has written the new value, or the browser
    // parks it at the end and the rest of the prompt becomes unreachable.
    requestAnimationFrame(() => {
      const element = inputRef.current;
      if (!element) return;
      element.focus();
      element.setSelectionRange(result.caret, result.caret);
    });
  }

  /** Put a chosen command in the box, ready for what comes after it. */
  function chooseCommand(command: string) {
    setText(`${command} `);
    setActiveCommand(0);
    inputRef.current?.focus();
  }

  // A first prompt (or a first attachment) creates its session mid-flight,
  // which changes the draft context under it. That is the same conversation
  // continuing, not a switch: what is being sent, and what the box says about
  // it, stay. Named, so a switch to another task meanwhile is still a switch.
  const sendingFrom = useRef<string | null>(null);
  const previousContextRef = useRef(draftContext);

  useEffect(() => {
    const previous = previousContextRef.current;
    previousContextRef.current = draftContext;
    setDraftContext(draftContext);
    if (previous === draftContext) return;
    // The task that this box's own first message or file made, or another one?
    const { sessionId: shown, createdSessionId } = useSession.getState();
    const mine = shown !== null && shown === createdSessionId;
    if (mine && creating === previous) {
      // An attachment's upload is what created the session: what was typed
      // moves with the context in the same render. Carried a frame later, the
      // box sat empty in between, and an Enter there sent nothing and said
      // nothing (B-118).
      carryDraft(previous);
      return;
    }
    if (mine && sendingFrom.current === previous) return;
    // Another task. Its own files and draft are shown; a message that was
    // waiting for the last task's upload stays there, unsent.
    sendQueuedRef.current = false;
    setSendQueued(false);
    setLibraryCandidates([]);
    setAttachmentStatus("");
  }, [creating, draftContext, setDraftContext, carryDraft]);

  // Another surface (the code map's "Ask in chat") filled the draft: take
  // focus, caret at the end, so the question can be edited or sent.
  useEffect(() => {
    const focusDraft = () =>
      requestAnimationFrame(() => {
        const element = inputRef.current;
        if (!element) return;
        element.focus();
        element.setSelectionRange(element.value.length, element.value.length);
      });
    window.addEventListener(FOCUS_COMPOSER_EVENT, focusDraft);
    return () => window.removeEventListener(FOCUS_COMPOSER_EVENT, focusDraft);
  }, []);

  // Editing an earlier prompt loads it, with its files, into the box.
  // What the box held before comes back when the edit ends, sent or not.
  const endEdit = useCallback(() => {
    const { setAside: aside } = useComposer.getState();
    if (!aside) return;
    useComposer.setState({ setAside: null });
    draftFor(aside.context, aside.text);
    setFiles(aside.context, aside.files);
  }, [setFiles]);
  const sendingEdit = useRef(false);
  useEffect(() => {
    if (!editing) {
      // Ended by something else: another task was opened over it.
      if (!sendingEdit.current) endEdit();
      return;
    }
    const context = draftContextRef.current;
    const left = useComposer.getState().setAside;
    if (left && left.context !== context) endEdit();
    const { setAside: aside, draft, files } = useComposer.getState();
    // The same edit, back on screen after a project's page: as it was left.
    if (aside?.context === context && aside.seq === editing.seq) return;
    useComposer.setState({
      setAside: aside
        ? { ...aside, seq: editing.seq }
        : { context, seq: editing.seq, text: draft, files: files[context] ?? NO_FILES },
    });
    setText(editing.text);
    setFiles(context, editing.attachments);
    requestAnimationFrame(() => inputRef.current?.focus());
  }, [editing, endEdit, setFiles, setText]);

  function stopEditing() {
    endEdit();
    cancelEdit();
  }

  /** After words reach a running task: what else is in the box does not go. */
  function sentToRun() {
    clearDraft(useComposer.getState().context);
    setAttachmentStatus(
      attachments.length
        ? "The files stay here: they go with your next message, once this run ends."
        : "",
    );
  }

  async function submit(asFollowUp = false) {
    const word = text.trim();
    // What the box does itself, before anything is said to the agent: typed
    // during a run, "/clear" used to be sent to it as an instruction.
    if (mode === "coding" && word === "/clear") {
      clearDraft(useComposer.getState().context);
      requestNewItem();
      return;
    }
    if (mode === "coding" && word === "/compact") {
      if (busy) setAttachmentStatus("Compacting has to wait until this run ends.");
      else if (compactNext()) clearDraft(useComposer.getState().context);
      else setAttachmentStatus("Not connected yet, so nothing was compacted. Try again shortly.");
      return;
    }
    const expanded = word ? expandSlashCommand(word, commands, available) : "";
    // As the server counts it: a letter of Tamil or Chinese takes three bytes.
    const kilobytes = Math.ceil(new TextEncoder().encode(expanded).length / 1024);
    if (kilobytes > MAX_PROMPT_KB) {
      // The server refuses it, after the box has been emptied.
      setAttachmentStatus(
        `This message is too long to send: ${kilobytes.toLocaleString()} KB of text, and one can ` +
          `hold ${MAX_PROMPT_KB} KB. Save the long part as a text file and attach it.`,
      );
      return;
    }
    if (busy && asFollowUp && sessionId && word) {
      // Alt+Enter while the agent works: run this next, as its own prompt.
      if (enqueueFollowUp(sessionId, expanded)) sentToRun();
      else setAttachmentStatus("The queue is full. Send or remove a queued message first.");
      return;
    }
    if (busy && mode === "research" && expanded.length > MAX_DIRECTION_CHARACTERS) {
      // Refused by the server too, after the box has been emptied.
      setAttachmentStatus(
        `That is ${expanded.length.toLocaleString()} characters, and research that is running ` +
          `takes ${MAX_DIRECTION_CHARACTERS.toLocaleString()} at a time. Shorten it, or press ` +
          "Alt+Enter to send it when this ends.",
      );
      return;
    }
    if (busy && word) {
      // A run keeps the composer open: what is typed steers it. A Work or Code
      // agent reads it at its next step.
      if (mode === "research" ? steerResearch(expanded) : steerAgent(expanded)) sentToRun();
      else setAttachmentStatus("That did not reach the running task. Your text is still here.");
      return;
    }
    if (uploading && text.trim() && !busy) {
      // Sent the moment the files are in: dropping the press silently left a
      // typed question unsent with nothing on screen saying why.
      queueSend(true);
      setAttachmentStatus("Sends when the files finish uploading…");
      return;
    }
    if ((!word && !attachments.length) || busy || submitting || uploading) return;
    const typedIn = useComposer.getState().context;
    const typed = text;
    const prompt = expanded || "Review the attached files and help with their contents.";
    const fromDraft = typedIn.startsWith("draft:");
    sendingFrom.current = fromDraft ? typedIn : null;
    sendingEdit.current = editing !== null;
    let sent: boolean;
    try {
      sent =
        attachments.length || editing
          ? await sendPrompt(prompt, {
              attachments: [...attachments],
              ...(editing ? { branchFrom: editing.seq } : {}),
            })
          : await sendPrompt(prompt);
    } finally {
      sendingFrom.current = null;
      sendingEdit.current = false;
    }
    if (!sent) {
      // If the send created a session before failing, the composer now shows
      // that session's (empty) draft. Carry the prompt over so "preserved" is
      // true of what is on screen. A task's own draft stays with that task, and
      // the prompt stays where it was typed when another task was opened.
      if (useComposer.getState().context !== typedIn) {
        const { sessionId: shown, createdSessionId } = useSession.getState();
        if (!fromDraft || shown === null || shown !== createdSessionId) return;
        clearDraft(typedIn);
        setText(typed);
      }
      // Said without guessing at the cause: a dropped connection and a session
      // that could not start both land here, and the reason, when there is
      // one, is already in the transcript.
      setAttachmentStatus("The prompt was not sent. Your draft is preserved.");
      return;
    }
    clearDraft(typedIn);
    setFiles(typedIn, []);
    setAttachmentStatus("");
    endEdit();
  }

  /**
   * Upload files for the next prompt. The server checks each by its content
   * (image, PDF or text) and its size, and says why when it refuses one.
   */
  async function attach(offered: File[]) {
    if (!offered.length) return;
    const room = MAX_ATTACHMENTS - attachments.length - uploading;
    const selected = offered.slice(0, Math.max(0, room));
    const notes: string[] = [];
    if (offered.length > selected.length) {
      notes.push(`A message can carry at most ${MAX_ATTACHMENTS} files.`);
    }
    if (!selected.length) {
      setAttachmentStatus(notes.join(" "));
      return;
    }
    // The files are for this task, whichever one is on screen when they are in.
    const from = draftContext;
    let owner = from;
    const count = (context: string, change: number) =>
      setUploads((current) => {
        const next = { ...current, [context]: (current[context] ?? 0) + change };
        if (next[context] <= 0) delete next[context];
        return next;
      });
    uploadsInFlight.current += selected.length;
    count(owner, selected.length);
    if (from.startsWith("draft:")) setCreating(from);
    const added: AttachmentInfo[] = [];
    const refused: File[] = [];
    try {
      const session = await ensureSession();
      if (!session) {
        // A send waiting on these files must not go without them.
        queueSend(false);
        setAttachmentStatus(
          "Connect a model in Settings first: files belong to a task or session.",
        );
        return;
      }
      if (owner !== `session:${session}`) {
        count(owner, -selected.length);
        owner = `session:${session}`;
        count(owner, selected.length);
      }
      for (const file of selected) {
        if (file.size > MAX_UPLOAD_BYTES) {
          notes.push(`${file.name} is larger than 32 MB.`);
          refused.push(file);
          continue;
        }
        try {
          const bytes = new Uint8Array(await file.arrayBuffer());
          added.push(
            await backend.uploadAttachment({
              filename: file.name,
              media_type: file.type || "application/octet-stream",
              content_base64: toBase64(bytes),
              session_id: session,
            }),
          );
        } catch (cause) {
          notes.push(`${file.name}: ${cause instanceof Error ? cause.message : String(cause)}`);
          refused.push(file);
        }
      }
      // Before the count drops: a send waiting for these files goes then.
      if (added.length) setFiles(owner, (items) => [...items, ...added]);
      if (draftContextRef.current !== owner) return;
      // A file the prompt cannot carry may still belong in the library.
      setLibraryCandidates(refused);
      if (refused.length) {
        notes.push("Add to the library to keep it searchable instead.");
        // A send waiting on these files waits for the user instead: the
        // message would otherwise go without them, and this note with it.
        if (sendQueuedRef.current) notes.push("Your message was not sent.");
        queueSend(false);
      }
      setAttachmentStatus(notes.join(" "));
    } finally {
      uploadsInFlight.current -= selected.length;
      count(owner, -selected.length);
      setCreating(null);
    }
  }

  // The send asked for during an upload, once the files are in.
  const submitRef = useRef(submit);
  submitRef.current = submit;
  useEffect(() => {
    if (!sendQueued || uploading || uploadsInFlight.current > 0) return;
    sendQueuedRef.current = false;
    setSendQueued(false);
    void submitRef.current();
  }, [sendQueued, uploading]);

  async function removeAttachment(item: AttachmentInfo) {
    setFiles(draftContext, (items) => items.filter((entry) => entry.id !== item.id));
    // Files still referenced by an earlier message (an edit) stay on the server.
    if (editing?.attachments.some((entry) => entry.id === item.id)) return;
    await backend.deleteAttachment(item.id).catch(() => undefined);
  }

  /** Put the files the prompt could not carry into the chat document library. */
  async function addCandidatesToLibrary() {
    if (libraryBusy || !libraryCandidates.length) return;
    setLibraryBusy(true);
    const added: string[] = [];
    let waiting = libraryCandidates;
    try {
      for (const file of libraryCandidates) {
        await backend.addDocument({
          filename: file.name,
          content_base64: toBase64(new Uint8Array(await file.arrayBuffer())),
          ...(file.type ? { media_type: file.type } : {}),
        });
        added.push(file.name);
        waiting = waiting.filter((item) => item !== file);
      }
      setAttachmentStatus(
        `${added.join(", ")} added to the library. ` +
          `Ask about ${added.length === 1 ? "it" : "them"} in any Work task.`,
      );
    } catch (cause) {
      // The offer stays for what was not stored, so the user can retry it
      // without adding the others a second time.
      setAttachmentStatus(
        `Could not add to the library: ${cause instanceof Error ? cause.message : String(cause)}`,
      );
    } finally {
      setLibraryCandidates(waiting);
      setLibraryBusy(false);
    }
  }

  return (
    <div
      className={`composer${dragging ? " composer-dragging" : ""}`}
      onDragOver={(event) => {
        if (!Array.from(event.dataTransfer.types).includes("Files")) return;
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false);
      }}
      onDrop={(event) => {
        if (!event.dataTransfer.files.length) return;
        event.preventDefault();
        setDragging(false);
        void attach(Array.from(event.dataTransfer.files));
      }}
    >
      {commandsOpen && (
        <div
          className="slash-menu"
          id="composer-command-menu"
          role="listbox"
          aria-label="Slash commands"
        >
          {matchingCommands.map(([command, detail], index) => (
            <button
              key={command}
              id={`composer-command-${index}`}
              type="button"
              role="option"
              tabIndex={-1}
              aria-selected={index === commandAt}
              className={index === commandAt ? "active" : undefined}
              // The textarea keeps focus, as in the @ menu below.
              onMouseDown={(event) => event.preventDefault()}
              onMouseMove={() => setActiveCommand(index)}
              onClick={() => chooseCommand(command)}
            >
              <code>{command}</code>
              <span>{detail}</span>
            </button>
          ))}
        </div>
      )}

      {mentionOpen && (
        <div
          className="mention-menu"
          id="composer-mention-menu"
          role="listbox"
          aria-label="Insert a file or symbol"
        >
          {candidates.map((candidate, index) => (
            <button
              key={`${candidate.kind}:${candidate.value}`}
              id={`composer-mention-${index}`}
              role="option"
              tabIndex={-1}
              aria-selected={index === activeCandidate}
              className={index === activeCandidate ? "active" : undefined}
              // The textarea must keep focus: a blur would close the menu
              // before the click ever lands on it.
              onMouseDown={(event) => event.preventDefault()}
              onMouseEnter={() => setActiveCandidate(index)}
              onClick={() => chooseCandidate(candidate)}
            >
              {candidate.kind === "symbol" ? (
                <FileCode aria-hidden size={13} />
              ) : (
                <Paperclip aria-hidden size={13} />
              )}
              <code>{candidate.label}</code>
              {candidate.detail && <span>{candidate.detail}</span>}
            </button>
          ))}
        </div>
      )}

      <FollowupQueue
        onEdit={(queued) => {
          setText(text.trim() ? `${text}\n\n${queued}` : queued);
          requestAnimationFrame(() => inputRef.current?.focus());
        }}
      />
      <div className="composer-row">
        {editing && (
          <div className="composer-editing" role="status">
            <Pencil aria-hidden size={13} />
            <span>
              Editing an earlier message. Sending it keeps the current answer as another version.
            </span>
            <button onClick={stopEditing}>Cancel</button>
          </div>
        )}
        {mentioned.length > 0 && (
          <div
            className="mention-chips"
            role="group"
            aria-label="Files and symbols mentioned in this message"
          >
            {mentioned.map((value) => (
              <span className="mention-chip" key={value}>
                <FileCode aria-hidden size={12} />
                <code>{value}</code>
                <button
                  aria-label={`Remove ${value} from the message`}
                  onClick={() => setText(removeMention(text, value))}
                >
                  ×
                </button>
              </span>
            ))}
          </div>
        )}
        {(attachments.length > 0 ||
          uploading > 0 ||
          attachmentStatus ||
          libraryCandidates.length > 0) && (
          <div className="attachment-strip" aria-live="polite">
            {attachments.map((item) => (
              <AttachmentChip
                key={item.id}
                attachment={item}
                onRemove={() => void removeAttachment(item)}
              />
            ))}
            {uploading > 0 && (
              <small role="status">
                Uploading {uploading} file{uploading === 1 ? "" : "s"}…
              </small>
            )}
            {attachmentStatus && <small>{attachmentStatus}</small>}
            {libraryCandidates.length > 0 && (
              <button
                className="attachment-library"
                disabled={libraryBusy}
                onClick={() => void addCandidatesToLibrary()}
              >
                <Library aria-hidden size={13} />
                {libraryBusy ? "Adding…" : "Add to library"}
              </button>
            )}
          </div>
        )}
        <input
          ref={fileRef}
          type="file"
          multiple
          accept={ATTACH_ACCEPT}
          className="sr-only"
          tabIndex={-1}
          aria-label="Attach files"
          onChange={(event) => {
            void attach(Array.from(event.target.files ?? []));
            event.target.value = "";
          }}
        />
        <textarea
          ref={inputRef}
          className="composer-input"
          dir="auto"
          // A combobox while @ completion is possible: assistive technology
          // hears the highlighted option without focus leaving the text.
          role={workspaceId ? "combobox" : undefined}
          aria-autocomplete={workspaceId || commands.length ? "list" : undefined}
          aria-expanded={workspaceId ? mentionOpen || commandsOpen : undefined}
          aria-controls={
            mentionOpen
              ? "composer-mention-menu"
              : commandsOpen
                ? "composer-command-menu"
                : undefined
          }
          aria-activedescendant={activeRow}
          aria-label="Message"
          aria-describedby={keysId}
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            setCommandsClosed(false);
            setActiveCommand(0);
            updateMention(
              mentionAt(e.target.value, e.target.selectionStart ?? e.target.value.length),
            );
          }}
          onClick={refreshMention}
          onKeyUp={(e) => {
            // Arrow keys and Home/End move the caret without changing the text,
            // so the mention under it has to be recomputed on selection moves
            // too -- but not while the menu is steering those same keys.
            if (mentionOpen && ["ArrowDown", "ArrowUp"].includes(e.key)) return;
            refreshMention();
          }}
          onFocus={() => setCommandsClosed(false)}
          onBlur={() => {
            setMention(null);
            setCommandsClosed(true);
          }}
          onPaste={(e) => {
            // Pasted screenshots and copied files attach; pasted text stays
            // text. Excel, Word and PowerPoint put a picture of the selection
            // beside its text, and taking the picture lost the words.
            const files = Array.from(e.clipboardData.files);
            if (!files.length || e.clipboardData.getData("text/plain").trim()) return;
            e.preventDefault();
            void attach(files);
          }}
          onKeyDown={(e) => {
            if (e.nativeEvent.isComposing) return;
            if (e.key === "Escape" && editing && !mentionOpen && !commandsOpen) {
              e.preventDefault();
              stopEditing();
              return;
            }
            if (mentionOpen) {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setActiveCandidate((index) => (index + 1) % candidates.length);
                return;
              }
              if (e.key === "ArrowUp") {
                e.preventDefault();
                setActiveCandidate((index) => (index - 1 + candidates.length) % candidates.length);
                return;
              }
              // Enter completes the mention rather than sending. Sending a
              // half-typed path because the menu happened to be open is the
              // one failure this has to avoid.
              if (e.key === "Enter" || e.key === "Tab") {
                e.preventDefault();
                chooseCandidate(candidates[activeCandidate]);
                return;
              }
              if (e.key === "Escape") {
                e.preventDefault();
                setMention(null);
                return;
              }
            }
            if (commandsOpen && !mentionOpen) {
              const step = e.key === "ArrowDown" ? 1 : e.key === "ArrowUp" ? -1 : 0;
              if (step) {
                e.preventDefault();
                const count = matchingCommands.length;
                setActiveCommand((commandAt + step + count) % count);
                return;
              }
              // Enter completes what is highlighted, and sends once the
              // command is typed in full.
              const [highlighted] = matchingCommands[commandAt];
              const complete = highlighted.toLowerCase() !== typedCommand;
              if (
                (e.key === "Tab" && !e.shiftKey) ||
                (e.key === "Enter" && !e.shiftKey && complete)
              ) {
                e.preventDefault();
                chooseCommand(highlighted);
                return;
              }
              if (e.key === "Escape") {
                e.preventDefault();
                setCommandsClosed(true);
                return;
              }
            }
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void submit(e.altKey);
              return;
            }
            // Up in an empty composer brings back your last message to edit,
            // the way chat apps do. Anything typed is never replaced.
            if (
              e.key === "ArrowUp" &&
              !e.shiftKey &&
              !e.altKey &&
              !e.ctrlKey &&
              !e.metaKey &&
              !text.trim()
            ) {
              const timeline = useSession.getState().timeline;
              for (let index = timeline.length - 1; index >= 0; index -= 1) {
                const item = timeline[index];
                if (item.kind === "user") {
                  e.preventDefault();
                  setText(item.text);
                  break;
                }
              }
            }
          }}
          rows={1}
          placeholder={
            connected || (transportEnabled && !sessionId)
              ? mode === "research"
                ? "Ask a research question, or use /commands…"
                : mode === "work"
                  ? busy
                    ? "Reply, or steer the work…"
                    : "Ask, or describe a task…"
                  : workspaceId
                    ? "Ask, @file, or use /commands…"
                    : "Ask, or use /commands…"
              : transportEnabled
                ? "Reconnecting…"
                : "Connect a model in Settings to start"
          }
        />
        {/* One toolbar inside the box: tools on the left, the send control on
            the right, so the eye ends on Send. Every state of every
            control keeps the same box, so nothing moves as they change. */}
        <div className="composer-actions">
          {/* ＋ holds attaching and every choice about how the next message
              is worked on. A choice that is not on its default shows here as
              a chip, so what will happen is always in view. */}
          <div className="composer-tools">
            <ComposerMenu onAttach={() => fileRef.current?.click()} />
            {thinkOn && <ThinkToggle />}
            {webValue !== "ask" && <WebSearchMenu />}
            {mode === "research" && !busy && <ResearchChip />}
            {mode === "research" && !busy && <ResearchOptions />}
          </div>
          <div className="composer-submit">
            {approval && <div className="composer-approval">{approval}</div>}
            {modelChip && <div className="composer-model">{modelChip}</div>}
            {/* While a turn runs, Send becomes Stop: always reachable, never
                behind a menu, so a runaway loop is one click from halting. */}
            {busy && (
              <button
                type="button"
                className="composer-send"
                onClick={() => void submit()}
                disabled={!text.trim()}
                aria-label={mode === "research" ? "Steer" : "Send to the agent"}
                title={
                  mode === "research"
                    ? "Send this as direction for the research run"
                    : "Send (Enter): Flow finishes what it is writing, then answers this. Alt+Enter: after the whole task."
                }
              >
                <ArrowUp aria-hidden size={17} />
              </button>
            )}
            {busy ? (
              <button
                type="button"
                className="composer-stop"
                onClick={stop}
                disabled={stopping}
                aria-label={stopping ? "Stopping…" : "Stop"}
                title="Stop the current turn"
              >
                <Square aria-hidden size={12} fill="currentColor" />
              </button>
            ) : (
              <button
                type="button"
                className="composer-send"
                onClick={() => void submit()}
                aria-label={editing ? "Send edit" : "Send"}
                aria-busy={submitting || undefined}
                title={`${editing ? "Send edit" : "Send"} (Enter) · New line (Shift+Enter)`}
                disabled={
                  (!transportEnabled && !connected) ||
                  busy ||
                  submitting ||
                  uploading > 0 ||
                  (!text.trim() && !attachments.length)
                }
              >
                {submitting ? (
                  <Loader2 aria-hidden size={16} className="spin" />
                ) : (
                  <ArrowUp aria-hidden size={17} />
                )}
              </button>
            )}
          </div>
        </div>
      </div>
      {/* Enter-sends is not a safe thing to discover by accident with a half
          written prompt on screen: the box says so to assistive technology,
          and the send button's tooltip says so to everyone. */}
      <p id={keysId} className="sr-only">
        Enter sends the message. While Flow works, it finishes what it is writing and answers your
        message next; Alt+Enter queues it to run after the whole task. Shift+Enter starts a new
        line.
      </p>
    </div>
  );
}

/**
 * The shortcuts each mode can actually honour. One list for every mode offered
 * `/test` in a chat with no workspace and `/research` in a coding session with
 * no web tools, and expanded them into instructions the model could not carry
 * out.
 */
interface CustomCommand {
  name: string;
  description: string;
  body: string;
}

const SLASH_COMMANDS: Record<string, readonly (readonly [string, string])[]> = {
  coding: [
    ["/plan", "Create or update the run plan"],
    ["/test", "Run configured repository checks"],
    ["/fix", "Run the checks and fix what fails"],
    ["/review", "Review the uncommitted changes for bugs"],
    ["/explain", "Explain a file, a function, or the project"],
    ["/tour", "A guided tour of this codebase"],
    ["/init", "Write CODE_CHAT.md, so future runs start knowing this project"],
    ["/compact", "Shorten older context before the next message"],
    ["/clear", "Start a new session in this folder"],
  ],
  research: [
    ["/research", "Request sourced research"],
    ["/plan", "Create or update the research plan"],
  ],
  work: [],
};

/** A project's own command, with what was typed after it put where it asks. As a
 * function: in a replacement text `$$` and `$&` mean something else. */
function expandCustomCommand(body: string, request: string): string {
  if (body.includes("$ARGUMENTS")) return body.replaceAll("$ARGUMENTS", () => request);
  return request ? `${body}\n\n${request}` : body;
}

function expandSlashCommand(
  value: string,
  available: readonly (readonly [string, string])[],
  custom: readonly CustomCommand[] = [],
): string {
  const command = /^\S*/.exec(value)?.[0] ?? "";
  if (!available.some(([name]) => name === command)) return value;
  // As it was typed: code pasted after a command keeps its lines and its indentation.
  const request = value
    .slice(command.length)
    .trimEnd()
    .replace(/^\s*\n|^\s+/, "");
  if (command === "/init")
    return `Read this project, then write CODE_CHAT.md at its root${request ? `, focusing on ${request}` : ""}: how to build, test and run it, how its main parts fit together, and the conventions someone new would not guess. Keep it under 60 lines, and if it already exists, improve it. Future runs read it first.`;
  const own = custom.find((item) => `/${item.name}` === command);
  if (own) return expandCustomCommand(own.body, request);
  if (command === "/plan")
    return `Create and maintain a concrete execution plan${request ? ` for: ${request}` : " for this task"}.`;
  if (command === "/research")
    return `Research this question using fetched, cited sources: ${request || "Ask me for the research question."}`;
  if (command === "/test")
    return `Run the appropriate repository tests${request ? ` for ${request}` : ""}, diagnose failures, and report the exact results.`;
  if (command === "/fix")
    return `Run the project's checks${request ? ` for ${request}` : ""}, find what fails, fix the causes (not the checks), and run them again until they pass. Report what you changed and the final results.`;
  if (command === "/review")
    return `Review the uncommitted changes in this workspace${request ? `, focusing on ${request}` : ""}. Read the diff with git, then list concrete problems by severity -- bugs, risky changes, missing tests, unclear code -- each with its file and line and a suggested fix. Do not edit files.`;
  if (command === "/explain")
    return request
      ? `Explain ${request}: what it does, how it fits into the codebase, what uses it and what it depends on. Use graph_query (find_symbol, imports, importers, callers, callees) and read the code before answering.`
      : "Explain how this project is structured: its main parts, how they connect, and where a change usually starts. Use graph_query overview and read the key files.";
  if (command === "/tour")
    return "Give me a guided tour of this codebase. Start with graph_query overview, then walk the entry points, the main areas and the hub files: for each, say what it does and how it connects to the rest, citing file paths. End with where to start reading.";
  return value;
}
