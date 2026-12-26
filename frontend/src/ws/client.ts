// A small typed WebSocket client with auto-reconnect.
//
// It owns the socket lifecycle and nothing else: decode inbound JSON to a
// ServerEvent and hand it to a callback; expose send() for ClientMessages; and
// reconnect with capped backoff when the socket drops. The store wires the
// callbacks; this file has no app state of its own.

import { authToken } from "../api/client";
import { normalizeServerEvent, type ClientMessage, type ServerEvent } from "./events";

/**
 * The mode a conversation runs in, as the server names it.
 *
 * `work` is Work's general agent; `research` is a Work task whose next message
 * runs the research pipeline. The server picks the loop as the task connects, so
 * going from one to the other connects again (`setResearch`). `coding` is Code.
 * 2.x stored Work's conversations as `chat`, which `sessionMode` reads as `work`.
 */
export type Mode = "skeleton" | "coding" | "work" | "research";

const MODES: readonly Mode[] = ["skeleton", "coding", "work", "research"];

/** A mode the server sent or stored, under its 3.0 name; null when unknown. */
export function sessionMode(value: unknown): Mode | null {
  if (value === "chat") return "work";
  return typeof value === "string" && (MODES as readonly string[]).includes(value)
    ? (value as Mode)
    : null;
}

export interface WsHandlers {
  onEvent: (event: ServerEvent) => void;
  onOpen: () => void;
  /** `attempt` is the reconnect number (0 = a clean close, no retry pending). */
  onClose: (attempt: number) => void;
  /** The handshake arrived and could not be read, so this task cannot connect. */
  onUnreadable?: () => void;
}

function wsUrl(
  mode: Mode,
  demo: boolean,
  sessionId: string,
  afterRunId: string | null,
  afterSequence: number,
): string {
  const query = new URLSearchParams({ mode, session_id: sessionId });
  if (afterRunId && afterSequence >= 0) {
    query.set("after_run_id", afterRunId);
    query.set("after_sequence", String(afterSequence));
  }
  if (demo) query.set("demo", "1");
  const configured = import.meta.env.VITE_WS_URL as string | undefined;
  if (configured) return `${configured.replace(/\/$/, "")}/api/v2/ws?${query}`;
  // Same-origin default: Vite proxies /ws to the backend in dev.
  const proto = location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${location.host}/api/v2/ws?${query}`;
}

export class ChatSocket {
  private ws: WebSocket | null = null;
  private mode: Mode;
  private demo: boolean;
  private sessionId: string | null;
  private handlers: WsHandlers;
  private retries = 0;
  private closedByUser = false;
  private reconnectTimer: number | null = null;
  private generation = 0;
  private retryAllowed = true;
  /** This connection's handshake arrived: from here on it is a working one. */
  private ready = false;
  private lastRunId: string | null = null;
  private lastSequence = -1;

  constructor(mode: Mode, handlers: WsHandlers, demo = false, sessionId: string | null = null) {
    this.mode = mode;
    this.demo = demo;
    this.sessionId = sessionId;
    this.handlers = handlers;
  }

  /**
   * Adopt the session the server assigned.
   *
   * Load-bearing for reconnects. A brand-new connection starts with no session
   * id; the server creates one and reports it in `ready`. Without writing it
   * back here, a dropped packet would reconnect with no `session` param, the
   * server would open a *fresh* conversation, and the next prompt would reach a
   * model with none of the history still on screen — silently.
   */
  setSessionId(sessionId: string | null): void {
    this.sessionId = sessionId;
  }

  /**
   * Whether the next connection asks only for what followed the last event
   * seen. The window then already shows everything before it.
   */
  get hasCursor(): boolean {
    return this.lastRunId !== null;
  }

  connect(): void {
    this.closedByUser = false;
    this.retryAllowed = true;
    this.ready = false;
    this.clearReconnectTimer();
    const generation = ++this.generation;
    this.disposeCurrentSocket();
    void this.open(generation);
  }

  private async open(generation: number): Promise<void> {
    if (!this.sessionId) {
      this.handlers.onClose(0);
      return;
    }
    let token: string | null;
    try {
      token = await authToken();
    } catch {
      if (this.closedByUser || generation !== this.generation) return;
      this.handlers.onClose(this.retries + 1);
      this.scheduleReconnect();
      return;
    }
    if (this.closedByUser || generation !== this.generation) return;
    const protocols = token ? ["flow.v2", `flow.auth.${token}`] : ["flow.v2"];
    let ws: WebSocket;
    try {
      ws = new WebSocket(
        wsUrl(this.mode, this.demo, this.sessionId, this.lastRunId, this.lastSequence),
        protocols,
      );
    } catch {
      if (this.closedByUser || generation !== this.generation) return;
      this.handlers.onClose(this.retries + 1);
      this.scheduleReconnect();
      return;
    }
    this.ws = ws;

    const isCurrent = () => !this.closedByUser && generation === this.generation && this.ws === ws;

    ws.onopen = () => {
      if (!isCurrent()) return;
      this.handlers.onOpen();
    };
    ws.onmessage = (ev) => {
      if (!isCurrent()) return;
      let raw: unknown;
      let event: ServerEvent | null;
      try {
        raw = JSON.parse(ev.data);
        event = normalizeServerEvent(raw);
      } catch {
        // Ignore non-JSON frames; the protocol is JSON-only.
        return;
      }
      if (!event && !this.ready && isHandshake(raw)) {
        // Waiting for a better one would be waiting for ever: the server sends
        // the same again on every connection.
        this.retryAllowed = false;
        this.handlers.onUnreadable?.();
        ws.close();
        return;
      }
      const cursor = envelopeCursor(raw);
      if (cursor && cursor.runId === this.lastRunId && cursor.sequence <= this.lastSequence) return;
      if (event?.type === "ready") {
        this.ready = true;
        // Only a connection that works starts the waits over. Counted from the
        // socket opening, one that opened and failed was retried every second
        // for as long as the app was open.
        this.retries = 0;
      }
      // Before the handshake it means this task cannot start. After it, a run
      // that failed for good says nothing about the connection, which must
      // still come back when it drops. Only a start that failed says it also
      // after the handshake, which comes before the run is replayed: the wait
      // had just started over, and it was tried every second for good.
      if (isFailedStart(raw) || (!this.ready && isTerminalConfigurationError(raw))) {
        this.retryAllowed = false;
      }
      // Acknowledgement-only events are deliberately not rendered, but they
      // still advance the replay cursor. Malformed/unknown frames must not:
      // accepting their sequence could make a valid later replay disappear.
      if (cursor && (event || isAcknowledgementEnvelope(raw))) {
        this.lastRunId = cursor.runId;
        this.lastSequence = cursor.sequence;
      }
      // Outside the catch above (B-080): a failure applying an event reaches
      // the renderer's error handler instead of vanishing with the event.
      if (event) this.handlers.onEvent(event);
    };
    ws.onclose = () => {
      if (!isCurrent()) return;
      this.ws = null;
      // Report the attempt we're about to make (0 when the user closed it), so
      // the UI can say "reconnecting (2)…" instead of a bare offline dot.
      const retry = !this.closedByUser && this.retryAllowed;
      this.handlers.onClose(retry ? this.retries + 1 : 0);
      if (retry) this.scheduleReconnect();
    };
    ws.onerror = () => {
      if (isCurrent()) ws.close();
    };
  }

  private scheduleReconnect(): void {
    const delay = Math.min(1000 * 2 ** this.retries, 10000);
    this.retries += 1;
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null;
      this.connect();
    }, delay);
  }

  /** Reconnect now, skipping the remaining backoff (the UI's "Retry" action). */
  reconnectNow(): void {
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.retries = 0;
    this.connect();
  }

  send(msg: ClientMessage): boolean {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(msg));
      return true;
    }
    return false;
  }

  close(): void {
    this.closedByUser = true;
    this.generation += 1;
    this.clearReconnectTimer();
    this.disposeCurrentSocket();
  }

  private clearReconnectTimer(): void {
    if (this.reconnectTimer === null) return;
    window.clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
  }

  /** Detach handlers before closing so an obsolete socket cannot mutate UI. */
  private disposeCurrentSocket(): void {
    const current = this.ws;
    this.ws = null;
    if (!current) return;
    current.onopen = null;
    current.onmessage = null;
    current.onclose = null;
    current.onerror = null;
    if (current.readyState === WebSocket.CONNECTING || current.readyState === WebSocket.OPEN) {
      current.close();
    }
  }
}

interface EnvelopeCursor {
  runId: string;
  sequence: number;
}

function envelopeCursor(frame: unknown): EnvelopeCursor | null {
  if (!frame || typeof frame !== "object") return null;
  const record = frame as Record<string, unknown>;
  if (record.version !== "1.0" && record.version !== "2.0") return null;
  if (typeof record.type !== "string") return null;
  if (!record.payload || typeof record.payload !== "object") return null;
  if (typeof record.run_id !== "string" || !record.run_id) return null;
  if (
    typeof record.sequence !== "number" ||
    !Number.isSafeInteger(record.sequence) ||
    record.sequence < 0
  )
    return null;
  return { runId: record.run_id, sequence: record.sequence };
}

function isHandshake(frame: unknown): boolean {
  return !!frame && typeof frame === "object" && (frame as { type?: unknown }).type === "ready";
}

function isAcknowledgementEnvelope(frame: unknown): boolean {
  if (!frame || typeof frame !== "object") return false;
  const type = (frame as Record<string, unknown>).type;
  return type === "prompt_ack" || type === "message_completed";
}

/** What an error frame says, or null when it is another kind of frame. */
function errorPayload(frame: unknown): Record<string, unknown> | null {
  if (!frame || typeof frame !== "object") return null;
  const record = frame as Record<string, unknown>;
  if (record.type !== "error") return null;
  return record.payload && typeof record.payload === "object"
    ? (record.payload as Record<string, unknown>)
    : record;
}

/** Sent only while a connection is being opened, never about a run. */
function isFailedStart(frame: unknown): boolean {
  return errorPayload(frame)?.code === "session_start_failed";
}

function isTerminalConfigurationError(frame: unknown): boolean {
  const payload = errorPayload(frame);
  if (!payload) return false;
  const code = String(payload.code ?? "");
  return (
    payload.retryable === false ||
    code === "session_start_failed" ||
    code === "session_not_found" ||
    code === "session_required"
  );
}
