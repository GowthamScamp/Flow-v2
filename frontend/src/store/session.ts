// The single source of UI truth (Zustand). It consumes ServerEvents from the
// socket and turns them into a renderable timeline; components subscribe to
// slices of it. All socket wiring lives here so components stay declarative.

import { create } from "zustand";
import { backend } from "../api/client";
import type { ArtifactRecord, RunRecord, SessionSummary, UsageTotals } from "../api/types";
import { ChatSocket, sessionMode, type Mode } from "../ws/client";
import { useCodeGraphLive } from "./codeGraphLive";
import {
  permissionForNewConversation,
  settingsForNewConversation,
  thinkingOn,
  useConversationModel,
} from "./conversationModel";
import { addToDraft, useComposer } from "./composer";
import { useFollowups, type QueuedMessage } from "./followups";
import { useProjects } from "./projects";
import {
  applyResearchUpdate,
  EMPTY_RUN,
  useResearchRun,
  type ResearchRunView,
} from "./researchRun";
import { ACTIVE_RUN_STATUSES, useRuns } from "./runs";
import { useTaskLists } from "./taskLists";
import { toast } from "./toasts";
import { useApp } from "./app";
import { isNotFound } from "../lib/apiErrors";
import { keepsHistory } from "../lib/keepsHistory";
import { webSearchMode } from "../lib/webSearch";
import type {
  AgentState,
  AttachmentInfo,
  BranchInfo,
  ErrorEvent,
  ModelStatusEvent,
  NotificationEvent,
  PlanStep,
  RestoredMessage,
  RunProgressState,
  ServerEvent,
  Usage,
  VerificationCheck,
  VerificationEvent,
} from "../ws/events";
import { normalizeServerEvent } from "../ws/events";

export interface UserMessage {
  kind: "user";
  id: string;
  text: string;
  /** Stored position; absent until the turn is saved (or in a private run). */
  seq?: number;
  /** Present when this prompt has alternatives (edits or regenerations). */
  branch?: BranchInfo;
  attachments?: AttachmentInfo[];
  /** The run this prompt started; its answer shows that run's usage. */
  runId?: string;
  /** Typed while a run worked and read by it: part of the turn above it. */
  steered?: boolean;
}

/**
 * A message typed while a run worked that its agent took and has not read yet.
 * It waits below the answer still being written, and joins the transcript when
 * the agent reads it (`steer_read`): put there at once, it cut that answer in
 * two, and the rest of it stood under the message like a reply.
 */
export interface WaitingMessage {
  id: string;
  text: string;
  /** Sent from this window: it goes back into the box if it is never read. */
  own: boolean;
}

/**
 * A prompt that was sent and has not started yet. The server may still refuse
 * it (another session works in the folder), and then nothing may be lost: what
 * it replaced comes back on screen, and its text and files go back where they
 * came from.
 */
export interface OutgoingPrompt {
  /** Its bubble in the timeline. */
  itemId: string;
  text: string;
  attachments: AttachmentInfo[];
  /** What an edit or a regeneration took off the screen. */
  replaced: TimelineItem[];
  /** Goes back into the box as the edit of this prompt. */
  editOf?: number;
  /** The same question asked again: nothing was typed. */
  regenerated?: boolean;
  /** Came from the queue, and goes back to the front of it. */
  queued?: QueuedMessage;
  /** The research shown before this prompt cleared it. */
  research?: Pick<ReturnType<typeof useResearchRun.getState>, "run" | "resumable">;
  /** Another window's run started meanwhile: it goes on when this is refused. */
  overtaken?: boolean;
  /** When it was sent, in seconds, by the clock the server uses too. */
  sentAt: number;
  /** The connection was lost before the server said anything about it: it may
   * have arrived or not, and the server's own records are asked (findLost). */
  lost?: boolean;
}

/** Options for a prompt beyond its text. */
export interface PromptOptions {
  /** Send as a new version of the prompt with this seq (edit or regenerate). */
  branchFrom?: number;
  attachments?: AttachmentInfo[];
}

/** An earlier prompt being edited in the composer. */
export interface EditingPrompt {
  seq: number;
  text: string;
  attachments: AttachmentInfo[];
}
export interface AssistantMessage {
  kind: "assistant";
  id: string;
  text: string;
  streaming: boolean;
  incomplete?: boolean;
  errorCode?: string | null;
  /** The run that wrote it: not its question's, when that one was cut off and
   * resumed in place. */
  runId?: string;
}
/**
 * A reasoning model's chain of thought for one turn.
 *
 * A timeline item of its own rather than a field on AssistantMessage, because
 * it arrives before the answer exists and must stay separate from it: the
 * assistant text is what gets replayed to the model as history, and reasoning
 * explicitly must not be.
 */
export interface ThinkingCard {
  kind: "thinking";
  id: string;
  text: string;
  streaming: boolean;
  /** Exact count, when the provider reported one. Null means approximate. */
  tokens: number | null;
  startedAt: number;
  endedAt: number | null;
}
export interface ToolCard {
  kind: "tool";
  id: string;
  toolCallId: string;
  name: string;
  args: Record<string, unknown>;
  status: "running" | "ok" | "error";
  result?: string;
  liveOutput?: string;
  durationMs?: number;
  decision?: string;
  decidedBy?: string;
  outputRunId?: string | null;
  /** Attachment ids of the images (screenshots) the call made. */
  images?: string[];
  /** When the call was announced, for a live block's elapsed time; absent on
   * calls restored from history. */
  startedAt?: number;
}
export interface ErrorItem {
  kind: "error";
  id: string;
  message: string;
  code?: string;
  hint?: string;
}
/** A transient provider failure being retried — a warning, not a failure. */
export interface RetryItem {
  kind: "retry";
  id: string;
  attempt: number;
  maxAttempts: number;
  reason: string;
}

/** The project's checks after the agent's edits; one card per round. */
export interface VerificationItem {
  kind: "verification";
  id: string;
  round: number;
  status: VerificationEvent["status"];
  reason?: string;
  checks: VerificationCheck[];
}

export interface TurnReportItem {
  kind: "turn_report";
  id: string;
  runId: string;
  files: { path: string; added: number | null; removed: number | null }[];
  fileCount: number;
  added: number;
  removed: number;
  checks: string | null;
}

export type TimelineItem =
  | UserMessage
  | AssistantMessage
  | ThinkingCard
  | ToolCard
  | ErrorItem
  | RetryItem
  | VerificationItem
  | TurnReportItem;

/** Recorded in the transcript as something that happened, not as a failure. */
const NOTICE_CODES: ReadonlySet<string | undefined> = new Set(["stopped", "approval_expired"]);

export function isNotice(item: TimelineItem): boolean {
  return item.kind === "error" && NOTICE_CODES.has(item.code);
}

/**
 * An error worth surfacing as a problem. A stop the user asked for is recorded
 * in the transcript too, but counting it opened the runtime panel and raised
 * an alert badge on Trace every time someone pressed Stop.
 */
export function isProblem(item: TimelineItem): item is ErrorItem {
  return item.kind === "error" && !isNotice(item);
}

export interface PendingApproval {
  id: string;
  kind: string;
  summary: string;
  /** A unified diff for write/edit requests; a command string otherwise. */
  detail: string;
  /** The proposed file content, present only for write/edit requests. */
  proposedContent: string | null;
  /** The file as it is now, for hunk-by-hunk review; null when not sent. */
  originalContent?: string | null;
  /** The call waiting on this answer; its result means it was given. */
  toolCallId?: string | null;
  toolName?: string | null;
  scopeDescription?: string | null;
  expiresAt?: number;
  /** The command prefix "Always allow" would add; null when it cannot be offered. */
  allowPrefix?: string | null;
  /** Why Flow asks about an app or the screen (`sends_message`, `types_text`…). */
  riskTags?: string[];
  /** The app the action is in; null when it is not about an app. */
  targetApp?: string | null;
  /** A picture of what the action is aimed at, as an attachment id. */
  previewAttachmentId?: string | null;
  /** Where the idea came from when it was not the user. */
  source?: string | null;
  /** The answers offered beyond yes and no: app grants and `take_over`. */
  offers?: string[];
}

/** How far a grant reaches: look or act in an app, read or edit a folder; for this task or always. */
export type ApprovalGrant = `${"look" | "act" | "read" | "edit"}_${"task" | "always"}`;

/** The rarer answers to a review. */
export interface ApprovalAnswerOptions {
  /** Also allow the offered command prefix in this workspace from now on. */
  alwaysAllow?: boolean;
  /** Rejecting: what the agent should do instead. */
  message?: string;
  /** Allowing an app: what Flow may do in it, and for how long. */
  grant?: ApprovalGrant;
  /** The user does this step themselves; Flow waits for them. */
  takeOver?: boolean;
}

export interface Adapters {
  llm: string;
  search: string;
  sandbox: string;
  memory: string;
}

export interface CapabilitySnapshot {
  mode: string;
  workspaceAvailable: boolean;
  webSearchAvailable: boolean;
  /** Active search adapter, e.g. "tavily" or "auto:duckduckgo" after a fallback. */
  search?: string;
  /** Code knowledge-graph state for coding sessions. */
  codeGraph?: "unavailable" | "building" | "ready";
  provider: Record<string, unknown>;
  permissions: Record<string, unknown>;
}

/**
 * A library document a chat answer drew on (document_citation_added).
 *
 * Kept separate from `LiveSource` rather than folded into it: a source is a URL
 * that can be opened, and a document is a row in the user's own library. One
 * type covering both would need a fake URL for every document.
 */
export interface DocumentCitation {
  documentId: string;
  /** The in-run [n] the transcript shows; stable per document. */
  ordinal: number;
  title: string;
  toolCallId: string | null;
}

/** A research source streamed mid-run (research_source_added). */
export interface LiveSource {
  /** Durable row id when persisted; null in degraded persistence states. */
  sourceId: string | null;
  /** The in-run [n] ordinal used by citations. */
  ordinal: number;
  title: string | null;
  url: string;
  toolCallId: string | null;
}

export interface TaskProgress {
  state: RunProgressState;
  message: string;
}

// Exported because `reduce` is: a public function whose parameter type callers
// cannot name is awkward to test against, and the reducer tests are the reason
// it can be tested without a socket at all.
/** How a run ended: a queued follow-up goes next only after "completed". */
export type TurnOutcome = "completed" | "stopped" | "failed";

export interface SessionState {
  mode: Mode;
  /** Whether a valid provider selection allows a backend session/socket. */
  transportEnabled: boolean;
  connected: boolean;
  agentState: AgentState;
  busy: boolean; // a turn is in flight
  /** A first prompt is creating/attaching its session and has not been sent yet. */
  submitting: boolean;
  adapters: Adapters | null;
  timeline: TimelineItem[];
  usage: { context: number; budget: number; estimated?: boolean; reserve?: number } | null;
  usageTotals: UsageTotals | null;
  lastCallUsage: Usage | null;
  approval: PendingApproval | null;
  /**
   * Approve the rest of this turn's file writes without a dialog each time.
   *
   * Scoped to the run on purpose, and cleared the moment the turn ends: a
   * standing "always allow" is a different and much larger decision than "I
   * have read this plan, apply the rest of it", and only the second is being
   * offered here. Writes only -- a destructive command arrives with no proposed
   * content and is always reviewed.
   */
  autoApproveWrites: boolean;
  /**
   * Allow the rest of this turn's web searches and page reads.
   *
   * Research asks before network access, and one research turn makes a dozen
   * such requests; one decision covers them. Scoped to the turn exactly like
   * `autoApproveWrites`, and it never covers a command or a file write.
   */
  autoApproveWeb: boolean;
  /** The agent's live checklist; empty until it publishes one. */
  plan: PlanStep[];
  artifacts: ArtifactRecord[];
  /** Set while a Stop has been sent but the turn hasn't ended yet. */
  stopping: boolean;
  /** The app Flow's hands are on right now ("Notepad"); null when none. */
  usingApp: string | null;
  /** Drive the scripted offline scenario, so the full flow works with no API key. */
  demo: boolean;
  /** The conversation this socket is attached to; survives reloads. */
  sessionId: string | null;
  /** Reconnect attempt in flight; 0 when connected or cleanly closed. */
  reconnectAttempt: number;
  /**
   * The socket stopped for good: the server refused to start this session
   * (a configuration problem) and retrying cannot help until it is fixed.
   * Distinguishes that from still connecting, which the banner conflated.
   */
  connectionHalted: boolean;
  /**
   * The saved messages are on screen. Until then a task being opened says it is
   * restoring; with no model ready there is no connection to restore them over,
   * so they are read from the store and this is what ends the wait.
   */
  historyLoaded: boolean;
  /** What is on screen is more than the agent knows: with history off, a change
   * of its rules (reopenWith) ended what it remembered. */
  forgotAbove: boolean;
  researchWebAvailable: boolean;
  taskProgress: TaskProgress | null;
  /** What the local model is doing while this turn waits for it (ADR-036). */
  modelStatus: Omit<ModelStatusEvent, "type"> | null;
  capabilities: CapabilitySnapshot | null;
  notifications: NotificationEvent[];
  /** Sources streamed during the current conversation, deduped by URL. */
  liveSources: LiveSource[];
  /** Research kept sources here before this window opened the task. */
  hasSources: boolean;
  liveDocuments: DocumentCitation[];

  connect: (mode?: Mode, sessionId?: string | null) => void;
  /**
   * Save a change that the open task's connection was fixed with -- how the
   * agent may act, research on or off -- and connect again for it, with the
   * chat left on screen.
   *
   * The old connection is closed before anything is saved, and a message sent
   * meanwhile waits for the new one, so nothing can run under the old rules.
   * Of several changes in a row the last one holds. Rejects with what `save`
   * did; the task is then connected again as it was.
   */
  reopenWith: <T>(save: () => Promise<T>) => Promise<T>;
  dismissNotification: (index: number) => void;
  setTransportEnabled: (enabled: boolean) => void;
  /**
   * Turn research on or off for this Work task's next message. The task, its
   * messages and what is in the box stay. The choice shows at once; when it
   * cannot be saved, a toast says why and the one before comes back. True once
   * it holds.
   */
  setResearch: (on: boolean) => Promise<boolean>;
  /** Ask this as research, turning research on for it when it is off. */
  askResearch: (question: string) => Promise<boolean>;
  setDemo: (demo: boolean) => void;
  /** Reopen a past conversation by id (null starts a fresh one). */
  resumeSession: (sessionId: string | null) => void;
  /** Start a new snapshotted session after provider/workspace/safety changes. */
  newSession: () => void;
  /**
   * The one deliberate way to abandon the current conversation and open a fresh
   * one, optionally in a different mode. Everything destructive goes through
   * here so it can never happen as a side effect of a toggle.
   */
  startConversation: (mode?: Mode) => void;
  /** Skip the reconnect backoff and retry now. */
  reconnectNow: () => void;
  /** Send immediately; false means the caller must preserve the draft. */
  sendPrompt: (text: string, options?: PromptOptions) => Promise<boolean>;
  /** The earlier prompt the composer is editing, if any. */
  editing: EditingPrompt | null;
  /** Load an earlier prompt into the composer; sending it starts a branch. */
  startEdit: (seq: number) => void;
  cancelEdit: () => void;
  /** Ask again: the last prompt re-sent as a new branch. */
  regenerate: () => Promise<boolean>;
  /** Show the branch through the prompt with this seq. */
  selectBranch: (seq: number) => boolean;
  /** Shorten older context at the next request. */
  compactNext: () => boolean;
  /** Go back to the prompt with this seq: its files, its messages, or both. */
  rewind: (seq: number, parts: { code: boolean; conversation: boolean }) => boolean;
  /** The prompt being gone back to, for the composer once the server has done it. */
  rewinding: EditingPrompt | null;
  /** A stored conversation to attach files to, creating one when needed. */
  ensureSession: () => Promise<string | null>;
  /** Bumped when the backend renames the conversation; lists refresh on it. */
  titleRevision: number;
  /** The open conversation's title, shown in the window's title strip (ADR-056). */
  sessionTitle: string | null;
  /**
   * The project the open conversation belongs to, or null. The top bar names
   * it, and a new conversation started from here joins it (B-198).
   */
  projectId: string | null;
  /** A conversation moved into or out of a project; keeps `projectId` in step. */
  noteProjectOf: (sessionId: string, projectId: string | null) => void;
  /** A conversation was renamed from a list; keeps `sessionTitle` in step. */
  noteTitleOf: (sessionId: string, title: string) => void;
  /** Approve (optionally with hand-edited content) or reject the pending review. */
  answerApproval: (
    approved: boolean,
    editedContent?: string,
    rememberSession?: boolean,
    options?: ApprovalAnswerOptions,
  ) => void;
  /** Approve this write and every later write in the same turn. */
  approveRemainingWrites: () => void;
  /** Allow this web request and every later one in the same turn. */
  approveRemainingWeb: () => void;
  /** Ask the backend to cancel the turn in flight. */
  stop: () => void;
  updateArtifact: (artifactId: string, content: string) => boolean;
  /** Research: start the workers on the (possibly edited) plan. */
  /** Research: direction for the run in progress ("focus more on X"). */
  steerResearch: (text: string) => boolean;
  /** Stop searching and write the answer from what the run has found (ADR-058). */
  writeNowResearch: () => boolean;
  /** Chat and Code: hand the running agent something to read at its next
   * step. Shown, as waiting, once the server confirms it (`steer_accepted`);
   * refused as too late, it joins the follow-up queue instead. */
  steerAgent: (text: string) => boolean;
  /**
   * The task this window created last, with a first message or a first file.
   * The message box carries on in that one; any other task that comes on screen
   * meanwhile was opened, and has a draft of its own.
   */
  createdSessionId: string | null;
  /** Messages sent to steer the run that the server has not yet confirmed. */
  pendingSteers: string[];
  /** Those it took and has not read yet, oldest first. */
  waitingMessages: WaitingMessage[];
  /** The prompt just sent, until the server says that it started. */
  outgoing: OutgoingPrompt | null;
  /** How the last run ended, which decides whether queued messages go next. */
  lastTurnOutcome: TurnOutcome | null;
  /** Research: continue an interrupted run. */
  resumeResearch: (runId: string) => boolean;
  /** Send the first queued follow-up now (also un-pauses the queue). */
  sendNextQueued: () => Promise<boolean>;
}

/**
 * What this window sent to the run of each task that is going on. Coming back to a
 * task plays its events again, and without this its own waiting messages looked like
 * another window's, so Stop did not put them back in the box (B-323).
 */
const steersOf = new Map<string, string[]>();

let socket: ChatSocket | null = null;
let connectionGeneration = 0;
let transportEnabled = false;
/** A change of an open task's rules under way (reopenWith), for messages sent
 * meanwhile: whether it was saved and the task is connected again. */
let reopening: { sessionId: string; done: Promise<boolean> } | null = null;
/**
 * Settles the connection attempt still waiting for `ready`, if any.
 *
 * Retiring a connection silences its callbacks by generation, which also
 * silenced the only paths that resolved its open promise. A first prompt
 * awaiting that promise then waited forever: the composer never learned the
 * send had failed, so it neither cleared nor restored the draft.
 */
let abandonPendingOpen: (() => void) | null = null;
/**
 * Tasks this window left while they worked. Coming back, their queued messages
 * may go on by themselves; after a reload, or for a task opened days later,
 * they wait for the user instead.
 */
const leftWorking = new Set<string>();
/** An "Always allow" was sent: the server has a rule the settings here lack. */
let ruleAdded = false;
let idSeq = 0;
const nextId = () => `i${++idSeq}`;

/**
 * Prompts the server has not said anything about yet, kept here too: closing Flow
 * in that moment lost the text, which was in no box and in no task. The next start
 * looks for each and puts back what never arrived (findLost); none is ever sent
 * again by itself.
 */
const UNHEARD_KEY = "flow:unheard-prompts";

type UnheardPrompt = Pick<OutgoingPrompt, "text" | "attachments" | "queued" | "sentAt"> & {
  sessionId: string;
};

function unheardPrompts(): UnheardPrompt[] {
  try {
    const kept: unknown = JSON.parse(localStorage.getItem(UNHEARD_KEY) ?? "[]");
    return Array.isArray(kept) ? kept.filter(isUnheardPrompt) : [];
  } catch {
    return [];
  }
}

function isUnheardPrompt(value: unknown): value is UnheardPrompt {
  if (typeof value !== "object" || value === null) return false;
  const { sessionId, text, attachments, sentAt } = value as Partial<UnheardPrompt>;
  return (
    typeof sessionId === "string" &&
    typeof text === "string" &&
    typeof sentAt === "number" &&
    Array.isArray(attachments)
  );
}

function keepUnheard(change: (kept: UnheardPrompt[]) => UnheardPrompt[]): void {
  try {
    const kept = change(unheardPrompts());
    if (kept.length) localStorage.setItem(UNHEARD_KEY, JSON.stringify(kept));
    else localStorage.removeItem(UNHEARD_KEY);
  } catch {
    // Storage can be unavailable or full. The message is still in this window.
  }
}

/** The server has it, or it is back in its box. */
function forgetUnheard(sent: OutgoingPrompt): void {
  keepUnheard((kept) =>
    kept.filter((item) => item.sentAt !== sent.sentAt || item.text !== sent.text),
  );
}

/** Where the last conversation id is kept so a reload can reattach to it. */
const LAST_SESSION_KEY = "flow:last-session";

function rememberSession(sessionId: string): void {
  try {
    localStorage.setItem(LAST_SESSION_KEY, sessionId);
  } catch {
    // The durable session remains in SQLite; this is only a reload convenience.
  }
}

function forgetSession(): void {
  try {
    localStorage.removeItem(LAST_SESSION_KEY);
  } catch {
    // Storage can be unavailable under hardened browser policy.
  }
}

/**
 * Turn a restored message list back into a renderable timeline.
 *
 * The stored shape is the model's view (assistant messages carry tool_calls, tool
 * messages carry their results). The UI's view is flat: bubbles and tool cards.
 *
 * Pairing is **by `tool_call_id`**, never by tool name. Name-matching looks fine
 * in testing and then silently mis-attributes results the moment the same tool
 * runs twice — which for a coding agent (three `read_file`s, two `run_command`s)
 * is the normal case, not an edge case. A user who spots the transcript claiming
 * file A's contents came from file B has no reason to trust the approval dialog
 * either, so this is worth being strict about.
 */
function rebuildTimeline(history: RestoredMessage[]): TimelineItem[] {
  const items: TimelineItem[] = [];
  // tool_call id -> the card awaiting its result.
  const pending = new Map<string, ToolCard>();

  for (const m of history) {
    if (m.role === "system") continue;

    if (m.role === "user") {
      items.push({
        kind: "user",
        id: nextId(),
        text: m.content ?? "",
        ...(m.seq !== undefined ? { seq: m.seq } : {}),
        ...(m.branch ? { branch: m.branch } : {}),
        ...(m.attachments?.length ? { attachments: m.attachments } : {}),
        ...(m.run_id ? { runId: m.run_id } : {}),
      });
      continue;
    }

    if (m.role === "assistant") {
      if (m.reasoning) {
        // Kept thinking reopens collapsed (B-041). Its duration was not
        // stored, so the card shows no timer.
        items.push({
          kind: "thinking",
          id: nextId(),
          text: m.reasoning,
          streaming: false,
          tokens: null,
          startedAt: 0,
          endedAt: 0,
        });
      }
      if (m.content) {
        items.push({
          kind: "assistant",
          id: nextId(),
          text: m.content,
          streaming: false,
          incomplete: m.incomplete,
          errorCode: m.error_code,
          ...(m.run_id ? { runId: m.run_id } : {}),
        });
      }
      for (const tc of m.tool_calls) {
        const card: ToolCard = {
          kind: "tool",
          id: nextId(),
          toolCallId: tc.id,
          name: tc.name,
          args: parseArgs(tc.arguments),
          status: "running",
        };
        pending.set(tc.id, card);
        items.push(card);
      }
      continue;
    }

    if (m.role === "tool" && m.tool_call_id) {
      const card = pending.get(m.tool_call_id);
      if (card) {
        // The server says so, and so does the text of a step stored before it
        // did; every failed step read as fine once the task was reopened.
        card.status = m.ok === false || m.content?.startsWith("ERROR:") ? "error" : "ok";
        card.result = m.content ?? "";
        pending.delete(m.tool_call_id);
      }
    }
  }

  // Anything never answered (an interrupted turn) shouldn't spin forever.
  for (const card of pending.values()) card.status = "error";
  return items;
}

function promptMessage(
  text: string,
  attachments: AttachmentInfo[],
  branchFrom?: number,
  mode?: Mode,
) {
  return {
    type: "prompt" as const,
    text,
    // Research runs carry their depth preset and budgets.
    ...(mode === "research" ? { research: useResearchRun.getState().options() } : {}),
    ...(branchFrom !== undefined ? { branch_from: branchFrom } : {}),
    ...(attachments.length ? { attachments: attachments.map((item) => item.id) } : {}),
    // Web search, like Think, applies to this turn and never reconnects (ADR-057).
    web_search: webSearchMode(useApp.getState().bootstrap?.settings.research.web_search),
    // The Think toggle applies to this turn; changing it never reconnects.
    ...(useConversationModel.getState().canThink
      ? { thinking: thinkingOn(useConversationModel.getState(), true) }
      : {}),
  };
}

function userItem(text: string, attachments: AttachmentInfo[], branch?: BranchInfo): UserMessage {
  return {
    kind: "user",
    id: nextId(),
    text,
    ...(attachments.length ? { attachments } : {}),
    ...(branch ? { branch } : {}),
  };
}

/**
 * Whether this error, before the prompt just sent has started, means that the
 * server did not take it. It then stored nothing, and starts no run for it.
 */
function refusesPrompt(ev: ErrorEvent): boolean {
  return (
    ev.retryable === false ||
    ev.code === "workspace_busy" ||
    ev.code === "session_busy" ||
    ev.code === "invalid_message" ||
    ev.code === "run_persistence_unavailable"
  );
}

/** The code of the refusal this window gives itself for a prompt that got lost. */
const PROMPT_LOST = "connection_lost";

/** The prompt this error refuses, if that is what it does. */
function refusedPrompt(s: SessionState, ev: ErrorEvent): OutgoingPrompt | null {
  if (!s.outgoing) return null;
  // The answer to a lost one went with its connection: what the server refuses
  // now is something else.
  const refuses = s.outgoing.lost ? ev.code === PROMPT_LOST : refusesPrompt(ev);
  return refuses ? s.outgoing : null;
}

/**
 * The messages typed to a run that this error refuses. A run that is over reads
 * none of them any more; one that goes on may still read the others.
 */
function refusedSteers(s: SessionState, ev: ErrorEvent): string[] {
  // `session_busy` queues them instead (handleEvent).
  if (!s.pendingSteers.length || !refusesPrompt(ev) || refusedPrompt(s, ev)) return [];
  if (ev.code === "session_busy" || ev.code === PROMPT_LOST) return [];
  if (!s.busy) return s.pendingSteers;
  if (ev.code !== "prompt_too_large") return s.pendingSteers.slice(-1);
  return [s.pendingSteers.reduce((a, b) => (b.length > a.length ? b : a))];
}

/** The end of the run before, told again to a window that came back. */
function endedBefore(s: SessionState): boolean {
  return Boolean(s.outgoing?.lost && !s.outgoing.overtaken);
}

/** Sent from here to a run that now ends without having read them. */
function unreadMessages(s: SessionState): string[] {
  if (endedBefore(s)) return [];
  return s.waitingMessages.flatMap((message) => (message.own ? [message.text] : []));
}

/** The transcript as it was before a prompt that was refused. */
function withoutRefused(timeline: TimelineItem[], refused: OutgoingPrompt): TimelineItem[] {
  const at = timeline.findIndex((item) => item.id === refused.itemId);
  if (at < 0) return timeline;
  return [...timeline.slice(0, at), ...refused.replaced, ...timeline.slice(at + 1)];
}

/** The transcript before the prompt with this seq: what an edit replaces. */
function truncateAtPrompt(timeline: TimelineItem[], seq: number): TimelineItem[] {
  const index = timeline.findIndex((item) => item.kind === "user" && item.seq === seq);
  return index < 0 ? timeline : timeline.slice(0, index);
}

/** Prompts that have no stored place yet take the one the server has for them. */
function withStoredPlaces(timeline: TimelineItem[], history: RestoredMessage[]): TimelineItem[] {
  const stored = history.filter((message) => message.role === "user" && message.seq !== undefined);
  const known = new Set(timeline.map((item) => (item.kind === "user" ? item.seq : undefined)));
  const next = [...timeline];
  // From the newest back, in step: the same words may have been sent before.
  for (let index = next.length - 1; index >= 0; index -= 1) {
    const item = next[index];
    if (item.kind !== "user") continue;
    let match = stored.pop();
    while (match && match.content !== item.text) match = stored.pop();
    if (!match) break;
    if (item.seq !== undefined) continue;
    // Another question's place: this one, in the same words, was not stored.
    if (known.has(match.seq)) break;
    next[index] = {
      ...item,
      seq: match.seq,
      ...(match.branch ? { branch: match.branch } : {}),
      ...(match.attachments?.length ? { attachments: match.attachments } : {}),
      ...(match.run_id ? { runId: match.run_id } : {}),
    };
  }
  return next;
}

/** What the user typed in a run, as its recorded events have it. */
function typedIn(event: Record<string, unknown>): string[] {
  if (event.type !== "prompt_started" && event.type !== "steer_accepted") return [];
  const frame = event.frame as { payload?: { text?: unknown } } | undefined;
  return typeof frame?.payload?.text === "string" ? [frame.payload.text] : [];
}

/** Where the turn on screen starts: at its prompt, not at what steered it. */
function turnStart(timeline: TimelineItem[]): number {
  let index = timeline.length - 1;
  for (; index >= 0; index -= 1) {
    const item = timeline[index];
    if (item.kind === "user" && !item.steered) break;
  }
  return index;
}

/** What says which question a research run answers. */
type RunPlace = Pick<ResearchRunView, "questionId" | "questionSeq" | "runId">;

/**
 * Where the question of this research run is, or -1 when it is not on screen
 * (another version of it may be). A task holds normal turns too, so it need not
 * be the last one; a run not placed yet belongs to that.
 */
export function researchQuestion(timeline: TimelineItem[], run: RunPlace): number {
  if (!run.questionId && !run.runId) return turnStart(timeline);
  return timeline.findIndex(
    (item) =>
      item.kind === "user" &&
      (item.id === run.questionId ||
        (item.seq !== undefined && item.seq === run.questionSeq) ||
        (item.runId !== undefined && item.runId === run.runId)),
  );
}

/** Whether the last turn is this research run's, not one that followed it. */
export function isResearchTurn(timeline: TimelineItem[], run: RunPlace): boolean {
  return researchQuestion(timeline, run) === turnStart(timeline);
}

/**
 * What Outputs shows of research: the report it wrote and the sources it kept,
 * whatever the next message will be. While research is on, both, for the first
 * run has them still to come.
 */
export function researchViews(
  state: Pick<SessionState, "mode" | "sessionId" | "artifacts" | "liveSources" | "hasSources">,
): ("report" | "sources")[] {
  const on = state.mode === "research" && state.sessionId !== null;
  const views: ("report" | "sources")[] = [];
  if (on || state.artifacts.some((item) => item.kind === "report")) views.push("report");
  if (on || state.hasSources || state.liveSources.length) views.push("sources");
  return views;
}

/** The most events of a run that the server sends at once. */
const EVENTS_PAGE = 1_000;
/** How long the server may take to store a finished turn before it is asked. */
const STORED_PROMPT_WAIT_MS = 1_000;

/**
 * How long a prompt whose connection was lost may go without a word: a run that
 * did start is replayed as soon as the window is connected again.
 */
const LOST_PROMPT_WAIT_MS = 2_000;
/** Looks that find nothing before it counts as never arrived: the server may
 * still be reading the files that came with it. */
const LOST_PROMPT_LOOKS = 2;
/** Looks that fail before it is put back unseen: rather there twice than gone. */
const LOST_PROMPT_FAILURES = 10;
/** How long connecting again for a change of rules may take unmentioned. */
const REOPENING_SHOWN_MS = 1_500;
/** How far apart two readings of the same clock may be, in seconds. */
const CLOCK_SLACK_S = 0.05;

const pause = (ms: number) => new Promise<void>((resolve) => window.setTimeout(resolve, ms));
const nowSeconds = () => Date.now() / 1000;

/** The branch position a new version of `edited` will take (the newest). */
function nextBranch(edited: UserMessage): BranchInfo {
  const siblings = edited.branch?.siblings ?? (edited.seq !== undefined ? [edited.seq] : []);
  const count = (edited.branch?.count ?? 1) + 1;
  // The new prompt's own seq arrives with turn_persisted; until then it is
  // counted but cannot be selected.
  return { index: count - 1, count, siblings };
}

/** Tool arguments arrive as the raw JSON string the model produced, which may be
 *  malformed — that's exactly why the loop keeps it as a string. Never throw. */
function parseArgs(raw: string | undefined): Record<string, unknown> {
  if (!raw) return {};
  try {
    const value = JSON.parse(raw);
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  } catch {
    return {};
  }
}

export const useSession = create<SessionState>((set, get, api) => {
  let textDeltaBuffer = "";
  let textDeltaFrame: number | null = null;
  let reasoningDeltaBuffer = "";
  let reasoningDeltaFrame: number | null = null;
  /**
   * What was sent to the running research and not confirmed: a direction, or
   * null for "write now". Once it writes it takes neither, so the ones refused
   * are always the last ones sent.
   */
  let researchSent: (string | null)[] = [];
  /** What this connection can search, which holds for each run it starts. */
  let researchSetup: Pick<ResearchRunView, "limited" | "warning"> = {
    limited: false,
    warning: null,
  };
  /** Lost prompts being looked for, by their bubble, and whether their task was
   * left: nothing on screen then says what became of them. */
  const lookedFor = new Map<string, boolean>();
  let lookedForUnheard = false;

  function flushTextDeltas(): void {
    // Reasoning is flushed first so the two streams cannot be reordered: an
    // answer token must never be applied before the thought that preceded it.
    flushReasoningDeltas();
    if (!textDeltaBuffer) return;
    const delta = textDeltaBuffer;
    textDeltaBuffer = "";
    textDeltaFrame = null;
    set((state) => reduce(state, { type: "text_delta", delta }));
  }

  function flushReasoningDeltas(): void {
    if (!reasoningDeltaBuffer) return;
    const delta = reasoningDeltaBuffer;
    reasoningDeltaBuffer = "";
    reasoningDeltaFrame = null;
    set((state) => reduce(state, { type: "reasoning_delta", delta }));
  }

  function resetTextDeltas(): void {
    textDeltaBuffer = "";
    reasoningDeltaBuffer = "";
    if (textDeltaFrame !== null) {
      window.cancelAnimationFrame(textDeltaFrame);
      textDeltaFrame = null;
    }
    if (reasoningDeltaFrame !== null) {
      window.cancelAnimationFrame(reasoningDeltaFrame);
      reasoningDeltaFrame = null;
    }
  }

  function retireConnection(): void {
    const { busy, sessionId } = get();
    if (busy && sessionId) leftWorking.add(sessionId);
    lookAside();
    connectionGeneration += 1;
    settleAbandonedOpen();
    socket?.close();
    socket = null;
    researchSent = [];
    resetTextDeltas();
  }

  function settleAbandonedOpen(): void {
    const abandon = abandonPendingOpen;
    abandonPendingOpen = null;
    abandon?.();
  }

  /**
   * A message the run could not take any more runs next, as its own prompt,
   * instead of being lost to an error. False when the queue is full: it is back
   * in the box, and the error says why.
   */
  function queueInstead(text: string): boolean {
    const { sessionId } = get();
    if (!sessionId) return false;
    if (useFollowups.getState().enqueue(sessionId, text)) return true;
    addToDraft(`session:${sessionId}`, text);
    return false;
  }

  /** A refused prompt's text and files, back where they came from. */
  function putBack(sessionId: string | null, refused: OutgoingPrompt): void {
    const onScreen = get().outgoing?.itemId === refused.itemId;
    if (refused.research && onScreen) useResearchRun.setState(refused.research);
    if (!sessionId || refused.regenerated) return;
    // An edit goes back through `editing`, with what was on screen (reduce).
    if (refused.editOf !== undefined && onScreen) return;
    if (refused.queued) {
      useFollowups.getState().putBack(sessionId, refused.queued);
      useFollowups.getState().setPaused(sessionId, true);
      return;
    }
    const context = `session:${sessionId}`;
    addToDraft(context, refused.text);
    useComposer.getState().setFiles(context, (files) => [...refused.attachments, ...files]);
  }

  /** Research as it is on screen, before a new prompt clears it. */
  function shownResearch(): OutgoingPrompt["research"] {
    const { run, resumable } = useResearchRun.getState();
    return { run, resumable };
  }

  /** The question the turn on screen answers. */
  function lastQuestion(): Pick<ResearchRunView, "questionId" | "questionSeq"> {
    const { timeline } = get();
    const item = timeline[turnStart(timeline)];
    return {
      questionId: item?.id ?? null,
      questionSeq: item?.kind === "user" ? (item.seq ?? null) : null,
    };
  }

  /** The question of the run on screen has its stored place now, by which it is
   * found once the task is drawn again. */
  function placeQuestion(): void {
    const { run } = useResearchRun.getState();
    const item = get().timeline.find((entry) => entry.id === run.questionId);
    if (item?.kind !== "user" || item.seq === undefined) return;
    useResearchRun.setState({ run: { ...run, questionSeq: item.seq } });
  }

  /** All that a run said, as it is stored, or null when it cannot be read. */
  async function storedEvents(runId: string): Promise<ServerEvent[] | null> {
    const events: ServerEvent[] = [];
    let after = -1;
    for (;;) {
      const page = await backend.runEvents(runId, after).catch(() => null);
      if (!page) return null;
      for (const { frame } of page) {
        const event = normalizeServerEvent(frame);
        if (event) events.push(event);
      }
      if (page.length < EVENTS_PAGE) return events;
      after = Number(page.at(-1)?.sequence);
    }
  }

  /**
   * The research on screen may have ended while another task was open. The server
   * replays only a run that is going on, so the block stayed where this window had
   * left it and called a finished run stopped. What the run said is stored: told
   * from its start, the block is right about how it ended and what it read.
   */
  async function catchUpResearch(sessionId: string): Promise<void> {
    const { run } = useResearchRun.getState();
    if (run.sessionId !== sessionId || !run.runId || run.finished) return;
    const events = await storedEvents(run.runId);
    if (!events) return;
    let next: ResearchRunView | null = null;
    if (events.some((event) => event.type === "turn_end")) {
      const { questionId, questionSeq, runId, limited, warning } = run;
      next = { ...EMPTY_RUN, sessionId, questionId, questionSeq, runId, limited, warning };
      for (const event of events) {
        if (event.type === "research_update") {
          next = applyResearchUpdate(next, event.kind, event.data);
        } else if (event.type === "research_basis") {
          next = { ...next, basis: event.basis, limited: event.limitedSources ?? next.limited };
        }
      }
    } else {
      // Still at work, or its events went as another run began. Then only how it
      // ended is known, and a block without the rest would have to make it up.
      const runs = await backend.runs().catch(() => []);
      const ended = runs.find((item) => item.id === run.runId);
      if (ended?.status === "completed") next = EMPTY_RUN;
    }
    if (next && useResearchRun.getState().run === run) useResearchRun.setState({ run: next });
  }

  /** Whether research kept sources in this task: an answer in the chat, unlike a
   * report, leaves nothing else to tell by. */
  async function lookForSources(sessionId: string): Promise<void> {
    if (get().mode === "coding") return;
    const sources = await backend.sources(sessionId).catch(() => []);
    if (get().sessionId === sessionId) set({ hasSources: sources.length > 0 });
  }

  function handleEvent(ev: ServerEvent): void {
    if (ev.type === "text_delta") {
      textDeltaBuffer += ev.delta;
      if (textDeltaFrame === null) {
        textDeltaFrame = window.requestAnimationFrame(flushTextDeltas);
      }
      return;
    }
    if (ev.type === "reasoning_delta") {
      reasoningDeltaBuffer += ev.delta;
      if (reasoningDeltaFrame === null) {
        reasoningDeltaFrame = window.requestAnimationFrame(flushReasoningDeltas);
      }
      return;
    }
    flushTextDeltas();
    // The code graph lives beside the transcript, not in it.
    if (ev.type === "graph_progress") {
      useCodeGraphLive.getState().progressed(ev);
      return;
    }
    if (ev.type === "graph_status") {
      useCodeGraphLive.getState().statusChanged(ev.state, ev.error);
      if (ev.state === "ready") {
        set((s) =>
          s.capabilities ? { capabilities: { ...s.capabilities, codeGraph: "ready" } } : {},
        );
      }
      return;
    }
    if (ev.type === "graph_updated") {
      useCodeGraphLive.getState().updated(ev.files, ev.version);
      return;
    }
    // Research updates feed the run block under the question.
    if (ev.type === "research_update") {
      const research = useResearchRun.getState();
      if (ev.kind === "run") {
        // A run's first event. Coming back to a task replays its run from the
        // start: onto another task's run it was never shown, and onto its own it
        // counted everything twice.
        if (research.run.sessionId !== get().sessionId || research.run.stages.length > 0) {
          research.startRun(get().sessionId);
        }
        // Resumed after other turns, its question was asked once more below them.
        research.placeRun({ runId: ev.runId ?? null, ...lastQuestion(), ...researchSetup });
      }
      if (ev.kind === "steer" || ev.kind === "write_now") {
        const taken = ev.kind === "steer" ? String(ev.data.text ?? "") : null;
        // The server tidies the spaces of a direction before it repeats it.
        const at = researchSent.findIndex((sent) => (sent?.replace(/\s+/g, " ") ?? null) === taken);
        if (at >= 0) researchSent.splice(at, 1);
      }
      useResearchRun.getState().apply(ev.kind, ev.data);
      return;
    }
    if (ev.type === "research_basis") {
      // A normal turn whose own search failed says it too, of itself.
      const { run } = useResearchRun.getState();
      if (run.sessionId === get().sessionId && (!run.runId || run.runId === ev.runId)) {
        const { basis, limitedSources = run.limited } = ev;
        useResearchRun.setState({ run: { ...run, basis, limited: limitedSources } });
      }
    }
    if (ev.type === "ready") {
      researchSetup = {
        limited: ev.research?.limited_sources ?? false,
        warning: ev.research?.warning ?? null,
      };
      useResearchRun.getState().setResumable(ev.session_id, ev.research?.resumable ?? null);
    }
    if (ev.type === "error" && ev.code === "session_busy" && get().pendingSteers.length) {
      // A message sent to steer the run reached it too late to be read: it
      // runs next, as its own prompt, instead of being lost to an error.
      const [text, ...rest] = get().pendingSteers;
      // The prompt before it was taken: it is what the server is busy with.
      set(({ outgoing }) => ({
        pendingSteers: rest,
        outgoing: outgoing?.lost ? outgoing : null,
      }));
      if (queueInstead(text)) return;
    } else if (ev.type === "error" && ev.code === "research_not_running") {
      const text = researchSent.pop();
      if (text && queueInstead(text)) return;
    } else if (ev.type === "error") {
      const { sessionId } = get();
      const refused = refusedPrompt(get(), ev);
      if (refused) putBack(sessionId, refused);
      const steers = refusedSteers(get(), ev);
      if (steers.length && sessionId) addToDraft(`session:${sessionId}`, steers.join("\n\n"));
    } else if (ev.type === "turn_end") {
      const { sessionId } = get();
      const unread = unreadMessages(get());
      if (unread.length && sessionId) addToDraft(`session:${sessionId}`, unread.join("\n\n"));
      if (sessionId && !endedBefore(get())) steersOf.delete(sessionId);
    }
    set((s) => reduce(s, ev));
    if (
      ruleAdded &&
      (ev.type === "tool_output_delta" || ev.type === "tool_result" || ev.type === "turn_end")
    ) {
      // The rule is stored before the call goes on, so it is there by now.
      ruleAdded = false;
      void useApp.getState().refresh();
    }
    if (ev.type === "turn_end") {
      runQueuedFollowUp();
      const generation = connectionGeneration;
      window.setTimeout(() => {
        if (generation === connectionGeneration) void adoptStoredPrompts();
      }, STORED_PROMPT_WAIT_MS);
    }
  }

  /**
   * Give the questions of the last turn their stored places, which Edit,
   * Regenerate and Rewind need. The server tells the window that sent one; one
   * that came back while the run was going never hears, and of a run that was
   * steered it names only the newest message: those buttons stayed missing.
   */
  async function adoptStoredPrompts(): Promise<void> {
    const generation = connectionGeneration;
    const { sessionId, busy, timeline } = get();
    const placed = (item: TimelineItem) => item.kind !== "user" || item.seq !== undefined;
    if (!sessionId || busy || timeline.every(placed)) return;
    try {
      const { history } = await backend.transcript(sessionId);
      if (generation !== connectionGeneration) return;
      set((state) => ({ timeline: withStoredPlaces(state.timeline, history) }));
      placeQuestion();
    } catch {
      // Only those buttons wait; opening the task again brings them back.
    }
  }

  /**
   * The run this prompt started or was read by, or null when the server has no
   * trace of it. By the run's time and its words: another window, or a message
   * typed since, may have started one too.
   */
  async function runOf(
    sessionId: string,
    sent: OutgoingPrompt,
  ): Promise<{ run: RunRecord; stored: boolean } | null> {
    const [{ history }, runs] = await Promise.all([backend.transcript(sessionId), backend.runs()]);
    for (const run of runs) {
      if (run.session_id !== sessionId || run.started_at < sent.sentAt - CLOCK_SLACK_S) continue;
      const kept = history.filter(
        (message) => message.role === "user" && message.run_id === run.id,
      );
      if (kept.some((message) => message.content === sent.text)) return { run, stored: true };
      if (kept.length) continue;
      // Stored when it ends. Until then, or with history off, its events tell;
      // one with none of them left can only be this prompt's.
      const events = await backend.runEvents(run.id).catch(() => []);
      const said = events.flatMap(typedIn);
      if (!said.length || said.includes(sent.text)) return { run, stored: false };
    }
    return null;
  }

  /**
   * A prompt was sent, and the connection was lost before the server's first
   * word about it. Coming back, the server replays a run but says nothing of a
   * prompt it never got, and the task stayed busy with a message that was
   * nowhere. So its records are asked: a run that has it is shown, and without
   * one the prompt goes back where it came from. It is never sent again here.
   */
  async function findLost(sessionId: string, sent: OutgoingPrompt, left = false): Promise<void> {
    const looking = lookedFor.has(sent.itemId);
    lookedFor.set(sent.itemId, left);
    if (looking) return;
    const waiting = () => get().outgoing?.itemId === sent.itemId;
    let misses = 0;
    let failures = 0;
    try {
      for (;;) {
        await pause(LOST_PROMPT_WAIT_MS);
        // The replay brought its run after all.
        if (!waiting() && !lookedFor.get(sent.itemId)) return;
        // Lost once more: the connection after this one looks again.
        if (waiting() && transportEnabled && !get().connected && !get().connectionHalted) return;
        let found: Awaited<ReturnType<typeof runOf>> = null;
        try {
          found = await runOf(sessionId, sent);
          if (!found) misses += 1;
          if (!found && misses < LOST_PROMPT_LOOKS) continue;
        } catch (error) {
          // Its task was deleted.
          if (isNotFound(error) && !waiting()) return;
          failures += 1;
          if (failures < LOST_PROMPT_FAILURES) continue;
        }
        if (!waiting() && !lookedFor.get(sent.itemId)) return;
        if (!found || (found.run.status === "failed" && !found.stored)) giveBack(sessionId, sent);
        else if (waiting()) showFound(sessionId, found.run, found.stored);
        return;
      }
    } finally {
      lookedFor.delete(sent.itemId);
      // Still waiting, the next connection looks again.
      if (!waiting()) forgetUnheard(sent);
    }
  }

  /** What was sent as Flow closed, and may never have arrived. Once a start. */
  function lookForUnheard(): void {
    if (lookedForUnheard) return;
    lookedForUnheard = true;
    for (const { sessionId, ...sent } of unheardPrompts()) {
      void findLost(sessionId, { ...sent, itemId: nextId(), replaced: [] }, true);
    }
  }

  /** Kept from the moment a prompt goes out until the server says it began. */
  function noteUnheard(state: SessionState, before: SessionState): void {
    const { outgoing, sessionId } = state;
    const last = before.outgoing;
    if (outgoing?.itemId === last?.itemId) return;
    // One that is still being looked for is forgotten when that ends.
    if (last && !lookedFor.has(last.itemId)) forgetUnheard(last);
    // Asked again, nothing was typed.
    if (
      !outgoing ||
      !sessionId ||
      outgoing.regenerated ||
      !keepsHistory(useApp.getState().bootstrap)
    )
      return;
    const { text, attachments, queued, sentAt } = outgoing;
    keepUnheard((kept) => [...kept, { sessionId, text, attachments, queued, sentAt }]);
  }

  /**
   * The prompt sent last leaves its place, with its task or to another one, and
   * the server has not said that it started. Whatever it says now, nobody here
   * hears, so its records are asked.
   */
  function lookAside(): void {
    const { sessionId, outgoing } = get();
    if (!sessionId || !outgoing) return;
    set({ outgoing: { ...outgoing, lost: true } });
    void findLost(sessionId, outgoing, true);
  }

  /** A prompt that never arrived: nothing ran for it, and nothing will. */
  function giveBack(sessionId: string, sent: OutgoingPrompt): void {
    if (get().outgoing?.itemId === sent.itemId) {
      handleEvent({
        type: "error",
        code: PROMPT_LOST,
        message:
          "The connection was lost while this was being sent, and it did not arrive. Please send it again.",
        retryable: false,
      });
      return;
    }
    // Its task was left, or something else was sent in it since.
    putBack(sessionId, sent);
    if (get().sessionId === sessionId && !sent.replaced.length) {
      set((state) => ({ timeline: withoutRefused(state.timeline, sent) }));
    }
    if (sent.regenerated) return;
    toast({
      level: "warning",
      title: "A message was not sent",
      message: "It is back in the task it was written for.",
    });
  }

  /** The run of a prompt that seemed lost: opened again, the task shows it. */
  function showFound(sessionId: string, run: RunRecord, stored: boolean): void {
    if (stored || ACTIVE_RUN_STATUSES.has(run.status)) {
      // A run is replayed from its start to a window that has just connected;
      // this connection may be older than the run.
      set({ outgoing: null });
      leftWorking.add(sessionId);
      get().connect(get().mode, sessionId);
      return;
    }
    set({ outgoing: null });
    handleEvent({
      type: "error",
      message:
        "This was answered while the connection was lost, and with history off nothing is kept.",
    });
    handleEvent({ type: "turn_end", stopped: run.status === "cancelled" });
  }

  /**
   * Connected again to a task that was busy. Its run is replayed to its end; if
   * there is none (research that was to go on, and the server never heard),
   * nothing would ever end the turn.
   */
  async function confirmRun(sessionId: string): Promise<void> {
    const generation = connectionGeneration;
    for (let look = 0; look < LOST_PROMPT_LOOKS; look += 1) {
      await pause(LOST_PROMPT_WAIT_MS);
      const gone = generation !== connectionGeneration || !get().connected;
      if (gone || !get().busy || get().outgoing) return;
      const runs = await backend.runs().catch(() => null);
      if (!runs) return;
      if (runs.some((run) => run.session_id === sessionId && ACTIVE_RUN_STATUSES.has(run.status))) {
        return;
      }
    }
    if (generation !== connectionGeneration || get().outgoing) return;
    set({ busy: false, stopping: false, agentState: "idle", approval: null, usingApp: null });
  }

  /** After a run ends: the next queued message goes, unless the run was
   * stopped or failed, which pauses the queue for the user to decide. */
  function runQueuedFollowUp(): void {
    const state = get();
    const sessionId = state.sessionId;
    if (!sessionId || state.busy) return;
    const followups = useFollowups.getState();
    if (!followups.hydrate(sessionId).length) return;
    if (state.lastTurnOutcome !== "completed") {
      followups.setPaused(sessionId, true);
      return;
    }
    if (followups.paused[sessionId]) return;
    // After this event is handled, so the server has released the run.
    window.setTimeout(() => {
      const now = get();
      if (now.busy || now.submitting || now.sessionId !== sessionId) return;
      void now.sendNextQueued();
    }, 0);
  }

  /**
   * The queue of a task that finished, or is still working, while another was
   * on screen. Nothing here saw its run end, so nothing sent the next message,
   * and nothing paused the queue to offer it either.
   */
  async function resumeQueue(sessionId: string): Promise<void> {
    const generation = connectionGeneration;
    const wasWorking = leftWorking.delete(sessionId);
    const followups = useFollowups.getState();
    if (!followups.hydrate(sessionId).length || followups.paused[sessionId]) return;
    const runs = await backend.runs().catch(() => []);
    const state = get();
    if (generation !== connectionGeneration || state.busy || state.submitting) return;
    let latest: (typeof runs)[number] | undefined;
    for (const run of runs) {
      if (run.session_id !== sessionId) continue;
      if (!latest || run.started_at > latest.started_at) latest = run;
    }
    // Still working: its end sends the next one, as always.
    if (latest && ACTIVE_RUN_STATUSES.has(latest.status)) return;
    if (wasWorking && latest?.status === "completed") void state.sendNextQueued();
    else useFollowups.getState().setPaused(sessionId, true);
  }

  /**
   * Show a task's saved messages without a connection: no model is ready, or
   * its own was removed. It cannot carry on until that is fixed, but what it
   * says is on this computer and always readable.
   */
  async function showSaved(sessionId: string): Promise<void> {
    const generation = connectionGeneration;
    try {
      const [row, artifacts] = await Promise.all([
        backend.transcript(sessionId),
        backend.artifacts(sessionId).catch(() => []),
      ]);
      if (generation !== connectionGeneration) return;
      const stored = sessionMode(row.mode);
      set({
        ...(stored ? { mode: stored } : {}),
        sessionTitle: row.title,
        projectId: row.project_id ?? null,
        artifacts,
        historyLoaded: true,
        timeline: rebuildTimeline(row.history),
      });
      void lookForSources(sessionId);
      void catchUpResearch(sessionId);
    } catch (error) {
      if (generation !== connectionGeneration) return;
      if (isNotFound(error)) {
        set({ sessionId: null });
        return;
      }
      set({
        historyLoaded: true,
        timeline: [
          {
            kind: "error",
            id: nextId(),
            message: error instanceof Error ? error.message : String(error),
          },
        ],
      });
    }
  }

  /**
   * The same, unless a connection starts first. Opening a task and learning
   * that a model is ready happen one after the other in the same render.
   */
  function showSavedIfNotConnecting(sessionId: string): void {
    const generation = connectionGeneration;
    window.setTimeout(() => {
      if (generation === connectionGeneration && !transportEnabled) void showSaved(sessionId);
    }, 0);
  }

  async function openSocket(
    requestedMode: Mode,
    demo: boolean,
    sessionId: string | null,
    initialPrompt?: string,
    initialAttachments: AttachmentInfo[] = [],
    /** The same task again, and all of it is on screen (reopenWith). */
    shown = false,
  ): Promise<boolean> {
    const generation = ++connectionGeneration;
    settleAbandonedOpen();
    socket?.close();
    socket = null;
    set({
      ...(shown ? {} : { connected: false }),
      reconnectAttempt: 0,
      connectionHalted: false,
    });
    let resolvedSession = sessionId;
    let createdNow = false;
    let mode = requestedMode;
    // A first prompt belongs to this connection attempt only. Once send() has
    // been attempted it must never be replayed by ChatSocket's later `ready`
    // events, otherwise a transient disconnect can start the same turn twice.
    let pendingInitialPrompt = initialPrompt;
    try {
      if (resolvedSession) {
        // This one row, not a list to look for it in: the list holds the newest
        // tasks, so an older one read as deleted and opened an empty new task.
        const row = await storedSession(resolvedSession);
        if (generation !== connectionGeneration) return false;
        if (row) set({ sessionTitle: row.title, projectId: row.project_id ?? null });
        if (row?.requires_rebind) {
          // The server will not run it until it has a model; it can be read.
          void showSaved(resolvedSession);
          return false;
        }
        // Read under its 3.0 name: a 2.x chat is a Work task. Every stored
        // mode must be recognised here, or the adoption guard below silently
        // stops working: a Work task opened on a /coding route could not
        // correct itself and ran with the coding prompt and tool registry
        // against a transcript that had neither.
        const stored = row ? sessionMode(row.mode) : null;
        if (!row) {
          resolvedSession = null;
        } else if (stored && stored !== mode) {
          // A task carries its mode. Adopting it on resume keeps the badge, the
          // prompt composition, and the tool registry in agreement with what the
          // server runs; one set to research, opened at /work/<id>, researches.
          mode = stored;
          set({ mode });
        }
      }
      if (!resolvedSession) {
        if (!initialPrompt) {
          set({ sessionId: null });
          return false;
        }
        const created = await backend.createSession({
          mode,
          settings: settingsForNewConversation(),
          ...permissionForNewConversation(mode),
          ...projectForNewConversation(),
        });
        noteProjectConversation(created);
        adoptPendingThinking();
        if (generation !== connectionGeneration) return false;
        resolvedSession = created.id;
        createdNow = true;
        set({ createdSessionId: created.id, projectId: created.project_id ?? null });
      }
      rememberSession(resolvedSession);
      // A conversation created a moment ago has no artifacts: asking would be
      // one more round trip between Enter and the first token.
      if (!shown) {
        const artifacts = createdNow
          ? []
          : await backend.artifacts(resolvedSession).catch(() => []);
        if (generation !== connectionGeneration) return false;
        set({ sessionId: resolvedSession, artifacts });
        if (!createdNow) void lookForSources(resolvedSession);
      }
    } catch (error) {
      if (generation !== connectionGeneration) return false;
      set((state) => ({
        connected: false,
        // Nothing retries this by itself, so the banner must not say it is
        // still connecting; its button does (reconnectNow).
        connectionHalted: resolvedSession !== null,
        timeline: [
          ...state.timeline,
          {
            kind: "error",
            id: nextId(),
            message: error instanceof Error ? error.message : String(error),
          },
        ],
      }));
      return false;
    }
    let settle: ((value: boolean) => void) | null = null;
    let settled = false;
    const opened = new Promise<boolean>((resolve) => {
      settle = resolve;
    });
    const finishOpen = (value: boolean) => {
      if (settled) return;
      settled = true;
      if (abandonPendingOpen === abandon) abandonPendingOpen = null;
      settle?.(value);
    };
    const abandon = () => {
      pendingInitialPrompt = undefined;
      finishOpen(false);
    };
    abandonPendingOpen = abandon;
    let wasReady = false;
    // What is on screen came from an earlier connection, with nothing stored
    // to replace it: the first run replayed here may already be part of it.
    let maybeShown = false;
    const nextSocket = new ChatSocket(
      mode,
      {
        onEvent: (received) => {
          if (generation !== connectionGeneration) return;
          let event = received;
          if (event.type === "ready") {
            if (shown && !wasReady && get().timeline.length) {
              // Nothing ran since: redrawn from what is stored, the same chat
              // would only jump.
              const known = (event.history ?? []).filter((item) => item.role === "user").length;
              const asked = get().timeline.filter((item) => item.kind === "user").length;
              // With history off the agent knew this only while it was connected.
              const forgotAbove = !keepsHistory(useApp.getState().bootstrap) && known < asked;
              set({ forgotAbove });
              if (forgotAbove) {
                toast({
                  level: "info",
                  title: "The agent starts afresh here",
                  message:
                    "History is off, so this change also ended what it remembers. " +
                    "It no longer knows what is above.",
                });
              }
              event = { ...event, history: [] };
              void adoptStoredPrompts();
            } else if (get().outgoing && get().timeline.length) {
              // What was sent last is on screen and may not be stored: it stays
              // there until it is known what became of it.
              event = { ...event, history: [] };
            } else if (!wasReady) {
              maybeShown = !event.history?.length && get().timeline.length > 0;
            } else if (nextSocket.hasCursor && get().timeline.length) {
              // Reconnected mid-task: only what followed the last event comes
              // next. The stored messages end before the run in progress, so
              // redrawing from them dropped the question and half its answer.
              event = { ...event, history: [] };
            }
            wasReady = true;
          } else if (event.type === "prompt_started" && maybeShown) {
            maybeShown = false;
            const { timeline } = get();
            let shown = timeline.length - 1;
            for (; shown >= 0; shown -= 1) {
              const item = timeline[shown];
              if (item.kind === "user" && item.text === event.text) break;
            }
            // Last on screen, it was only just sent from here.
            if (shown >= 0 && shown < timeline.length - 1) {
              set({ timeline: timeline.slice(0, shown) });
            }
          }
          handleEvent(event);
          if (event.type === "ready") {
            set({
              connected: true,
              reconnectAttempt: 0,
              connectionHalted: false,
              historyLoaded: true,
            });
            if (pendingInitialPrompt !== undefined) {
              const prompt = pendingInitialPrompt;
              pendingInitialPrompt = undefined;
              const research = mode === "research" ? shownResearch() : undefined;
              const sentAt = nowSeconds();
              const sent = nextSocket.send(
                promptMessage(prompt, initialAttachments, undefined, mode),
              );
              if (sent) {
                lookAside();
                const item = userItem(prompt, initialAttachments);
                set((state) => ({
                  busy: true,
                  stopping: false,
                  timeline: [...state.timeline, item],
                  outgoing: {
                    itemId: item.id,
                    text: prompt,
                    attachments: initialAttachments,
                    replaced: [],
                    research,
                    sentAt,
                  },
                }));
                if (research) useResearchRun.getState().startRun(get().sessionId, item.id);
              }
              finishOpen(sent);
            } else {
              finishOpen(true);
              const { sessionId: openId, outgoing, busy } = get();
              if (openId) void resumeQueue(openId);
              if (openId) void catchUpResearch(openId);
              if (openId && outgoing) void findLost(openId, outgoing);
              else if (openId && busy) void confirmRun(openId);
            }
          }
        },
        onOpen: () => undefined,
        onUnreadable: () => {
          if (generation !== connectionGeneration || !resolvedSession) return;
          // What it says is stored and can be read without the connection.
          void showSaved(resolvedSession).then(() => {
            if (generation !== connectionGeneration) return;
            set((state) => ({
              timeline: [
                ...state.timeline,
                {
                  kind: "error",
                  id: nextId(),
                  message: "Flow could not read the server's answer, so this cannot carry on yet.",
                  hint: "What is saved is shown above. Restart Flow, or update it if this comes back.",
                },
              ],
            }));
          });
        },
        // A transient drop does not end the backend-owned run. Keep active and
        // approval state until replay supplies a terminal event.
        onClose: (attempt) => {
          if (generation !== connectionGeneration) return;
          // Returning false tells Composer to preserve the draft. Do not let an
          // automatic reconnect send that preserved prompt behind the user's
          // back after the original attempt has already failed.
          pendingInitialPrompt = undefined;
          set({
            connected: false,
            reconnectAttempt: attempt,
            // No retry scheduled means the close was final.
            connectionHalted: attempt === 0,
          });
          finishOpen(false);
          const { sessionId: openId, outgoing } = get();
          if (!openId || !outgoing) return;
          set({ outgoing: { ...outgoing, lost: true } });
          // The next connection looks for it; without one, this does.
          if (attempt === 0) void findLost(openId, outgoing);
        },
      },
      demo,
      resolvedSession,
    );
    if (generation !== connectionGeneration) {
      nextSocket.close();
      return false;
    }
    socket = nextSocket;
    nextSocket.connect();
    return opened;
  }

  api.subscribe(noteUnheard);

  /** How many times `reopenWith` was asked: the newest one connects. */
  let reopenings = 0;
  /** Research being turned on or off: what the task is stored as until that is
   * saved, and how many times it was asked. */
  let switching: { sessionId: string; stored: Mode; asked: number } | null = null;

  /**
   * Connect the task on screen again without blanking it. Shown as connected
   * while that is quick, because messages wait for it (sendPrompt); after
   * REOPENING_SHOWN_MS the window says that it is connecting.
   */
  async function reopenShown(sessionId: string): Promise<boolean> {
    const opening = openSocket(get().mode, get().demo, sessionId, undefined, [], true);
    const generation = connectionGeneration;
    const slow = window.setTimeout(() => {
      if (generation === connectionGeneration) set({ connected: false });
    }, REOPENING_SHOWN_MS);
    const opened = await opening;
    window.clearTimeout(slow);
    if (!opened && generation === connectionGeneration) set({ connected: false });
    return opened;
  }

  return {
    mode: "coding",
    transportEnabled: false,
    connected: false,
    agentState: "idle",
    busy: false,
    submitting: false,
    adapters: null,
    timeline: [],
    usage: null,
    usageTotals: null,
    lastCallUsage: null,
    approval: null,
    autoApproveWrites: false,
    autoApproveWeb: false,
    plan: [],
    artifacts: [],
    stopping: false,
    usingApp: null,
    demo: false,
    sessionId: null,
    reconnectAttempt: 0,
    connectionHalted: false,
    historyLoaded: false,
    forgotAbove: false,
    researchWebAvailable: false,
    taskProgress: null,
    modelStatus: null,
    capabilities: null,
    notifications: [],
    liveSources: [],
    hasSources: false,
    liveDocuments: [],

    dismissNotification: (index) => {
      set((state) => ({
        notifications: state.notifications.filter((_item, i) => i !== index),
      }));
    },

    connect: (mode, requestedSessionId = null) => {
      const m = mode ?? get().mode;
      retireConnection();
      set({
        ...FRESH,
        mode: m,
        sessionId: requestedSessionId,
        adapters: null,
        connected: false,
        busy: false,
        reconnectAttempt: 0,
      });
      if (!requestedSessionId) return;
      if (transportEnabled) void openSocket(m, get().demo, requestedSessionId);
      else showSavedIfNotConnecting(requestedSessionId);
    },

    reopenWith: async (save) => {
      const { sessionId, busy } = get();
      // Nothing is connected yet; or a run goes on, and the server says no.
      if (!sessionId || busy) return save();
      const turn = ++reopenings;
      const earlier = reopening?.sessionId === sessionId ? reopening.done : null;
      const isShown = () => get().sessionId === sessionId;
      let settle: (connected: boolean) => void = () => undefined;
      const mine = {
        sessionId,
        done: new Promise<boolean>((resolve) => {
          settle = resolve;
        }),
      };
      reopening = mine;
      // First of all: from here on nothing can reach the agent under the old
      // rules, nor use what was allowed for the rest of a turn.
      retireConnection();
      set({
        approval: null,
        autoApproveWrites: false,
        autoApproveWeb: false,
        // A message that was still connecting stays in its box, and the box must
        // not wait for it. One that waits for an earlier change goes on waiting.
        ...(earlier ? {} : { submitting: false }),
      });
      let saved = false;
      try {
        // In the order they were chosen, whatever each save takes.
        await earlier;
        const result = await save();
        saved = true;
        return result;
      } finally {
        let connected = false;
        // A newer change connects when it is saved; another task has its own.
        if (turn === reopenings && isShown() && transportEnabled) {
          connected = await reopenShown(sessionId).catch(() => false);
        }
        if (reopening === mine) reopening = null;
        settle(saved && connected);
      }
    },

    setTransportEnabled: (enabled) => {
      lookForUnheard();
      transportEnabled = enabled;
      if (!enabled) {
        retireConnection();
        set({
          transportEnabled: false,
          connected: false,
          busy: false,
          submitting: false,
          stopping: false,
          approval: null,
          usingApp: null,
        });
        const { sessionId, timeline } = get();
        if (sessionId && !timeline.length) showSavedIfNotConnecting(sessionId);
        return;
      }
      set({ transportEnabled: true });
      if (!get().connected && get().sessionId) {
        void openSocket(get().mode, get().demo, get().sessionId);
      }
    },

    setResearch: async (on) => {
      const { sessionId, mode, busy, submitting } = get();
      const next = on ? "research" : "work";
      if (mode === next) return true;
      if (mode !== "work" && mode !== "research") return false;
      // Busy, or its first message is creating the task as it was then.
      if (busy || (submitting && !sessionId)) {
        toast({
          level: "warning",
          title: "Stop the current run first",
          message: "Research is turned on and off between runs.",
        });
        return false;
      }
      set({ mode: next });
      // Nothing is stored yet: its first message or file creates it like this.
      if (!sessionId) return true;
      if (switching?.sessionId !== sessionId) switching = { sessionId, stored: mode, asked: 0 };
      const change = switching;
      const turn = ++change.asked;
      try {
        await get().reopenWith(async () => {
          try {
            await backend.updateSession(sessionId, { mode: next });
          } catch (cause) {
            // Before it connects again, which can take a while without a server.
            // A newer choice is on screen by now, and is settled by itself.
            if (change.asked === turn) {
              if (get().sessionId === sessionId) set({ mode: change.stored });
              toast({
                level: "error",
                title: on ? "Could not turn research on" : "Could not turn research off",
                message: cause instanceof Error ? cause.message : String(cause),
              });
            }
            throw cause;
          }
          change.stored = next;
          useTaskLists.getState().changed();
        });
        return true;
      } catch {
        return false;
      } finally {
        if (switching === change && change.asked === turn) switching = null;
      }
    },

    askResearch: (question) => {
      // Sent once that is saved: a message waits for a change under way.
      void get().setResearch(true);
      return get().sendPrompt(question);
    },

    setDemo: (demo) => {
      if (demo === get().demo) return;
      // The scripted client is chosen at connect time, so this reconnects.
      retireConnection();
      set({
        ...FRESH,
        demo,
        busy: false,
        connected: false,
        reconnectAttempt: 0,
        sessionId: null,
      });
    },

    resumeSession: (sessionId) => {
      retireConnection();
      set({
        ...FRESH,
        busy: false,
        connected: false,
        reconnectAttempt: 0,
        sessionId,
      });
      if (!sessionId) return;
      if (transportEnabled) void openSocket(get().mode, get().demo, sessionId);
      else showSavedIfNotConnecting(sessionId);
    },

    newSession: () => {
      get().startConversation();
    },

    startConversation: (mode) => {
      const next = mode ?? get().mode;
      forgetSession();
      retireConnection();
      set({
        ...FRESH,
        mode: next,
        busy: false,
        connected: false,
        reconnectAttempt: 0,
        sessionId: null,
      });
    },

    sendPrompt: async (text, options = {}) => {
      const trimmed = text.trim();
      if (!trimmed || get().busy || get().submitting) return false;
      if (reopening && reopening.sessionId === get().sessionId) {
        // How the agent may act is being changed. Under the old rules this must
        // not run, so it waits for the connection that has the new ones; if
        // they could not be saved, it stays in the box.
        const { sessionId } = reopening;
        const isShown = () => get().sessionId === sessionId;
        set({ submitting: true });
        let ready = false;
        while (reopening?.sessionId === sessionId && isShown()) ready = await reopening.done;
        if (!isShown()) return false;
        set({ submitting: false });
        if (!ready || get().busy) return false;
      }
      const attachments = options.attachments ?? [];
      const branchFrom = options.branchFrom;
      if (get().connected) {
        const mode = get().mode;
        const sentAt = nowSeconds();
        const ok = socket?.send(promptMessage(trimmed, attachments, branchFrom, mode));
        if (!ok) return false;
        const research = mode === "research" ? shownResearch() : undefined;
        researchSent = [];
        lookAside();
        set((s) => {
          const base =
            branchFrom === undefined ? s.timeline : truncateAtPrompt(s.timeline, branchFrom);
          const edited = s.timeline.find(
            (item): item is UserMessage => item.kind === "user" && item.seq === branchFrom,
          );
          const item = userItem(trimmed, attachments, edited ? nextBranch(edited) : undefined);
          return {
            busy: true,
            stopping: false,
            editing: null,
            // Of the run before: whatever it did not read, it said so itself.
            pendingSteers: [],
            waitingMessages: [],
            timeline: [...base, item],
            outgoing: {
              itemId: item.id,
              text: trimmed,
              attachments,
              replaced: s.timeline.slice(base.length),
              ...(branchFrom === undefined
                ? {}
                : s.editing?.seq === branchFrom
                  ? { editOf: branchFrom }
                  : { regenerated: true }),
              research,
              sentAt,
            },
          };
        });
        if (research) {
          useResearchRun.getState().startRun(get().sessionId, lastQuestion().questionId);
        }
        return true;
      }
      // A branch is a change to a stored conversation; it needs its socket.
      if (branchFrom !== undefined || !transportEnabled) return false;
      // Latch synchronously before the first REST await. Without this, two fast
      // Enter/click submissions can both create a fresh backend session, leaving
      // the losing request as an orphan even though only one socket survives.
      set({ submitting: true });
      const opening = openSocket(get().mode, get().demo, get().sessionId, trimmed, attachments);
      const submissionGeneration = connectionGeneration;
      try {
        return await opening;
      } finally {
        // A route/session switch may already have started a newer submission.
        // An obsolete request must not release that newer request's latch.
        if (submissionGeneration === connectionGeneration) set({ submitting: false });
      }
    },

    editing: null,
    createdSessionId: null,
    titleRevision: 0,
    sessionTitle: null,
    projectId: null,
    pendingSteers: [],
    waitingMessages: [],
    outgoing: null,
    lastTurnOutcome: null,

    noteProjectOf: (sessionId, projectId) => {
      if (get().sessionId === sessionId) set({ projectId });
    },

    noteTitleOf: (sessionId, title) => {
      if (get().sessionId === sessionId) set({ sessionTitle: title });
    },

    startEdit: (seq) => {
      if (get().busy) return;
      const item = get().timeline.find(
        (entry): entry is UserMessage => entry.kind === "user" && entry.seq === seq,
      );
      if (!item) return;
      set({ editing: { seq, text: item.text, attachments: item.attachments ?? [] } });
    },

    cancelEdit: () => set({ editing: null }),

    regenerate: async () => {
      const last = [...get().timeline]
        .reverse()
        .find((item): item is UserMessage => item.kind === "user");
      if (!last || last.seq === undefined) return false;
      return get().sendPrompt(last.text, {
        branchFrom: last.seq,
        attachments: last.attachments ?? [],
      });
    },

    selectBranch: (seq) => {
      if (get().busy) return false;
      return Boolean(socket?.send({ type: "select_branch", seq }));
    },

    compactNext: () => {
      if (get().busy) return false;
      return Boolean(socket?.send({ type: "compact" }));
    },

    rewinding: null,

    rewind: (seq, parts) => {
      if (get().busy) return false;
      const item = get().timeline.find(
        (entry): entry is UserMessage => entry.kind === "user" && entry.seq === seq,
      );
      if (!item) return false;
      const sent = Boolean(
        socket?.send({
          type: "rewind",
          seq,
          restore_code: parts.code,
          restore_conversation: parts.conversation,
        }),
      );
      if (sent) {
        set({ rewinding: { seq, text: item.text, attachments: item.attachments ?? [] } });
      }
      return sent;
    },

    ensureSession: async () => {
      const current = get().sessionId;
      if (current) return current;
      if (!transportEnabled) return null;
      const mode = get().mode;
      try {
        const created = await backend.createSession({
          mode,
          settings: settingsForNewConversation(),
          ...permissionForNewConversation(mode),
          ...projectForNewConversation(),
        });
        noteProjectConversation(created);
        // Another task was opened while this one was being created: the file
        // still gets it, and the window stays where the user went.
        if (get().sessionId) return created.id;
        adoptPendingThinking();
        rememberSession(created.id);
        const chosen = get().mode;
        set({
          mode,
          sessionId: created.id,
          createdSessionId: created.id,
          projectId: created.project_id ?? null,
          // A task made a moment ago has nothing to restore.
          historyLoaded: true,
        });
        // Its first message is still being written: without a connection the
        // window said "Connecting…" and offered to retry until it was sent.
        void openSocket(mode, get().demo, created.id);
        // Research was turned on or off while the task was being created.
        if (chosen !== mode && chosen !== "coding") void get().setResearch(chosen === "research");
        return created.id;
      } catch {
        return null;
      }
    },

    // Only once the answer went out: the dialog closes for good on these, and
    // while disconnected it left the run waiting for an answer nobody could give.
    approveRemainingWrites: () => {
      get().answerApproval(true);
      if (!get().approval) set({ autoApproveWrites: true });
    },

    approveRemainingWeb: () => {
      get().answerApproval(true);
      if (!get().approval) set({ autoApproveWeb: true });
    },

    answerApproval: (approved, editedContent, rememberSession, options) => {
      const pending = get().approval;
      if (!pending) return;
      const note = options?.message?.trim();
      const sent = socket?.send({
        type: "approval",
        id: pending.id,
        approved,
        ...(rememberSession ? { remember_session: true } : {}),
        ...(editedContent !== undefined ? { edited_content: editedContent } : {}),
        ...(options?.alwaysAllow ? { always_allow: true } : {}),
        ...(note ? { message: note } : {}),
        ...(options?.grant ? { grant: options.grant } : {}),
        ...(options?.takeOver ? { take_over: true } : {}),
      });
      if (!sent) return;
      if (approved && options?.alwaysAllow) ruleAdded = true;
      set({ approval: null });
    },

    stop: () => {
      if (!get().busy) return;
      // Only go optimistic if the message actually went out. If the socket is
      // down, send() returns false and setting `stopping` would disable the
      // button forever with no turn_end coming to clear it.
      if (socket?.send({ type: "cancel" })) set({ stopping: true });
      else void stopWithoutSocket();
    },

    updateArtifact: (artifactId, content) =>
      Boolean(socket?.send({ type: "artifact_update", artifact_id: artifactId, content })),

    steerResearch: (text) => {
      const trimmed = text.trim();
      if (!trimmed) return false;
      const sent = socket?.send({ type: "research_control", action: "steer", text: trimmed });
      if (sent) researchSent.push(trimmed);
      return Boolean(sent);
    },

    writeNowResearch: () => {
      const sent = socket?.send({ type: "research_control", action: "write_now" });
      if (sent) researchSent.push(null);
      return Boolean(sent);
    },

    steerAgent: (text) => {
      const trimmed = text.trim();
      if (!trimmed || !get().busy) return false;
      if (!socket?.send({ type: "prompt", text: trimmed })) return false;
      const { sessionId } = get();
      if (sessionId) steersOf.set(sessionId, [...(steersOf.get(sessionId) ?? []), trimmed]);
      // Shown, as waiting, when the server says the agent took it.
      set((state) => ({ pendingSteers: [...state.pendingSteers, trimmed] }));
      return true;
    },

    sendNextQueued: async () => {
      const sessionId = get().sessionId;
      if (!sessionId || get().busy || get().submitting) return false;
      const followups = useFollowups.getState();
      followups.setPaused(sessionId, false);
      const next = followups.takeNext(sessionId);
      if (!next) return false;
      const sent = await get().sendPrompt(next.text);
      if (!sent) {
        // Kept, in its place, for the user to send when they are ready.
        followups.putBack(sessionId, next);
        followups.setPaused(sessionId, true);
        return false;
      }
      set((state) =>
        state.outgoing?.text === next.text && state.sessionId === sessionId
          ? { outgoing: { ...state.outgoing, queued: next } }
          : {},
      );
      return true;
    },

    resumeResearch: (runId) => {
      if (get().busy) return false;
      const sent = Boolean(
        socket?.send({ type: "research_control", action: "resume", run_id: runId }),
      );
      if (sent) {
        useResearchRun.getState().startRun(get().sessionId);
        set({ busy: true, stopping: false });
      }
      return sent;
    },

    reconnectNow: () => {
      set({ reconnectAttempt: 0, connectionHalted: false });
      if (socket) {
        socket.reconnectNow();
        return;
      }
      // It failed before there was a socket: the task itself could not be read.
      const { sessionId, mode, demo, timeline } = get();
      if (!sessionId || !transportEnabled) return;
      if (timeline.every((item) => item.kind === "error")) set({ timeline: [] });
      void openSocket(mode, demo, sessionId);
    },
  };
});

/** The per-conversation state reset when a conversation is opened or started. */
const FRESH = {
  editing: null as EditingPrompt | null,
  rewinding: null as EditingPrompt | null,
  adapters: null as Adapters | null,
  timeline: [] as TimelineItem[],
  usage: null,
  usageTotals: null,
  lastCallUsage: null,
  approval: null,
  // Opening another conversation must not inherit a grant made in this one.
  autoApproveWrites: false,
  autoApproveWeb: false,
  plan: [] as PlanStep[],
  artifacts: [] as ArtifactRecord[],
  stopping: false,
  usingApp: null as string | null,
  submitting: false,
  connectionHalted: false,
  historyLoaded: false,
  forgotAbove: false,
  agentState: "idle" as AgentState,
  researchWebAvailable: false,
  taskProgress: null as TaskProgress | null,
  modelStatus: null as Omit<ModelStatusEvent, "type"> | null,
  capabilities: null as CapabilitySnapshot | null,
  notifications: [] as NotificationEvent[],
  liveSources: [] as LiveSource[],
  hasSources: false,
  liveDocuments: [] as DocumentCitation[],
  sessionTitle: null as string | null,
  projectId: null as string | null,
  pendingSteers: [] as string[],
  waitingMessages: [] as WaitingMessage[],
  outgoing: null as OutgoingPrompt | null,
  lastTurnOutcome: null as TurnOutcome | null,
};

/** The stored task with this id, or null when there is none. */
async function storedSession(id: string): Promise<SessionSummary | null> {
  try {
    return await backend.session(id);
  } catch (error) {
    if (isNotFound(error)) return null;
    throw error;
  }
}

/**
 * Stop while the connection is down: the run goes on in the backend, which can be
 * asked another way. The button did nothing then, and said nothing (B-330).
 */
async function stopWithoutSocket(): Promise<void> {
  const { sessionId } = useSession.getState();
  const run = useRuns
    .getState()
    .runs.find((item) => item.session_id === sessionId && ACTIVE_RUN_STATUSES.has(item.status));
  try {
    if (!run) throw new Error("no run is known for this task");
    await backend.cancelRun(run.id);
    // It ends once the connection is back and says so.
    if (useSession.getState().sessionId === sessionId) useSession.setState({ stopping: true });
  } catch {
    toast({
      level: "warning",
      title: "Not stopped yet",
      message: "Flow is reconnecting. Press Stop again in a moment.",
    });
  }
}

/** The Think choice made before the conversation existed now belongs to it. */
function adoptPendingThinking(): void {
  const model = useConversationModel.getState();
  if (model.pendingThinking === null) return;
  model.update({ settings: { thinking: model.pendingThinking }, pendingThinking: null });
}

// Pure reducer: (state, event) -> next state. Kept separate so it's easy to
// reason about and is unit-tested without a socket (store/session.test.ts).
export function reduce(s: SessionState, ev: ServerEvent): Partial<SessionState> {
  switch (ev.type) {
    case "ready": {
      if (ev.session_id) {
        // Remember the conversation so a reload reattaches to it...
        rememberSession(ev.session_id);
        // ...and, critically, tell the live socket which session it is on. The
        // socket was constructed before the server assigned one; without this
        // its auto-reconnect would rebuild the URL with no `session` param, the
        // server would open a fresh conversation, and the next prompt would
        // reach a model with none of the history still on screen.
        socket?.setSessionId(ev.session_id);
      }
      return {
        adapters: ev.adapters,
        usageTotals: ev.usage_totals ?? null,
        mode: sessionMode(ev.mode) ?? s.mode,
        sessionId: ev.session_id,
        // A resumed session arrives with its history; redraw it as a timeline.
        timeline: ev.history?.length ? rebuildTimeline(ev.history) : s.timeline,
        researchWebAvailable: ev.research?.web_search_available ?? s.researchWebAvailable,
      };
    }

    case "state":
      return { agentState: ev.state };

    case "history_replaced":
      return { timeline: rebuildTimeline(ev.history), editing: null };

    case "verification": {
      // "running" then "passed"/"failed" for the same round update one card.
      // Rounds start at 1 again every turn: an earlier turn's card is not it.
      const tl = finalizeStreaming(s);
      const start = turnStart(tl);
      const index = tl.findIndex(
        (item, at) => at > start && item.kind === "verification" && item.round === ev.round,
      );
      const card: VerificationItem = {
        kind: "verification",
        id: index >= 0 ? tl[index].id : nextId(),
        round: ev.round,
        status: ev.status,
        reason: ev.reason,
        checks: ev.checks,
      };
      if (index >= 0) tl[index] = card;
      else tl.push(card);
      return { timeline: tl };
    }

    case "turn_report": {
      // Replayed after a reconnect, it replaces itself.
      const tl = s.timeline.filter(
        (item) => item.kind !== "turn_report" || item.runId !== ev.run_id,
      );
      tl.push({
        kind: "turn_report",
        id: nextId(),
        runId: ev.run_id,
        files: ev.files,
        fileCount: ev.file_count,
        added: ev.added,
        removed: ev.removed,
        checks: ev.checks,
      });
      return { timeline: tl };
    }

    case "rewound":
      if (ev.code) window.dispatchEvent(new CustomEvent("flow:file-reverted"));
      return {
        rewinding: null,
        // The prompt comes back to the composer, ready to change and send again.
        ...(ev.conversation && s.rewinding?.seq === ev.seq ? { editing: s.rewinding } : {}),
      };

    case "session_title":
      return { titleRevision: s.titleRevision + 1, sessionTitle: ev.title };

    case "turn_persisted": {
      const tl = [...s.timeline];
      for (let i = tl.length - 1; i >= 0; i--) {
        const item = tl[i];
        if (item.kind !== "user") continue;
        tl[i] = {
          ...item,
          seq: ev.userSeq,
          ...(ev.runId ? { runId: ev.runId } : {}),
          ...(ev.branch ? { branch: ev.branch } : {}),
        };
        break;
      }
      return { timeline: tl };
    }

    case "steer_accepted": {
      // The agent took a message typed while it worked. It waits below what is
      // still being written until the agent reads it.
      const index = s.pendingSteers.indexOf(ev.text);
      // Sent from here as a prompt, and read by another window's run instead.
      const read = s.outgoing?.text === ev.text ? s.outgoing : null;
      const timeline = read ? withoutRefused(s.timeline, read) : s.timeline;
      const own =
        index >= 0 ||
        read !== null ||
        Boolean(s.sessionId && steersOf.get(s.sessionId)?.includes(ev.text));
      return {
        ...(read ? { outgoing: null } : {}),
        pendingSteers: index < 0 ? s.pendingSteers : s.pendingSteers.filter((_, i) => i !== index),
        waitingMessages: [...s.waitingMessages, { id: nextId(), text: ev.text, own }],
        timeline,
      };
    }

    case "steer_read": {
      const read = s.waitingMessages.slice(0, ev.count);
      if (!read.length) return {};
      return {
        waitingMessages: s.waitingMessages.slice(ev.count),
        // What was written so far is whole: the reply to these is a new one.
        timeline: [
          ...finalizeStreaming(s),
          ...read.map(({ id, text }) => ({ kind: "user" as const, id, text, steered: true })),
        ],
      };
    }

    case "prompt_started": {
      const last = s.timeline[s.timeline.length - 1];
      const alreadyVisible = last?.kind === "user" && last.text === ev.text;
      // A message sent to steer a run that had just ended starts its own.
      const steered = s.pendingSteers.indexOf(ev.text);
      return {
        ...(steered < 0 ? {} : { pendingSteers: s.pendingSteers.filter((_, i) => i !== steered) }),
        // It started, or another window's run did and this one's answer is to come.
        outgoing:
          s.outgoing && s.outgoing.text !== ev.text ? { ...s.outgoing, overtaken: true } : null,
        busy: true,
        stopping: false,
        modelStatus: null,
        usageTotals: null,
        lastCallUsage: null,
        // A new run starts with nothing waiting, on the user or on the agent.
        approval: null,
        waitingMessages: [],
        timeline: alreadyVisible
          ? s.timeline
          : [...s.timeline, { kind: "user", id: nextId(), text: ev.text }],
      };
    }

    case "run_snapshot":
      return progressUpdate(ev.state, ev.state.replace(/_/g, " "));

    case "task_progress":
      return progressUpdate(ev.state, ev.message);

    case "model_status":
      return { modelStatus: { state: ev.state, model: ev.model, message: ev.message } };

    case "capabilities_updated":
      return {
        researchWebAvailable: ev.webSearchAvailable,
        capabilities: {
          mode: ev.mode,
          workspaceAvailable: ev.workspaceAvailable,
          webSearchAvailable: ev.webSearchAvailable,
          search: ev.search,
          codeGraph: ev.codeGraph,
          provider: ev.provider,
          permissions: ev.permissions,
        },
      };

    case "notification":
      return { notifications: [...s.notifications, ev].slice(-20) };

    case "document_citation_added": {
      const incoming: DocumentCitation = {
        documentId: ev.documentId,
        ordinal: ev.ordinal,
        title: ev.title,
        toolCallId: ev.toolCallId,
      };
      // Keyed by document *and* call: the same handbook cited in two turns is
      // one document with one ordinal, but it belongs under both tool cards.
      const existing = s.liveDocuments.findIndex(
        (item) => item.documentId === ev.documentId && item.toolCallId === ev.toolCallId,
      );
      if (existing >= 0) {
        const next = [...s.liveDocuments];
        next[existing] = incoming;
        return { liveDocuments: next };
      }
      return { liveDocuments: [...s.liveDocuments, incoming] };
    }

    case "research_source_added": {
      const incoming: LiveSource = {
        sourceId: ev.sourceId,
        ordinal: ev.ordinal,
        title: ev.title,
        url: ev.url,
        toolCallId: ev.toolCallId,
      };
      const existing = s.liveSources.findIndex((item) => item.url === ev.url);
      if (existing >= 0) {
        const next = [...s.liveSources];
        next[existing] = incoming;
        return { liveSources: next };
      }
      return { liveSources: [...s.liveSources, incoming] };
    }

    case "reasoning_delta": {
      const tl = [...s.timeline];
      const last = tl[tl.length - 1];
      if (last && last.kind === "thinking" && last.streaming) {
        tl[tl.length - 1] = { ...last, text: last.text + ev.delta };
      } else {
        tl.push({
          kind: "thinking",
          id: nextId(),
          text: ev.delta,
          streaming: true,
          tokens: null,
          startedAt: Date.now(),
          endedAt: null,
        });
      }
      return { timeline: tl };
    }

    case "text_delta": {
      const tl = [...s.timeline];
      const last = tl[tl.length - 1];
      if (last && last.kind === "assistant" && last.streaming) {
        tl[tl.length - 1] = { ...last, text: last.text + ev.delta };
      } else {
        // The first answer token ends the thinking phase. Sealing here rather
        // than waiting for turn_end means the elapsed timer stops when thinking
        // actually stopped, not when the whole answer finished streaming.
        if (last && last.kind === "thinking" && last.streaming) {
          tl[tl.length - 1] = { ...last, streaming: false, endedAt: Date.now() };
        }
        tl.push({ kind: "assistant", id: nextId(), text: ev.delta, streaming: true });
      }
      return { timeline: tl };
    }

    case "tool_call":
      return {
        timeline: [
          // The text before a tool call is finished the moment the call
          // arrives. Left "streaming" until turn_end, it kept a blinking caret
          // and no Copy action for the whole of a long multi-tool run.
          ...finalizeStreaming(s),
          {
            kind: "tool",
            id: nextId(),
            toolCallId: ev.tool_call_id,
            name: ev.name,
            args: ev.args,
            status: "running",
            startedAt: Date.now(),
          },
        ],
      };

    case "tool_result": {
      // Correlate by provider call id; repeated same-name calls are common.
      const tl = [...s.timeline];
      for (let i = tl.length - 1; i >= 0; i--) {
        const item = tl[i];
        if (
          item.kind === "tool" &&
          item.toolCallId === ev.tool_call_id &&
          item.status === "running"
        ) {
          tl[i] = {
            ...item,
            status: ev.ok ? "ok" : "error",
            result: ev.summary,
            durationMs: ev.duration_ms,
            decision: ev.decision,
            decidedBy: ev.decided_by,
            outputRunId: ev.output_run_id,
            ...(ev.images?.length ? { images: ev.images } : {}),
          };
          break;
        }
      }
      return { timeline: tl, ...answered(s, ev.tool_call_id) };
    }

    case "tool_output_delta": {
      const tl = [...s.timeline];
      for (let i = tl.length - 1; i >= 0; i--) {
        const item = tl[i];
        if (item.kind === "tool" && item.toolCallId === ev.tool_call_id) {
          // The final synthetic `result` delta is followed by tool_completed;
          // only retain real process streams here to avoid duplicating output.
          if (ev.stream !== "result") {
            tl[i] = {
              ...item,
              liveOutput: `${item.liveOutput ?? ""}${ev.delta}`.slice(-100_000),
            };
          }
          break;
        }
      }
      return { timeline: tl, ...answered(s, ev.tool_call_id) };
    }

    case "context":
      return {
        usage: {
          context: ev.input_tokens + ev.output_reserve,
          budget: ev.context_budget,
          reserve: ev.output_reserve,
          estimated: ev.estimated,
        },
      };
    case "context_summary":
      // Compaction is the model's business: the summary stays with the
      // conversation for the model, and is no longer shown in the transcript.
      return {};
    case "usage_cumulative":
      return { usageTotals: ev.totals };
    case "usage": {
      const usage = {
        context: ev.context_tokens,
        budget: ev.context_budget,
        estimated: ev.usage.estimated ?? false,
      };
      // Providers that report a split let the card show an exact number instead
      // of the character-derived approximation it starts with.
      if (ev.usage.reasoning_tokens == null) return { usage, lastCallUsage: ev.usage };
      const tl = [...s.timeline];
      for (let i = tl.length - 1; i >= 0; i -= 1) {
        const item = tl[i];
        if (item.kind === "thinking") {
          tl[i] = { ...item, tokens: ev.usage.reasoning_tokens };
          return { usage, timeline: tl, lastCallUsage: ev.usage };
        }
      }
      return { usage, lastCallUsage: ev.usage };
    }

    case "plan":
      // The backend republishes the whole plan on every change, so replacing is
      // correct — no merging needed.
      return { plan: ev.steps };

    case "artifact_upserted": {
      const known = s.artifacts.find((item) => item.id === ev.artifact.id);
      const artifacts = s.artifacts.filter((item) => item !== known);
      // An edited report comes back under whatever run was last here. It is still
      // the report of the one that wrote it.
      const run_id = known?.kind === "report" ? known.run_id : ev.artifact.run_id;
      return { artifacts: [{ ...ev.artifact, run_id }, ...artifacts] };
    }

    case "approval_request":
      return {
        approval: {
          id: ev.id,
          kind: ev.kind,
          summary: ev.summary,
          detail: ev.detail,
          proposedContent: ev.proposed_content,
          originalContent: ev.original_content ?? null,
          toolCallId: ev.tool_call_id ?? null,
          toolName: ev.tool_name,
          scopeDescription: ev.scope_description,
          expiresAt: ev.expires_at,
          allowPrefix: ev.allow_prefix ?? null,
          riskTags: ev.risk_tags ?? [],
          targetApp: ev.target_app ?? null,
          previewAttachmentId: ev.preview_attachment_id ?? null,
          source: ev.source ?? null,
          offers: ev.offers ?? [],
        },
        agentState: "awaiting_approval",
      };

    case "using_app":
      return { usingApp: ev.app?.trim() || null };

    case "approval_resolved":
      return s.approval?.id === ev.id ? { approval: null } : {};

    case "approval_expired":
      return {
        approval: s.approval?.id === ev.id ? null : s.approval,
        // Nothing went wrong: nobody answered in time.
        timeline: [
          ...s.timeline,
          { kind: "error", id: nextId(), message: ev.message, code: "approval_expired" },
        ],
      };

    case "retry": {
      // One status line per burst of retries, updated in place: a card per
      // attempt ("retry 1/3 … 3/3") read as three separate failures (B-045).
      const last = s.timeline[s.timeline.length - 1];
      const entry = {
        kind: "retry" as const,
        id: last?.kind === "retry" ? last.id : nextId(),
        attempt: ev.attempt,
        maxAttempts: ev.max_attempts,
        reason: ev.reason,
      };
      return {
        timeline:
          last?.kind === "retry" ? [...s.timeline.slice(0, -1), entry] : [...s.timeline, entry],
      };
    }

    case "error": {
      const refused = refusedPrompt(s, ev);
      const steers = refusedSteers(s, ev);
      // The turn on screen is another message's, and goes on.
      const goesOn = refused
        ? refused.overtaken
        : s.busy && (steers.length > 0 || Boolean(s.outgoing?.lost));
      // Refused for another conversation's run: this one never started, so nothing
      // further will end the turn, whatever the person may try again later.
      const terminal =
        (ev.retryable === false || ev.code === "workspace_busy" || refused) && !goesOn
          ? { busy: false, stopping: false, agentState: "idle" as AgentState }
          : {};
      const restored: Partial<SessionState> = refused
        ? {
            outgoing: null,
            // Nothing ran, so nothing completed: the queue waits for the user.
            lastTurnOutcome: "failed",
            timeline: withoutRefused(s.timeline, refused),
            ...(refused.editOf === undefined
              ? {}
              : {
                  editing: {
                    seq: refused.editOf,
                    text: refused.text,
                    attachments: refused.attachments,
                  },
                }),
          }
        : steers.length
          ? { pendingSteers: s.pendingSteers.filter((text) => !steers.includes(text)) }
          : {};
      const timeline = restored.timeline ?? s.timeline;
      // A duplicate only within this turn. Matching the whole conversation hid
      // the same failure under every later prompt that hit it (B-079).
      let asked = timeline.length - 1;
      while (asked >= 0 && timeline[asked].kind !== "user") asked -= 1;
      if (
        timeline
          .slice(asked + 1)
          .some(
            (item) => item.kind === "error" && item.message === ev.message && item.code === ev.code,
          )
      ) {
        return { ...terminal, ...restored };
      }
      return {
        ...terminal,
        ...restored,
        timeline: [
          ...timeline,
          { kind: "error", id: nextId(), message: ev.message, code: ev.code, hint: ev.hint },
        ],
      };
    }

    case "research_basis":
      return { researchWebAvailable: ev.webSearchAvailable };

    case "turn_end": {
      // Told again to a window that came back: the end of the run before. That
      // of the prompt sent last is not known yet, or its start had come first.
      if (s.outgoing?.lost && !s.outgoing.overtaken) return {};
      const outgoing = s.outgoing?.lost ? s.outgoing : null;
      // Reconnect recovery may synthesize the same metadata-only terminal from
      // the durable run row when its live frame was lost. Once this client has
      // already ended the turn, treating that summary as a no-op prevents a
      // duplicate "Turn stopped" row while keeping recovery idempotent.
      const hasStreamingContent = s.timeline.some(
        (item) => (item.kind === "assistant" || item.kind === "thinking") && item.streaming,
      );
      if (!s.busy && !s.stopping && !hasStreamingContent)
        return {
          approval: null,
          autoApproveWrites: false,
          autoApproveWeb: false,
          usingApp: null,
          outgoing,
          waitingMessages: [],
        };
      const timeline = finalizeStreaming(
        s,
        ev.stopped
          ? "run_cancelled"
          : ev.status === "failed"
            ? (ev.error_code ?? "run_failed")
            : undefined,
        // A step with no result by now never gets one: it reopens as failed.
      ).map((item) =>
        item.kind === "tool" && item.status === "running"
          ? { ...item, status: "error" as const }
          : item,
      );
      let wrote = timeline.length - 1;
      while (wrote >= 0 && timeline[wrote].kind !== "assistant") wrote -= 1;
      const answer = timeline[wrote];
      if (ev.runId && answer?.kind === "assistant" && wrote > turnStart(timeline)) {
        timeline[wrote] = { ...answer, runId: ev.runId };
      }
      if (ev.stopped) {
        // Coded so the transcript can show it as the user's own action rather
        // than in the red of a failure.
        timeline.push({ kind: "error", id: nextId(), message: "Turn stopped.", code: "stopped" });
      }
      return {
        busy: false,
        stopping: false,
        modelStatus: null,
        lastTurnOutcome: ev.stopped ? "stopped" : ev.status === "failed" ? "failed" : "completed",
        // A cancelled turn stays visibly distinct from a completed one.
        agentState: ev.stopped ? "stopped" : "idle",
        // A stop can land while a review is open; clear it so nothing dangles.
        approval: null,
        // Nothing uses an app once the turn is over, whatever frame was lost.
        usingApp: null,
        outgoing,
        // Stopped before the agent read them: `unreadMessages` puts them back.
        waitingMessages: [],
        // "Approve the rest of this turn" ends with the turn. Carrying it over
        // would silently turn one considered decision into a standing grant.
        autoApproveWrites: false,
        autoApproveWeb: false,
        timeline,
      };
    }

    default:
      return {};
  }
}

/**
 * A call that has output or a result is no longer waiting for an answer. Coming
 * back to a running task replays its requests too, answered ones included, and
 * the last of them stayed on screen asking again.
 */
function answered(s: SessionState, toolCallId: string): Partial<SessionState> {
  return s.approval?.toolCallId && s.approval.toolCallId === toolCallId ? { approval: null } : {};
}

function progressUpdate(state: RunProgressState, message: string): Partial<SessionState> {
  const terminal = state === "completed" || state === "failed" || state === "cancelled";
  const agentState: AgentState =
    state === "executing"
      ? "running_tool"
      : state === "awaiting_approval"
        ? "awaiting_approval"
        : state === "completed"
          ? "done"
          : state === "cancelled" || state === "failed"
            ? "stopped"
            : "calling_model";
  return {
    taskProgress: { state, message },
    busy: !terminal,
    agentState,
    ...(terminal ? { stopping: false } : {}),
  };
}

// Mark any still-streaming assistant message as complete when the turn ends.
// Returns a fresh array (safe for the caller to push onto).
function finalizeStreaming(s: SessionState, incompleteCode?: string): TimelineItem[] {
  return s.timeline.map((item) => {
    if (item.kind === "assistant" && item.streaming)
      return {
        ...item,
        streaming: false,
        ...(incompleteCode ? { incomplete: true, errorCode: incompleteCode } : {}),
      };
    // A turn that ends without ever producing an answer -- stopped, or an error
    // mid-thought -- still has to stop the thinking card's timer.
    if (item.kind === "thinking" && item.streaming) {
      return { ...item, streaming: false, endedAt: Date.now() };
    }
    return item;
  });
}

/**
 * The project a conversation started from the new-conversation screen joins
 * (`?in=<id>`), read once, when its first message creates it.
 */
function projectForNewConversation(): { project_id?: string } {
  const projects = useProjects.getState();
  const id = projects.draftProjectId;
  if (!id) return {};
  projects.setDraftProject(null);
  // A project deleted since this screen opened (Back to its `?in=` link):
  // the screen already shows no project, so the conversation starts outside
  // one instead of its first message failing with "project not found".
  if (projects.projects && !projects.projects.some((project) => project.id === id)) return {};
  return { project_id: id };
}

/** A conversation was just created inside a project: its count changed. */
function noteProjectConversation(created: SessionSummary): void {
  if (created.project_id) void useProjects.getState().changed();
}
