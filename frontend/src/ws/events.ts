// The wire contract, mirroring backend/app/agent/serialize.py + ws.py.
// These are exactly the JSON shapes the WebSocket sends; the store switches on
// `type`. Keep this file in lockstep with the backend serializer.

import { z } from "zod";
import type { ResearchBasis, UsageTotals } from "../api/types";
import type { WebSearchMode } from "../lib/webSearch";

export type AgentState =
  "idle" | "calling_model" | "awaiting_approval" | "running_tool" | "stopped" | "done";

export type PlanStatus = "pending" | "active" | "done";

export interface PlanStep {
  text: string;
  status: PlanStatus;
}

export interface Usage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  /** Exact reasoning tokens, present only when the provider reports a split. */
  reasoning_tokens?: number;
  cache_read_tokens?: number;
  cache_write_tokens?: number;
  estimated?: boolean;
}

/** A file attached to a prompt (POST /api/v1/attachments). */
export interface AttachmentInfo {
  id: string;
  filename: string;
  media_type: string;
  kind: "image" | "pdf" | "text";
  byte_size: number;
  pages?: number | null;
  preview?: string | null;
}

/** Where a prompt sits among its alternatives: ‹ index+1 / count ›. */
export interface BranchInfo {
  index: number;
  count: number;
  /** Seqs of every alternative, oldest first; select one to switch branch. */
  siblings: number[];
}

/** One message replayed from a restored session (not a live event). */
export interface RestoredMessage {
  role: "system" | "user" | "assistant" | "tool";
  content: string | null;
  incomplete?: boolean;
  error_code?: string | null;
  name: string | null;
  /** On `role: "tool"`: false when the step failed; left out when it did not. */
  ok?: boolean;
  /** On `role: "tool"` — which call this result answers. Pair by this, not name. */
  tool_call_id: string | null;
  /** `arguments` is the raw JSON string the model produced. */
  tool_calls: { id: string; name: string; arguments: string }[];
  /** The stored position; edit and regenerate address a prompt by it. */
  seq?: number;
  branch?: BranchInfo;
  /** The thinking shown before this answer, kept with it (never replayed). */
  reasoning?: string;
  attachments?: AttachmentInfo[];
  /** On a prompt: the run it started, whose usage its answer shows. On an
   * answer: the run that wrote it, another one after a resume. */
  run_id?: string;
}

export interface ReadyEvent {
  type: "ready";
  mode: string;
  demo: boolean;
  /** The conversation this socket is attached to; persists across reloads. */
  session_id: string | null;
  /** Prior messages to redraw when resuming a session; empty for a new one. */
  history: RestoredMessage[];
  context_summary?: string | null;
  usage_totals?: UsageTotals | null;
  adapters: { llm: string; search: string; sandbox: string; memory: string };
  research?: {
    basis: ResearchBasis;
    web_search_available: boolean;
    search_profile_id: string | null;
    warning: string | null;
    /** No configured web search provider: key-free sources only. */
    limited_sources?: boolean;
    /** An interrupted research run that can be resumed. */
    resumable?: ResumableResearch | null;
  };
}
export interface ResumableResearch {
  run_id: string;
  stage: string;
  question: string;
  updated_at: number;
}
export interface StateEvent {
  type: "state";
  state: AgentState;
}
export interface TextDeltaEvent {
  type: "text_delta";
  delta: string;
}
export interface ReasoningDeltaEvent {
  type: "reasoning_delta";
  delta: string;
}
export interface PromptStartedEvent {
  type: "prompt_started";
  text: string;
}
export interface ToolCallEvent {
  type: "tool_call";
  tool_call_id: string;
  name: string;
  args: Record<string, unknown>;
}
export interface ToolResultEvent {
  type: "tool_result";
  tool_call_id: string;
  name: string;
  ok: boolean;
  summary: string;
  duration_ms?: number;
  decision?: string;
  decided_by?: string;
  output_run_id?: string | null;
  /** Attachment ids of the images the call made (screenshots), oldest first. */
  images?: string[];
}
export interface ToolOutputDeltaEvent {
  type: "tool_output_delta";
  tool_call_id: string;
  name: string;
  stream: "stdout" | "stderr" | "result";
  delta: string;
}
export interface UsageEvent {
  type: "usage";
  usage: Usage;
  context_tokens: number;
  context_budget: number;
}
export interface ContextEvent {
  type: "context";
  input_tokens: number;
  output_reserve: number;
  context_budget: number;
  estimated: boolean;
}
export interface UsageCumulativeEvent {
  type: "usage_cumulative";
  call_id: string;
  totals: UsageTotals;
}
export interface ContextSummaryEvent {
  type: "context_summary";
  summary: string;
  source: "model" | "fallback";
}
export interface RetryEvent {
  type: "retry";
  attempt: number;
  max_attempts: number;
  delay_s: number;
  reason: string;
}
export interface ErrorEvent {
  type: "error";
  message: string;
  code?: string;
  hint?: string;
  retryable?: boolean;
}
export interface TurnEndEvent {
  type: "turn_end";
  // True when the turn ended because the user hit Stop, rather than completing.
  stopped: boolean;
  status?: "completed" | "failed" | "cancelled";
  error_code?: string | null;
  /** The run that ended. */
  runId?: string | null;
}
export interface PlanEvent {
  type: "plan";
  steps: PlanStep[];
}
export interface ApprovalRequestEvent {
  type: "approval_request";
  id: string;
  kind: string;
  summary: string;
  // For a write/edit this is a unified diff, rendered red/green in review.
  detail: string;
  // The full proposed file content, so the user can hand-edit before approving.
  proposed_content: string | null;
  /** The file as it is now ("" when new), for hunk-by-hunk review. */
  original_content?: string | null;
  /** The call that is waiting: its output or result means it was answered. */
  tool_call_id?: string | null;
  tool_name?: string | null;
  scope_description?: string | null;
  expires_at?: number;
  /** The command prefix "Always allow" would add; null when it cannot be offered. */
  allow_prefix?: string | null;
  /** Why Flow asks, as short tags (access/risk.py): `sends_message`, `types_text`… */
  risk_tags?: string[];
  /** The app the action is in ("Notepad"); null when it is not about an app. */
  target_app?: string | null;
  /** A picture of what the action is aimed at (an attachment id). */
  preview_attachment_id?: string | null;
  /** Where the idea came from when it was not the user ("email from a@b.com"). */
  source?: string | null;
  /** The answers offered: `look_task`, `act_always`, `take_over`… */
  offers?: string[];
}
export interface TurnReportEvent {
  type: "turn_report";
  run_id: string;
  files: { path: string; added: number | null; removed: number | null }[];
  file_count: number;
  added: number;
  removed: number;
  checks: string | null;
}
export interface RewoundEvent {
  type: "rewound";
  seq: number;
  code: boolean;
  conversation: boolean;
}
export interface ApprovalExpiredEvent {
  type: "approval_expired";
  id: string;
  message: string;
}
/** The request was answered, so a window that comes back to the run drops it. */
export interface ApprovalResolvedEvent {
  type: "approval_resolved";
  id: string;
}
export interface ArtifactUpsertedEvent {
  type: "artifact_upserted";
  artifact: {
    id: string;
    session_id: string;
    run_id: string | null;
    kind: string;
    title: string;
    content: string;
    metadata: Record<string, unknown>;
    created_at: number;
    updated_at: number;
  };
}
export interface ResearchBasisEvent {
  type: "research_basis";
  basis: ResearchBasis;
  webSearchAvailable: boolean;
  limitedSources?: boolean;
  /** The run that says it of itself. */
  runId?: string | null;
}

/**
 * One update from the research pipeline: a stage starting or ending, the plan,
 * a worker, progress against the budget, the reflection, the verification...
 * ``kind`` names it; ``data`` carries its fields as the backend sent them.
 */
export interface ResearchUpdateEvent {
  type: "research_update";
  kind: string;
  data: Record<string, unknown>;
  /** The run it is about. */
  runId?: string | null;
}

export type RunProgressState =
  | "queued"
  | "planning"
  | "executing"
  | "verifying"
  | "awaiting_approval"
  | "completed"
  | "failed"
  | "cancelled";

export interface RunSnapshotEvent {
  type: "run_snapshot";
  state: RunProgressState;
  snapshot: Record<string, unknown>;
}

export interface TaskProgressEvent {
  type: "task_progress";
  state: RunProgressState;
  message: string;
}

/**
 * The local model's state while a turn waits for it (ADR-036): Flow starting
 * Ollama, then loading the model into memory, then ready to read the prompt.
 */
export interface ModelStatusEvent {
  type: "model_status";
  state: "starting" | "loading" | "ready" | "error";
  model: string;
  message: string;
}

export interface CapabilitiesUpdatedEvent {
  type: "capabilities_updated";
  mode: string;
  workspaceAvailable: boolean;
  webSearchAvailable: boolean;
  /** Active search adapter name, e.g. "tavily" or "auto:duckduckgo" after a fallback. */
  search?: string;
  /** Code knowledge-graph state for coding sessions. */
  codeGraph?: "unavailable" | "building" | "ready";
  provider: Record<string, unknown>;
  permissions: Record<string, unknown>;
}

/** A research source persisted mid-run, streamed so sources render as they land. */
export interface ResearchSourceAddedEvent {
  type: "research_source_added";
  /** Durable research_sources row id (null when persistence is unavailable). */
  sourceId: string | null;
  /** The in-run [n] ordinal used by citations. */
  ordinal: number;
  title: string | null;
  url: string;
  toolCallId: string | null;
}

/**
 * A library document the chat retrieval tool drew a passage from.
 *
 * Deliberately not a `ResearchSourceAddedEvent`: that one carries a URL and a
 * persisted source row, and a document has neither — it already has its own
 * durable row, and giving it a fabricated URL would put it in the research
 * Sources tab where it does not belong.
 */
export interface DocumentCitationAddedEvent {
  type: "document_citation_added";
  documentId: string;
  title: string;
  /** The in-run [n] the transcript shows; stable per document. */
  ordinal: number;
  toolCallId: string | null;
}

export interface NotificationEvent {
  type: "notification";
  level: "info" | "warning" | "error";
  title: string;
  message: string;
}

/** One project check run after the agent's edits (5.5). */
export interface VerificationCheck {
  name: string;
  command: string;
  ok?: boolean;
  exit_code?: number | null;
  timed_out?: boolean;
  /** Tail of the output, for failed checks only. */
  output?: string;
  pre_existing?: boolean;
}

/** Automatic verification after a turn that edited files. */
export interface VerificationEvent {
  type: "verification";
  status: "running" | "passed" | "failed" | "already_failing" | "skipped";
  round: number;
  reason?: string;
  checks: VerificationCheck[];
}

/** The transcript switched to another branch; redraw it from this history. */
export interface HistoryReplacedEvent {
  type: "history_replaced";
  history: RestoredMessage[];
}

/** The model named the conversation after its first answer. */
export interface SessionTitleEvent {
  type: "session_title";
  title: string;
}

/** A message typed while the agent worked was taken: it reads it at its next
 * step (3.0, ADR-062). Until `steer_read` the window shows it as waiting. */
export interface SteerAcceptedEvent {
  type: "steer_accepted";
  text: string;
}

/** The agent now reads the oldest `count` of the messages it had taken. */
export interface SteerReadEvent {
  type: "steer_read";
  count: number;
}

/** The newest prompt was stored: its seq, and its branch when it has siblings. */
export interface TurnPersistedEvent {
  type: "turn_persisted";
  userSeq: number;
  runId?: string;
  branch?: BranchInfo;
}

/** The workspace code graph is building: files parsed so far. */
export interface GraphProgressEvent {
  type: "graph_progress";
  phase: string | null;
  done: number;
  total: number;
}

/** The code graph finished building, or failed to. */
export interface GraphStatusEvent {
  type: "graph_status";
  state: "idle" | "building" | "ready" | "error";
  error: string | null;
}

/**
 * Flow's hands are on an app now (`app`), or no longer (null). A connection
 * event: not persisted, never replayed.
 */
export interface UsingAppEvent {
  type: "using_app";
  app: string | null;
}
/** Files changed and the graph took them in (the agent's edits or the watcher). */
export interface GraphUpdatedEvent {
  type: "graph_updated";
  files: string[];
  version: number;
}

export type ServerEvent =
  | ReadyEvent
  | StateEvent
  | TextDeltaEvent
  | ReasoningDeltaEvent
  | PromptStartedEvent
  | ToolCallEvent
  | ToolResultEvent
  | ToolOutputDeltaEvent
  | UsageEvent
  | UsageCumulativeEvent
  | ContextEvent
  | ContextSummaryEvent
  | PlanEvent
  | RetryEvent
  | ErrorEvent
  | TurnEndEvent
  | ApprovalRequestEvent
  | ApprovalExpiredEvent
  | ApprovalResolvedEvent
  | RewoundEvent
  | TurnReportEvent
  | ArtifactUpsertedEvent
  | ResearchBasisEvent
  | RunSnapshotEvent
  | TaskProgressEvent
  | ModelStatusEvent
  | CapabilitiesUpdatedEvent
  | ResearchSourceAddedEvent
  | DocumentCitationAddedEvent
  | NotificationEvent
  | HistoryReplacedEvent
  | SessionTitleEvent
  | SteerAcceptedEvent
  | SteerReadEvent
  | TurnPersistedEvent
  | VerificationEvent
  | GraphProgressEvent
  | GraphStatusEvent
  | GraphUpdatedEvent
  | ResearchUpdateEvent
  | UsingAppEvent;

/** A research run's mode and output format (ADR-040), sent with its prompt.
 * The server still accepts the retired depth, budget and site-rule fields
 * from older clients and ignores them. */
export interface ResearchRunOptions {
  preset?: "standard" | "deep";
  style?: "chat" | "detailed" | "comparison" | "literature" | "fact_check";
  /** Pages to read first, with any links in the question. */
  source_urls?: string[];
}

// Client -> server messages.
export type ClientMessage =
  | {
      type: "prompt";
      text: string;
      /** Send as a new version of the prompt with this seq (edit/regenerate). */
      branch_from?: number;
      /** Attachment ids uploaded for this conversation. */
      attachments?: string[];
      /** Research mode: this run's depth preset and budgets. */
      research?: ResearchRunOptions;
      /** The Think toggle for this turn, for a model that can switch it. */
      thinking?: boolean;
      /** Web search for this turn: never, only when allowed, or freely. */
      web_search?: WebSearchMode;
    }
  | {
      type: "research_control";
      action: "steer" | "resume" | "write_now";
      text?: string;
      run_id?: string;
    }
  | { type: "select_branch"; seq: number }
  | { type: "compact" }
  | { type: "rewind"; seq: number; restore_code: boolean; restore_conversation: boolean }
  // `edited_content` set => the "Edit" path: apply this instead of the proposal.
  | {
      type: "approval";
      id: string;
      approved: boolean;
      edited_content?: string;
      remember_session?: boolean;
      always_allow?: boolean;
      message?: string;
      /** A grant: look or act in an app, read or edit a folder; this task or always. */
      grant?: `${"look" | "act" | "read" | "edit"}_${"task" | "always"}`;
      /** The user does this step themselves; Flow waits. */
      take_over?: boolean;
    }
  | { type: "cancel" }
  | { type: "artifact_update"; artifact_id: string; content: string }
  | { type: "terminal_input"; data: string };

const attachmentSchema = z
  .object({
    id: z.string(),
    filename: z.string(),
    media_type: z.string(),
    kind: z.enum(["image", "pdf", "text"]),
    byte_size: z.number().int().nonnegative(),
    pages: z.number().int().nonnegative().nullable().optional(),
    preview: z.string().nullable().optional(),
  })
  // The REST shape adds ownership and timestamps the transcript does not need.
  .loose();

const branchSchema = z.object({
  index: z.number().int().nonnegative(),
  count: z.number().int().positive(),
  siblings: z.array(z.number().int().nonnegative()),
});

// Every shape here ignores a field it does not know. They used to refuse one, and
// a refused shape drops its whole event: when the server began to mark failed
// steps, a task that had one could no longer be opened.
const restoredMessageSchema = z.object({
  role: z.enum(["system", "user", "assistant", "tool"]),
  content: z.string().nullable(),
  incomplete: z.boolean().optional(),
  error_code: z.string().nullable().optional(),
  name: z.string().nullable(),
  tool_call_id: z.string().nullable(),
  tool_calls: z.array(
    z.object({
      id: z.string(),
      name: z.string(),
      arguments: z.string(),
    }),
  ),
  seq: z.number().int().nonnegative().optional(),
  branch: branchSchema.optional(),
  reasoning: z.string().optional(),
  attachments: z.array(attachmentSchema).optional(),
  run_id: z.string().optional(),
  // Only on a step that failed.
  ok: z.boolean().optional(),
});

const adaptersSchema = z.object({
  llm: z.string(),
  search: z.string(),
  sandbox: z.string(),
  memory: z.string(),
});

const planStepSchema = z.object({
  text: z.string(),
  status: z.enum(["pending", "active", "done"]),
});

const usageTotalsSchema = z.object({
  calls: z.number().int().nonnegative(),
  prompt_tokens: z.number().int().nonnegative(),
  completion_tokens: z.number().int().nonnegative(),
  total_tokens: z.number().int().nonnegative(),
  reasoning_tokens: z.number().int().nonnegative().nullable(),
  cache_read_tokens: z.number().int().nonnegative().nullable(),
  cache_write_tokens: z.number().int().nonnegative().nullable(),
  estimated_tokens: z.number().int().nonnegative(),
  unknown_usage_calls: z.number().int().nonnegative(),
  cost_usd: z.string().regex(/^\d+(?:\.\d+)?(?:E[+-]?\d+)?$/i),
  unknown_cost_calls: z.number().int().nonnegative(),
  cost_estimated: z.boolean(),
});

const usageSchema = z.object({
  prompt_tokens: z.number(),
  completion_tokens: z.number(),
  total_tokens: z.number(),
  // Present only when the provider reports a split, so its absence means "not
  // reported" rather than zero.
  reasoning_tokens: z.number().optional(),
  cache_read_tokens: z.number().optional(),
  cache_write_tokens: z.number().optional(),
  estimated: z.boolean().optional(),
});

const runProgressStateSchema = z.enum([
  "queued",
  "planning",
  "executing",
  "verifying",
  "awaiting_approval",
  "completed",
  "failed",
  "cancelled",
]);

const envelopeSchema = z.object({
  version: z.enum(["1.0", "2.0"]),
  type: z.string(),
  session_id: z.string().nullable(),
  run_id: z.string().nullable(),
  turn_id: z.string().nullable(),
  sequence: z.number().int().nonnegative(),
  timestamp: z.number(),
  payload: z.record(z.string(), z.unknown()),
});

/**
 * The images a tool call made, from its `details` (`images: [{attachment_id}]`,
 * harness/core.py `with_images`). Anything malformed is skipped, not fatal:
 * the call's text result still shows.
 */
export function toolImages(details: Record<string, unknown> | null | undefined): string[] {
  const images = details?.images;
  if (!Array.isArray(images)) return [];
  const ids: string[] = [];
  for (const image of images) {
    const id = (image as { attachment_id?: unknown } | null)?.attachment_id;
    if (typeof id === "string" && /^[A-Za-z0-9_-]{1,128}$/.test(id)) ids.push(id);
  }
  return ids;
}

function decodePayload<T>(schema: z.ZodType<T>, value: unknown): T | null {
  const parsed = schema.safeParse(value);
  return parsed.success ? parsed.data : null;
}

/** Decode both the v1 envelope and the prototype's additive legacy frames. */
export function normalizeServerEvent(value: unknown): ServerEvent | null {
  if (!value || typeof value !== "object") return null;
  const frame = value as Record<string, unknown>;
  if (!frame.version || !frame.payload) {
    // Ignore additive control events old clients never rendered.
    if (frame.type === "prompt_ack") return null;
    return frame as unknown as ServerEvent;
  }
  const parsedEnvelope = envelopeSchema.safeParse(value);
  if (!parsedEnvelope.success) return null;
  const envelope = parsedEnvelope.data;
  const rawPayload = envelope.payload;
  switch (envelope.type) {
    case "ready": {
      const payload = decodePayload(
        z
          .object({
            mode: z.string(),
            demo: z.boolean(),
            history: z.array(restoredMessageSchema),
            context_summary: z.string().nullable().optional(),
            usage_totals: usageTotalsSchema.nullable().optional(),
            adapters: adaptersSchema,
          })
          .loose(),
        rawPayload,
      );
      if (!payload) return null;
      return {
        type: "ready",
        mode: payload.mode,
        demo: payload.demo,
        session_id: envelope.session_id,
        history: payload.history,
        context_summary: payload.context_summary,
        usage_totals: payload.usage_totals,
        adapters: payload.adapters,
        research: readResearchPayload(rawPayload),
      };
    }
    case "run_state": {
      const payload = decodePayload(
        z
          .object({
            state: z.string(),
            attempt: z.number().optional(),
            max_attempts: z.number().optional(),
            delay_s: z.number().optional(),
            reason: z.string().optional(),
          })
          .loose(),
        rawPayload,
      );
      if (!payload) return null;
      if (payload.state === "retrying") {
        return {
          type: "retry",
          attempt: payload.attempt ?? 1,
          max_attempts: payload.max_attempts ?? 1,
          delay_s: payload.delay_s ?? 0,
          reason: payload.reason ?? "provider retry",
        };
      }
      if (
        !["idle", "calling_model", "awaiting_approval", "running_tool", "stopped", "done"].includes(
          payload.state,
        )
      )
        return null;
      return { type: "state", state: payload.state as AgentState };
    }
    case "message_delta": {
      const payload = decodePayload(z.object({ delta: z.string() }).loose(), rawPayload);
      return payload ? { type: "text_delta", delta: payload.delta } : null;
    }
    case "prompt_started": {
      const payload = decodePayload(z.object({ text: z.string().min(1) }).loose(), rawPayload);
      return payload ? { type: "prompt_started", text: payload.text } : null;
    }
    case "thinking_delta": {
      const payload = decodePayload(z.object({ delta: z.string() }).loose(), rawPayload);
      return payload ? { type: "reasoning_delta", delta: payload.delta } : null;
    }
    case "tool_started": {
      const payload = decodePayload(
        z
          .object({
            tool_call_id: z.string().min(1),
            name: z.string().min(1),
            arguments: z.record(z.string(), z.unknown()),
          })
          .loose(),
        rawPayload,
      );
      if (!payload) return null;
      return {
        type: "tool_call",
        tool_call_id: payload.tool_call_id,
        name: payload.name,
        args: payload.arguments,
      };
    }
    case "tool_completed": {
      const payload = decodePayload(
        z
          .object({
            tool_call_id: z.string().min(1),
            name: z.string().min(1),
            ok: z.boolean(),
            summary: z.string(),
            duration_ms: z.number().nonnegative().optional(),
            decision: z.string().optional(),
            decided_by: z.string().optional(),
            output_run_id: z.string().nullable().optional(),
            details: z.record(z.string(), z.unknown()).nullable().optional(),
          })
          .loose(),
        rawPayload,
      );
      if (!payload) return null;
      const images = toolImages(payload.details);
      return {
        type: "tool_result",
        tool_call_id: payload.tool_call_id,
        name: payload.name,
        ok: payload.ok,
        summary: payload.summary,
        duration_ms: payload.duration_ms,
        decision: payload.decision,
        decided_by: payload.decided_by,
        output_run_id: payload.output_run_id,
        ...(images.length ? { images } : {}),
      };
    }
    case "tool_output_delta": {
      const payload = decodePayload(
        z
          .object({
            tool_call_id: z.string().min(1),
            name: z.string().min(1),
            stream: z.enum(["stdout", "stderr", "result"]),
            delta: z.string(),
          })
          .loose(),
        rawPayload,
      );
      if (!payload) return null;
      return {
        type: "tool_output_delta",
        tool_call_id: payload.tool_call_id,
        name: payload.name,
        stream: payload.stream,
        delta: payload.delta,
      };
    }
    case "plan_updated": {
      const payload = decodePayload(
        z
          .object({
            steps: z.array(planStepSchema),
          })
          .loose(),
        rawPayload,
      );
      return payload ? { type: "plan", steps: payload.steps } : null;
    }
    case "approval_required": {
      const payload = decodePayload(
        z
          .object({
            id: z.string().min(1),
            kind: z.string(),
            summary: z.string(),
            detail: z.string(),
            proposed_content: z.string().nullable().optional(),
            original_content: z.string().nullable().optional(),
            tool_call_id: z.string().nullable().optional(),
            tool_name: z.string().nullable().optional(),
            scope_description: z.string().nullable().optional(),
            expires_at: z.number().optional(),
            allow_prefix: z.string().nullable().optional(),
            risk_tags: z.array(z.string()).nullable().optional(),
            target_app: z.string().nullable().optional(),
            preview_attachment_id: z
              .string()
              .regex(/^[A-Za-z0-9_-]{1,128}$/)
              .nullable()
              .optional()
              .catch(null),
            source: z.string().nullable().optional(),
            offers: z.array(z.string()).nullable().optional(),
          })
          .loose(),
        rawPayload,
      );
      if (!payload) return null;
      return {
        type: "approval_request",
        id: payload.id,
        kind: payload.kind,
        summary: payload.summary,
        detail: payload.detail,
        proposed_content: payload.proposed_content ?? null,
        original_content: payload.original_content ?? null,
        tool_call_id: payload.tool_call_id ?? null,
        tool_name: payload.tool_name,
        scope_description: payload.scope_description,
        expires_at: payload.expires_at,
        allow_prefix: payload.allow_prefix ?? null,
        risk_tags: payload.risk_tags ?? [],
        target_app: payload.target_app ?? null,
        preview_attachment_id: payload.preview_attachment_id ?? null,
        source: payload.source ?? null,
        offers: payload.offers ?? [],
      };
    }
    case "approval_resolved": {
      const payload = decodePayload(z.object({ id: z.string() }).loose(), rawPayload);
      return payload ? { type: "approval_resolved", id: payload.id } : null;
    }
    case "approval_expired": {
      const payload = decodePayload(
        z.object({ id: z.string(), message: z.string() }).loose(),
        rawPayload,
      );
      return payload
        ? { type: "approval_expired", id: payload.id, message: payload.message }
        : null;
    }
    case "context": {
      const payload = decodePayload(
        z.object({
          input_tokens: z.number().nonnegative(),
          output_reserve: z.number().nonnegative(),
          context_budget: z.number().positive(),
          estimated: z.boolean(),
        }),
        rawPayload,
      );
      return payload ? { type: "context", ...payload } : null;
    }
    case "context_summary": {
      const payload = decodePayload(
        z.object({ summary: z.string(), source: z.enum(["model", "fallback"]) }),
        rawPayload,
      );
      return payload ? { type: "context_summary", ...payload } : null;
    }
    case "usage_cumulative": {
      const payload = decodePayload(
        z.object({ call_id: z.string(), totals: usageTotalsSchema }),
        rawPayload,
      );
      return payload ? { type: "usage_cumulative", ...payload } : null;
    }
    case "usage": {
      const payload = decodePayload(
        z
          .object({
            usage: usageSchema,
            context_tokens: z.number(),
            context_budget: z.number().positive(),
          })
          .loose(),
        rawPayload,
      );
      if (!payload) return null;
      return {
        type: "usage",
        usage: payload.usage,
        context_tokens: payload.context_tokens,
        context_budget: payload.context_budget,
      };
    }
    case "error": {
      const payload = decodePayload(
        z
          .object({
            message: z.string(),
            code: z.string().optional(),
            hint: z.string().optional(),
            retryable: z.boolean().optional(),
          })
          .loose(),
        rawPayload,
      );
      return payload
        ? {
            type: "error",
            message: payload.message,
            code: payload.code,
            hint: payload.hint,
            retryable: payload.retryable,
          }
        : null;
    }
    case "run_completed": {
      const payload = decodePayload(
        z
          .object({
            stopped: z.boolean().optional(),
            status: z.enum(["completed", "failed", "cancelled"]).optional(),
            error_code: z.string().nullable().optional(),
          })
          .loose(),
        rawPayload,
      );
      return payload
        ? {
            type: "turn_end",
            stopped: payload.stopped ?? false,
            runId: envelope.run_id,
            ...(payload.status ? { status: payload.status } : {}),
            ...(payload.error_code !== undefined ? { error_code: payload.error_code } : {}),
          }
        : null;
    }
    case "artifact_upserted": {
      const payload = decodePayload(
        z
          .object({
            id: z.string().min(1),
            kind: z.string(),
            title: z.string(),
            content: z.string(),
            metadata: z.record(z.string(), z.unknown()),
          })
          .loose(),
        rawPayload,
      );
      if (!payload) return null;
      return {
        type: "artifact_upserted",
        artifact: {
          id: payload.id,
          session_id: String(envelope.session_id ?? ""),
          run_id: envelope.run_id,
          kind: payload.kind,
          title: payload.title,
          content: payload.content,
          metadata: payload.metadata,
          created_at: envelope.timestamp,
          updated_at: envelope.timestamp,
        },
      };
    }
    case "research_basis_changed": {
      const payload = decodePayload(
        z
          .object({
            basis: z.enum([
              "model_knowledge",
              "externally_verified",
              "mixed",
              "verification_unavailable",
            ]),
            web_search_available: z.boolean(),
            limited_sources: z.boolean().optional(),
          })
          .loose(),
        rawPayload,
      );
      return payload
        ? {
            type: "research_basis",
            basis: payload.basis,
            runId: envelope.run_id,
            webSearchAvailable: payload.web_search_available,
            ...(payload.limited_sources !== undefined
              ? { limitedSources: payload.limited_sources }
              : {}),
          }
        : null;
    }
    case "research_update": {
      const payload = decodePayload(
        z.object({ kind: z.string().min(1).max(40) }).loose(),
        rawPayload,
      );
      if (!payload) return null;
      const { kind, ...data } = payload;
      return { type: "research_update", kind, data, runId: envelope.run_id };
    }
    case "run_snapshot": {
      const payload = decodePayload(
        z
          .object({
            state: runProgressStateSchema,
            snapshot: z.record(z.string(), z.unknown()),
          })
          .loose(),
        rawPayload,
      );
      return payload
        ? { type: "run_snapshot", state: payload.state, snapshot: payload.snapshot }
        : null;
    }
    case "task_progress": {
      const payload = decodePayload(
        z
          .object({
            state: runProgressStateSchema,
            message: z.string(),
          })
          .loose(),
        rawPayload,
      );
      return payload
        ? { type: "task_progress", state: payload.state, message: payload.message }
        : null;
    }
    case "model_status": {
      const payload = decodePayload(
        z
          .object({
            state: z.enum(["starting", "loading", "ready", "error"]),
            model: z.string(),
            message: z.string(),
          })
          .loose(),
        rawPayload,
      );
      return payload
        ? {
            type: "model_status",
            state: payload.state,
            model: payload.model,
            message: payload.message,
          }
        : null;
    }
    case "capabilities_updated": {
      const payload = decodePayload(
        z
          .object({
            mode: z.string(),
            workspace_available: z.boolean(),
            web_search_available: z.boolean(),
            search: z.string().optional(),
            code_graph: z.enum(["unavailable", "building", "ready"]).optional(),
            provider: z.record(z.string(), z.unknown()),
            permissions: z.record(z.string(), z.unknown()),
          })
          .loose(),
        rawPayload,
      );
      return payload
        ? {
            type: "capabilities_updated",
            mode: payload.mode,
            workspaceAvailable: payload.workspace_available,
            webSearchAvailable: payload.web_search_available,
            search: payload.search,
            codeGraph: payload.code_graph,
            provider: payload.provider,
            permissions: payload.permissions,
          }
        : null;
    }
    case "research_source_added": {
      const payload = decodePayload(
        z
          .object({
            source_id: z.string().nullable(),
            ordinal: z.number().int().positive(),
            title: z.string().nullable(),
            url: z.string().min(1),
            tool_call_id: z.string().nullable(),
          })
          .loose(),
        rawPayload,
      );
      return payload
        ? {
            type: "research_source_added",
            sourceId: payload.source_id,
            ordinal: payload.ordinal,
            title: payload.title,
            url: payload.url,
            toolCallId: payload.tool_call_id,
          }
        : null;
    }
    case "document_citation_added": {
      const payload = decodePayload(
        z
          .object({
            document_id: z.string().min(1),
            title: z.string(),
            ordinal: z.number().int().positive(),
            tool_call_id: z.string().nullable(),
          })
          .loose(),
        rawPayload,
      );
      return payload
        ? {
            type: "document_citation_added",
            documentId: payload.document_id,
            title: payload.title,
            ordinal: payload.ordinal,
            toolCallId: payload.tool_call_id,
          }
        : null;
    }
    case "notification": {
      const payload = decodePayload(
        z
          .object({
            level: z.enum(["info", "warning", "error"]),
            title: z.string(),
            message: z.string(),
          })
          .loose(),
        rawPayload,
      );
      return payload
        ? {
            type: "notification",
            level: payload.level,
            title: payload.title,
            message: payload.message,
          }
        : null;
    }
    case "verification": {
      const payload = decodePayload(
        z.object({
          status: z.enum(["running", "passed", "failed", "already_failing", "skipped"]),
          round: z.number().int().nonnegative(),
          reason: z.string().optional(),
          checks: z.array(
            z.object({
              name: z.string(),
              command: z.string(),
              ok: z.boolean().optional(),
              exit_code: z.number().int().nullable().optional(),
              timed_out: z.boolean().optional(),
              output: z.string().optional(),
              pre_existing: z.boolean().optional(),
            }),
          ),
        }),
        rawPayload,
      );
      return payload ? { type: "verification", ...payload } : null;
    }
    case "history_replaced": {
      const payload = decodePayload(
        z.object({ history: z.array(restoredMessageSchema) }),
        rawPayload,
      );
      return payload ? { type: "history_replaced", history: payload.history } : null;
    }
    case "turn_report": {
      const payload = decodePayload(
        z.object({
          run_id: z.string().min(1),
          files: z.array(
            z.object({
              path: z.string(),
              added: z.number().int().nullable(),
              removed: z.number().int().nullable(),
            }),
          ),
          file_count: z.number().int().nonnegative(),
          added: z.number().int().nonnegative(),
          removed: z.number().int().nonnegative(),
          checks: z.string().nullable(),
        }),
        rawPayload,
      );
      return payload ? { type: "turn_report", ...payload } : null;
    }
    case "rewound": {
      const payload = decodePayload(
        z.object({
          seq: z.number().int().nonnegative(),
          code: z.boolean(),
          conversation: z.boolean(),
        }),
        rawPayload,
      );
      return payload ? { type: "rewound", ...payload } : null;
    }
    case "steer_accepted": {
      const payload = decodePayload(
        z.object({
          text: z
            .string()
            .min(1)
            .max(64 * 1024),
        }),
        rawPayload,
      );
      return payload ? { type: "steer_accepted", text: payload.text } : null;
    }
    case "steer_read": {
      const payload = decodePayload(z.object({ count: z.number().int().positive() }), rawPayload);
      return payload ? { type: "steer_read", count: payload.count } : null;
    }
    case "session_title": {
      const payload = decodePayload(z.object({ title: z.string().min(1).max(200) }), rawPayload);
      return payload ? { type: "session_title", title: payload.title } : null;
    }
    case "turn_persisted": {
      const payload = decodePayload(
        z.object({
          user_seq: z.number().int().nonnegative(),
          run_id: z.string().optional(),
          branch: branchSchema.optional(),
        }),
        rawPayload,
      );
      return payload
        ? {
            type: "turn_persisted",
            userSeq: payload.user_seq,
            ...(payload.run_id ? { runId: payload.run_id } : {}),
            ...(payload.branch ? { branch: payload.branch } : {}),
          }
        : null;
    }
    case "graph_progress": {
      const payload = decodePayload(
        z
          .object({
            phase: z.string().nullable().optional(),
            done: z.number().int().nonnegative(),
            total: z.number().int().nonnegative(),
          })
          .loose(),
        rawPayload,
      );
      return payload
        ? {
            type: "graph_progress",
            phase: payload.phase ?? null,
            done: payload.done,
            total: payload.total,
          }
        : null;
    }
    case "graph_status": {
      const payload = decodePayload(
        z
          .object({
            state: z.enum(["idle", "building", "ready", "error"]),
            error: z.string().nullable().optional(),
          })
          .loose(),
        rawPayload,
      );
      return payload
        ? { type: "graph_status", state: payload.state, error: payload.error ?? null }
        : null;
    }
    case "using_app": {
      const payload = decodePayload(
        z.object({ app: z.string().max(200).nullable() }).loose(),
        rawPayload,
      );
      return payload ? { type: "using_app", app: payload.app } : null;
    }
    case "graph_updated": {
      const payload = decodePayload(
        z
          .object({
            files: z.array(z.string()).max(1_000),
            version: z.number().int().nonnegative(),
          })
          .loose(),
        rawPayload,
      );
      return payload
        ? { type: "graph_updated", files: payload.files, version: payload.version }
        : null;
    }
    // Deltas already built the visible assistant/tool output.
    case "prompt_ack":
    case "message_completed":
      return null;
    default:
      return null;
  }
}

function readResearchPayload(value: Record<string, unknown>): ReadyEvent["research"] {
  const parsed = z
    .object({
      research: z
        .object({
          basis: z.enum([
            "model_knowledge",
            "externally_verified",
            "mixed",
            "verification_unavailable",
          ]),
          web_search_available: z.boolean(),
          search_profile_id: z.string().nullable(),
          warning: z.string().nullable(),
          limited_sources: z.boolean().optional(),
          resumable: z
            .object({
              run_id: z.string(),
              stage: z.string(),
              question: z.string(),
              updated_at: z.number(),
            })
            .nullable()
            .optional(),
        })
        .loose()
        .optional(),
    })
    .loose()
    .safeParse(value);
  return parsed.success ? parsed.data.research : undefined;
}
