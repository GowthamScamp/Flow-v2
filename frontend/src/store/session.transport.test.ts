import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  authToken: vi.fn(async () => null as string | null),
  session: vi.fn(),
  transcript: vi.fn(),
  runs: vi.fn(),
  runEvents: vi.fn<(id: string) => Promise<Record<string, unknown>[]>>(async () => []),
  createSession: vi.fn(async () => ({ id: "new-session" })),
  artifacts: vi.fn(async () => []),
  cancelRun: vi.fn(),
}));

vi.mock("../api/client", () => ({
  authToken: api.authToken,
  backend: {
    session: api.session,
    transcript: api.transcript,
    runs: api.runs,
    runEvents: api.runEvents,
    createSession: api.createSession,
    artifacts: api.artifacts,
    cancelRun: api.cancelRun,
    sources: async () => [],
  },
}));

import type { RunRecord } from "../api/types";
import { useApp } from "./app";
import { useComposer } from "./composer";
import { useConversationModel } from "./conversationModel";
import { useFollowups } from "./followups";
import { useResearchRun } from "./researchRun";
import { useRuns } from "./runs";
import { useSession } from "./session";
import { useToasts } from "./toasts";

class FakeWebSocket {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;
  static instances: FakeWebSocket[] = [];

  readyState = FakeWebSocket.CONNECTING;
  sent: string[] = [];
  onopen: ((event: Event) => unknown) | null = null;
  onmessage: ((event: MessageEvent) => unknown) | null = null;
  onclose: ((event: CloseEvent) => unknown) | null = null;
  onerror: ((event: Event) => unknown) | null = null;

  constructor() {
    FakeWebSocket.instances.push(this);
  }

  open(): void {
    this.readyState = FakeWebSocket.OPEN;
    this.onopen?.(new Event("open"));
  }

  message(value: unknown): void {
    this.onmessage?.(new MessageEvent("message", { data: JSON.stringify(value) }));
  }

  send(value: string): void {
    this.sent.push(value);
  }

  close(): void {
    if (this.readyState === FakeWebSocket.CLOSED) return;
    this.readyState = FakeWebSocket.CLOSED;
    this.onclose?.(new CloseEvent("close"));
  }
}

function envelope(
  type: string,
  payload: Record<string, unknown>,
  sequence: number,
  runId: string | null = "run-1",
) {
  return {
    version: "2.0",
    type,
    session_id: "session-1",
    run_id: runId,
    turn_id: runId ? "turn-1" : null,
    sequence,
    timestamp: 1_700_000_000,
    payload,
  };
}

function ready(sequence = 1) {
  return envelope(
    "ready",
    {
      mode: "coding",
      demo: false,
      history: [],
      adapters: { llm: "test", search: "none", sandbox: "local", memory: "none" },
    },
    sequence,
    null,
  );
}

/** A stored task, as the server gives its row. */
function row(id: string, extra: Record<string, unknown> = {}) {
  return { id, mode: "coding", title: `Task ${id}`, requires_rebind: false, ...extra };
}

async function waitForSockets(count: number): Promise<void> {
  await vi.waitFor(() => expect(FakeWebSocket.instances).toHaveLength(count));
}

describe("session transport coordination", () => {
  beforeEach(() => {
    vi.stubGlobal("WebSocket", FakeWebSocket);
    FakeWebSocket.instances = [];
    api.session.mockReset().mockImplementation(async (id: string) => row(id));
    api.transcript.mockReset().mockImplementation(async (id: string) => ({
      ...row(id),
      history: [],
    }));
    api.runs.mockReset().mockResolvedValue([]);
    api.createSession.mockResolvedValue({ id: "new-session" });
    useSession.getState().setTransportEnabled(false);
    useSession.setState({
      mode: "coding",
      sessionId: null,
      connected: false,
      busy: false,
      stopping: false,
      approval: null,
      timeline: [],
      reconnectAttempt: 0,
      submitting: false,
    });
  });

  afterEach(() => {
    // Nothing is looked for once a test is over (findLost).
    useSession.setState({ outgoing: null });
    useSession.getState().setTransportEnabled(false);
    vi.unstubAllGlobals();
  });

  it("preserves an approval across a transient drop and clears it only after send", async () => {
    useSession.getState().connect("coding", "session-1");
    useSession.getState().setTransportEnabled(true);
    await waitForSockets(1);
    const first = FakeWebSocket.instances[0];
    first.open();
    first.message(ready());
    first.message(
      envelope(
        "run_snapshot",
        {
          state: "planning",
          snapshot: {},
        },
        1,
      ),
    );
    first.message(
      envelope(
        "approval_required",
        {
          id: "approval-1",
          kind: "write",
          summary: "Write app.ts",
          detail: "diff",
          proposed_content: "content",
        },
        2,
      ),
    );

    expect(useSession.getState().busy).toBe(true);
    expect(useSession.getState().approval?.id).toBe("approval-1");
    first.close();
    expect(useSession.getState().connected).toBe(false);
    expect(useSession.getState().busy).toBe(true);
    expect(useSession.getState().approval?.id).toBe("approval-1");

    useSession.getState().answerApproval(false);
    expect(useSession.getState().approval?.id).toBe("approval-1");

    useSession.getState().reconnectNow();
    await waitForSockets(2);
    const second = FakeWebSocket.instances[1];
    second.open();
    useSession.getState().answerApproval(false);

    expect(useSession.getState().approval).toBeNull();
    expect(JSON.parse(second.sent[second.sent.length - 1] ?? "{}")).toEqual({
      type: "approval",
      id: "approval-1",
      approved: false,
    });
  });

  it("reads an app approval's risk tags and offers, and answers with a grant or Take over", async () => {
    useSession.getState().connect("work", "session-1");
    useSession.getState().setTransportEnabled(true);
    await waitForSockets(1);
    const socket = FakeWebSocket.instances[0];
    socket.open();
    socket.message(ready());
    const approval = {
      kind: "computer_use",
      summary: "Allow Flow to look at Notepad?",
      detail: "",
      risk_tags: ["types_text"],
      target_app: "Notepad",
      preview_attachment_id: "crop1",
      source: null,
      offers: ["look_task", "act_task", "take_over"],
    };
    socket.message(envelope("approval_required", { id: "app-1", ...approval }, 1));

    expect(useSession.getState().approval).toMatchObject({
      riskTags: ["types_text"],
      targetApp: "Notepad",
      previewAttachmentId: "crop1",
      source: null,
      offers: ["look_task", "act_task", "take_over"],
    });
    useSession.getState().answerApproval(true, undefined, undefined, { grant: "act_task" });
    expect(JSON.parse(socket.sent[socket.sent.length - 1] ?? "{}")).toEqual({
      type: "approval",
      id: "app-1",
      approved: true,
      grant: "act_task",
    });

    socket.message(envelope("approval_required", { id: "app-2", ...approval }, 2));
    useSession.getState().answerApproval(false, undefined, undefined, { takeOver: true });
    expect(JSON.parse(socket.sent[socket.sent.length - 1] ?? "{}")).toEqual({
      type: "approval",
      id: "app-2",
      approved: false,
      take_over: true,
    });
  });

  it("reads the settings again once an Always allow has been stored", async () => {
    const refresh = vi.fn(async () => undefined);
    const before = useApp.getState().refresh;
    useApp.setState({ refresh });
    try {
      useSession.getState().connect("coding", "session-1");
      useSession.getState().setTransportEnabled(true);
      await waitForSockets(1);
      const socket = FakeWebSocket.instances[0];
      socket.open();
      socket.message(ready());
      const ask = (id: string, sequence: number) =>
        envelope(
          "approval_required",
          {
            id,
            kind: "command",
            summary: "Run it?",
            detail: "npm test",
            allow_prefix: "npm test",
          },
          sequence,
        );
      const done = (sequence: number) =>
        envelope(
          "tool_completed",
          { tool_call_id: `c${sequence}`, name: "run_command", ok: true, summary: "ok" },
          sequence,
        );
      socket.message(ask("once", 1));
      useSession.getState().answerApproval(true);
      socket.message(done(2));
      expect(refresh).not.toHaveBeenCalled();

      socket.message(ask("always", 3));
      useSession.getState().answerApproval(true, undefined, undefined, { alwaysAllow: true });
      // Sent, but the server may not have stored it yet.
      expect(refresh).not.toHaveBeenCalled();
      socket.message(done(4));
      socket.message(done(5));
      expect(refresh).toHaveBeenCalledTimes(1);
    } finally {
      useApp.setState({ refresh: before });
    }
  });

  it("drops a preview id that is not an attachment id", async () => {
    useSession.getState().connect("work", "session-1");
    useSession.getState().setTransportEnabled(true);
    await waitForSockets(1);
    const socket = FakeWebSocket.instances[0];
    socket.open();
    socket.message(ready());
    socket.message(
      envelope(
        "approval_required",
        {
          id: "app-3",
          kind: "computer_use",
          summary: "Click OK",
          detail: "",
          preview_attachment_id: "../../secrets",
        },
        1,
      ),
    );
    expect(useSession.getState().approval).toMatchObject({
      id: "app-3",
      previewAttachmentId: null,
      riskTags: [],
      offers: [],
    });
  });

  it("retires the previous socket and state before switching routes", async () => {
    useSession.getState().connect("coding", "session-1");
    useSession.getState().setTransportEnabled(true);
    await waitForSockets(1);
    const first = FakeWebSocket.instances[0];
    first.open();
    first.message(ready());
    useSession.setState({
      busy: true,
      timeline: [{ kind: "user", id: "old", text: "old session" }],
    });

    api.session.mockResolvedValue(row("session-2", { mode: "research" }));
    useSession.getState().connect("research", "session-2");

    expect(first.readyState).toBe(FakeWebSocket.CLOSED);
    expect(useSession.getState().mode).toBe("research");
    expect(useSession.getState().sessionId).toBe("session-2");
    expect(useSession.getState().busy).toBe(false);
    expect(useSession.getState().timeline).toEqual([]);
    await waitForSockets(2);
  });

  it("sends a new conversation's initial prompt only once across reconnects", async () => {
    useSession.getState().startConversation("coding");
    useSession.getState().setTransportEnabled(true);

    const submitted = useSession.getState().sendPrompt("Run this once");
    await waitForSockets(1);
    const first = FakeWebSocket.instances[0];
    first.open();
    first.message(ready());

    await expect(submitted).resolves.toBe(true);
    expect(first.sent.map((value) => JSON.parse(value))).toEqual([
      { type: "prompt", text: "Run this once", web_search: "ask" },
    ]);

    first.close();
    useSession.getState().reconnectNow();
    await waitForSockets(2);
    const second = FakeWebSocket.instances[1];
    second.open();
    second.message(ready(2));

    expect(second.sent).toEqual([]);
    expect(useSession.getState().timeline.filter((item) => item.kind === "user")).toHaveLength(1);
  });

  it("resolves a first prompt as unsent when its connection is retired before ready", async () => {
    // Retiring a connection mutes its callbacks by generation, and those were
    // the only paths that settled the open promise. The composer awaiting it
    // then hung forever instead of learning that the prompt never went out.
    useSession.getState().startConversation("coding");
    useSession.getState().setTransportEnabled(true);

    const submitted = useSession.getState().sendPrompt("Never delivered");
    await waitForSockets(1);
    const first = FakeWebSocket.instances[0];
    first.open();

    useSession.getState().startConversation("coding");

    await expect(submitted).resolves.toBe(false);
    expect(first.sent).toEqual([]);
    expect(useSession.getState().submitting).toBe(false);
  });

  it("connects a task that a first file created, before any message is sent", async () => {
    // It said "Connecting…" and "Restoring the history…" until the first send.
    useSession.getState().startConversation("coding");
    useSession.getState().setTransportEnabled(true);

    expect(await useSession.getState().ensureSession()).toBe("new-session");
    expect(useSession.getState().historyLoaded).toBe(true);
    await waitForSockets(1);
    const ws = FakeWebSocket.instances[0];
    ws.open();
    ws.message({ ...ready(), session_id: "new-session" });
    expect(useSession.getState().connected).toBe(true);

    await useSession.getState().sendPrompt("Read this file");
    expect(FakeWebSocket.instances).toHaveLength(1);
    expect(ws.sent.map((value) => JSON.parse(value).text)).toEqual(["Read this file"]);
  });

  it("does not approve the rest of a turn with an answer that was not sent", async () => {
    useSession.getState().connect("coding", "session-1");
    useSession.getState().setTransportEnabled(true);
    await waitForSockets(1);
    const socket = FakeWebSocket.instances[0];
    socket.open();
    socket.message(ready());
    const ask = (id: string, kind: string) =>
      envelope("approval_required", { id, kind, summary: "?", detail: "" }, 1);
    socket.message(ask("write-1", "write"));
    socket.close();

    // The dialog closed for good on the flag, and the run waited ten minutes.
    useSession.getState().approveRemainingWrites();
    useSession.getState().approveRemainingWeb();
    expect(useSession.getState()).toMatchObject({
      autoApproveWrites: false,
      autoApproveWeb: false,
      approval: { id: "write-1" },
    });

    useSession.getState().reconnectNow();
    await waitForSockets(2);
    FakeWebSocket.instances[1].open();
    useSession.getState().approveRemainingWrites();
    expect(useSession.getState()).toMatchObject({ autoApproveWrites: true, approval: null });
  });

  it("latches first-prompt submission before session creation can race", async () => {
    let resolveCreate!: (value: { id: string }) => void;
    api.createSession.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveCreate = resolve;
        }),
    );
    useSession.getState().startConversation("coding");
    useSession.getState().setTransportEnabled(true);

    const firstSubmission = useSession.getState().sendPrompt("First prompt");
    const racingSubmission = useSession.getState().sendPrompt("Racing prompt");

    expect(useSession.getState().submitting).toBe(true);
    await expect(racingSubmission).resolves.toBe(false);
    expect(api.createSession).toHaveBeenCalledTimes(1);

    resolveCreate({ id: "new-session" });
    await waitForSockets(1);
    const ws = FakeWebSocket.instances[0];
    ws.open();
    ws.message(ready());

    await expect(firstSubmission).resolves.toBe(true);
    expect(useSession.getState().submitting).toBe(false);
    expect(ws.sent.map((value) => JSON.parse(value))).toEqual([
      { type: "prompt", text: "First prompt", web_search: "ask" },
    ]);
  });

  it("opens a new conversation without asking for artifacts it cannot have yet", async () => {
    api.artifacts.mockClear();
    useSession.getState().startConversation("coding");
    useSession.getState().setTransportEnabled(true);

    const submitted = useSession.getState().sendPrompt("First prompt");
    await waitForSockets(1);
    const ws = FakeWebSocket.instances[0];
    ws.open();
    ws.message(ready());

    await expect(submitted).resolves.toBe(true);
    expect(api.createSession).toHaveBeenCalled();
    // One round trip fewer between Enter and the first token.
    expect(api.artifacts).not.toHaveBeenCalled();
  });

  it("sends the Think toggle with each prompt, over the same socket (B-121)", async () => {
    useSession.getState().connect("coding", "session-1");
    useSession.getState().setTransportEnabled(true);
    await waitForSockets(1);
    const ws = FakeWebSocket.instances[0];
    ws.open();
    ws.message(ready());
    useConversationModel.setState({ canThink: true, settings: { thinking: true } });

    await useSession.getState().sendPrompt("Think about it");
    useSession.setState({ busy: false });
    useConversationModel.setState({ settings: { thinking: false } });
    await useSession.getState().sendPrompt("Quick one");
    useSession.setState({ busy: false });
    useConversationModel.setState({ canThink: false });
    await useSession.getState().sendPrompt("A cloud model");

    expect(FakeWebSocket.instances).toHaveLength(1);
    expect(ws.sent.map((value) => JSON.parse(value))).toEqual([
      { type: "prompt", text: "Think about it", web_search: "ask", thinking: true },
      { type: "prompt", text: "Quick one", web_search: "ask", thinking: false },
      { type: "prompt", text: "A cloud model", web_search: "ask" },
    ]);
  });
});

/** A user or assistant message as `ready` and the transcript carry it. */
function stored(role: "user" | "assistant" | "tool", content: string, extra = {}) {
  return { role, content, name: null, tool_call_id: null, tool_calls: [], ...extra };
}

/** `ready` for a task that already has messages. */
function readyWith(history: unknown[], extra: Record<string, unknown> = {}) {
  const frame = ready();
  return { ...frame, payload: { ...frame.payload, history, ...extra } };
}

function shown(): string[] {
  return useSession
    .getState()
    .timeline.map((item) => ("text" in item ? `${item.kind}: ${item.text}` : item.kind));
}

function shownKinds(): string[] {
  return useSession.getState().timeline.map((item) => item.kind);
}

/** Streamed text is applied once a frame. */
async function nextFrame(): Promise<void> {
  await new Promise((resolve) => window.requestAnimationFrame(() => resolve(undefined)));
}

/** Open a task and hand back its socket, ready. */
async function openTask(id: string, history: unknown[] = []): Promise<FakeWebSocket> {
  const before = FakeWebSocket.instances.length;
  useSession.getState().connect("coding", id);
  await waitForSockets(before + 1);
  const socket = FakeWebSocket.instances[before];
  socket.open();
  socket.message({ ...readyWith(history), session_id: id });
  return socket;
}

/** What the server replays of a run that is still going. */
function runSoFar(id: string, question: string) {
  return [
    envelope("prompt_started", { text: question }, 1, "run-9"),
    envelope("run_snapshot", { state: "planning", snapshot: {} }, 2, "run-9"),
    envelope("message_delta", { delta: "Half an answer" }, 3, "run-9"),
  ].map((frame) => ({ ...frame, session_id: id }));
}

describe("moving between tasks while one works", () => {
  beforeEach(() => {
    vi.stubGlobal("WebSocket", FakeWebSocket);
    FakeWebSocket.instances = [];
    localStorage.clear();
    useFollowups.setState({ queues: {}, paused: {} });
    api.session.mockReset().mockImplementation(async (id: string) => row(id));
    api.runs.mockReset().mockResolvedValue([]);
    api.transcript.mockReset().mockImplementation(async (id: string) => ({
      ...row(id),
      history: [],
    }));
    useSession.getState().setTransportEnabled(false);
    useSession.setState({ mode: "coding", sessionId: null, timeline: [], busy: false });
    useSession.getState().setTransportEnabled(true);
  });

  afterEach(() => {
    // Nothing is looked for once a test is over (findLost).
    useSession.setState({ outgoing: null });
    useSession.getState().setTransportEnabled(false);
    vi.unstubAllGlobals();
  });

  it("shows nothing of the working task in the other one", async () => {
    const working = await openTask("a");
    for (const frame of runSoFar("a", "Long job")) working.message(frame);
    working.message(
      envelope(
        "approval_required",
        { id: "ask-1", kind: "command", summary: "Run it?", detail: "npm test" },
        4,
        "run-9",
      ),
    );
    useSession.setState({
      autoApproveWrites: true,
      rewinding: { seq: 1, text: "from the first task", attachments: [] },
    });
    expect(useSession.getState().busy).toBe(true);

    await openTask("b", [stored("user", "Another question")]);

    const state = useSession.getState();
    expect(shown()).toEqual(["user: Another question"]);
    expect(state.busy).toBe(false);
    expect(state.approval).toBeNull();
    expect(state.autoApproveWrites).toBe(false);
    expect(state.rewinding).toBeNull();
  });

  it("leaves the task on screen alone when a file's own task is created late", async () => {
    // Attaching to a new task creates it first; another one was opened meanwhile.
    let created: (value: { id: string }) => void = () => undefined;
    api.createSession.mockImplementationOnce(
      () => new Promise((resolve) => (created = resolve)) as never,
    );
    useSession.getState().startConversation("coding");
    const creating = useSession.getState().ensureSession();
    await openTask("b", [stored("user", "Another question")]);

    created({ id: "for-the-file" });

    // The file still gets its task; the window does not move to it.
    expect(await creating).toBe("for-the-file");
    expect(useSession.getState().sessionId).toBe("b");
  });

  it("comes back to a task that is still working, with what it has done so far", async () => {
    const first = await openTask("a", [stored("user", "Before"), stored("assistant", "Done.")]);
    for (const frame of runSoFar("a", "Long job")) first.message(frame);
    await openTask("b");

    const again = await openTask("a", [stored("user", "Before"), stored("assistant", "Done.")]);
    for (const frame of runSoFar("a", "Long job")) again.message(frame);
    await nextFrame();

    expect(useSession.getState().busy).toBe(true);
    expect(shown()).toEqual([
      "user: Before",
      "assistant: Done.",
      "user: Long job",
      "assistant: Half an answer",
    ]);
  });

  it("does not ask again what was already answered, but does ask what is still open", async () => {
    const socket = await openTask("a");
    for (const frame of runSoFar("a", "Long job")) socket.message(frame);
    const ask = (id: string, call: string, sequence: number) =>
      envelope(
        "approval_required",
        { id, kind: "command", summary: id, detail: "", tool_call_id: call },
        sequence,
        "run-9",
      );
    socket.message(ask("answered", "call-1", 4));
    socket.message(
      envelope(
        "tool_completed",
        { tool_call_id: "call-1", name: "run_command", ok: true, summary: "fine" },
        5,
        "run-9",
      ),
    );
    expect(useSession.getState().approval).toBeNull();

    socket.message(ask("open", "call-2", 6));
    expect(useSession.getState().approval?.id).toBe("open");
    // Answered from another window, or before this one came back.
    socket.message(envelope("approval_resolved", { id: "open" }, 7, "run-9"));
    expect(useSession.getState().approval).toBeNull();
  });

  it("keeps the question and the half answer when the connection drops", async () => {
    // The stored messages end before the run in progress. Redrawing from them
    // on reconnect took the question away, and the half of its answer that had
    // already come.
    const socket = await openTask("a", [stored("user", "Before")]);
    for (const frame of runSoFar("a", "Long job")) socket.message(frame);
    await nextFrame();
    socket.close();
    useSession.getState().reconnectNow();
    await waitForSockets(2);
    const second = FakeWebSocket.instances[1];
    second.open();
    second.message({ ...readyWith([stored("user", "Before")]), session_id: "a" });
    second.message(envelope("message_delta", { delta: ", and the rest" }, 4, "run-9"));
    await nextFrame();

    expect(shown()).toEqual([
      "user: Before",
      "user: Long job",
      "assistant: Half an answer, and the rest",
    ]);
  });

  it("does not show a first question twice when its run is replayed", async () => {
    const socket = await openTask("a");
    for (const frame of runSoFar("a", "Long job")) socket.message(frame);
    await nextFrame();
    // A check of the model failed for a moment, then passed.
    useSession.getState().setTransportEnabled(false);
    useSession.getState().setTransportEnabled(true);
    await waitForSockets(2);
    const second = FakeWebSocket.instances[1];
    second.open();
    second.message({ ...readyWith([]), session_id: "a" });
    for (const frame of runSoFar("a", "Long job")) second.message(frame);
    await nextFrame();

    expect(shown()).toEqual(["user: Long job", "assistant: Half an answer"]);
  });

  it("gives a question watched from its middle its Edit and Regenerate back", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      const socket = await openTask("a");
      for (const frame of runSoFar("a", "Long job")) socket.message(frame);
      api.transcript.mockResolvedValue({
        ...row("a"),
        history: [stored("user", "Long job", { seq: 4 }), stored("assistant", "All of it")],
      });
      socket.message(envelope("run_completed", { status: "completed" }, 5, "run-9"));
      await vi.advanceTimersByTimeAsync(1_100);

      expect(useSession.getState().timeline[0]).toMatchObject({ text: "Long job", seq: 4 });
    } finally {
      vi.useRealTimers();
    }
  });

  it("gives a question that was steered its own place, not only the last message", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      const socket = await openTask("a");
      for (const frame of runSoFar("a", "Long job")) socket.message(frame);
      socket.message(envelope("steer_accepted", { text: "in metres" }, 4, "run-9"));
      socket.message(envelope("steer_read", { count: 1 }, 5, "run-9"));
      socket.message(envelope("run_completed", { status: "completed" }, 6, "run-9"));
      socket.message(envelope("turn_persisted", { user_seq: 7 }, 7, null));
      api.transcript.mockResolvedValue({
        ...row("a"),
        history: [
          stored("user", "Long job", { seq: 4 }),
          stored("assistant", "Half"),
          stored("user", "in metres", { seq: 7 }),
          stored("assistant", "All of it"),
        ],
      });
      await vi.advanceTimersByTimeAsync(1_100);

      const asked = useSession.getState().timeline.filter((item) => item.kind === "user");
      expect(asked).toMatchObject([
        { text: "Long job", seq: 4 },
        { text: "in metres", seq: 7 },
      ]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not take the place of an earlier question in the same words", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      const first = stored("user", "Go on", { seq: 1 });
      const socket = await openTask("a", [first, stored("assistant", "Done.")]);
      for (const frame of runSoFar("a", "Go on")) socket.message(frame);
      // This one was not stored.
      api.transcript.mockResolvedValue({ ...row("a"), history: [first] });
      socket.message(envelope("run_completed", { status: "completed" }, 5, "run-9"));
      await vi.advanceTimersByTimeAsync(1_100);

      const asked = useSession.getState().timeline.filter((item) => item.kind === "user");
      expect(asked.map((item) => ("seq" in item ? item.seq : undefined))).toEqual([1, undefined]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("starts a research run's view over when it is replayed, on its own task", async () => {
    const update = (kind: string, data: Record<string, unknown>, sequence: number) =>
      envelope("research_update", { kind, ...data }, sequence, "run-9");
    const events = [
      update("run", { mode: "deep", format: "detailed", budget_s: 300 }, 4),
      update("stage", { stage: "search", label: "Searching", elapsed_s: 1 }, 5),
      update("steer", { text: "focus on ice" }, 6),
    ];
    const socket = await openTask("a");
    for (const frame of events) socket.message(frame);
    await openTask("b");
    const again = await openTask("a");
    for (const frame of events) again.message(frame);

    const { run } = useResearchRun.getState();
    expect(run.sessionId).toBe("a");
    expect(run.stages).toHaveLength(1);
    expect(run.steering).toEqual(["focus on ice"]);
  });

  describe("messages queued behind a run", () => {
    const finished = (sessionId: string, status = "completed") => ({
      id: "run-9",
      session_id: sessionId,
      status,
      started_at: 5,
    });

    async function leaveWorkingWithQueue(): Promise<void> {
      const socket = await openTask("a");
      for (const frame of runSoFar("a", "Long job")) socket.message(frame);
      useFollowups.getState().enqueue("a", "then this");
      await openTask("b");
    }

    it("go on by themselves when the task finished while another was open", async () => {
      await leaveWorkingWithQueue();
      api.runs.mockResolvedValue([finished("a")]);

      const socket = await openTask("a", [stored("user", "Long job")]);

      await vi.waitFor(() =>
        expect(socket.sent.map((frame) => JSON.parse(frame))).toEqual([
          expect.objectContaining({ type: "prompt", text: "then this" }),
        ]),
      );
      expect(useFollowups.getState().queues.a).toEqual([]);
    });

    it("wait for the run's end when it is still going", async () => {
      await leaveWorkingWithQueue();
      api.runs.mockResolvedValue([finished("a", "executing")]);

      const socket = await openTask("a");
      await vi.waitFor(() => expect(api.runs).toHaveBeenCalled());
      await Promise.resolve();

      expect(socket.sent).toEqual([]);
      expect(useFollowups.getState().paused.a).toBeFalsy();
      expect(useFollowups.getState().queues.a).toHaveLength(1);
    });

    it.each([
      ["the run failed", "failed", true],
      // A message queued days ago must not go off because its task was opened.
      ["the window did not leave it working", "completed", false],
    ])("wait for the user when %s", async (_why, status, left) => {
      if (left) await leaveWorkingWithQueue();
      else useFollowups.getState().enqueue("a", "then this");
      api.runs.mockResolvedValue([finished("a", status)]);

      const socket = await openTask("a");

      await vi.waitFor(() => expect(useFollowups.getState().paused.a).toBe(true));
      expect(socket.sent).toEqual([]);
    });
  });
});

describe("a message the server does not take", () => {
  beforeEach(() => {
    vi.stubGlobal("WebSocket", FakeWebSocket);
    FakeWebSocket.instances = [];
    localStorage.clear();
    useFollowups.setState({ queues: {}, paused: {} });
    useComposer.setState({ context: "session:a", draft: "", files: {}, setAside: null });
    api.session.mockReset().mockImplementation(async (id: string) => row(id));
    api.runs.mockReset().mockResolvedValue([]);
    useSession.getState().setTransportEnabled(false);
    useSession.setState({ mode: "coding", sessionId: null, timeline: [], busy: false });
    useSession.getState().setTransportEnabled(true);
  });

  afterEach(() => {
    // Nothing is looked for once a test is over (findLost).
    useSession.setState({ outgoing: null });
    useSession.getState().setTransportEnabled(false);
    vi.unstubAllGlobals();
  });

  const before = [
    stored("user", "First", { seq: 0 }),
    stored("assistant", "One."),
    stored("user", "Second", { seq: 2 }),
    stored("assistant", "Two."),
  ];
  const everything = ["user: First", "assistant: One.", "user: Second", "assistant: Two."];
  const refusal = (extra: Record<string, unknown> = {}) =>
    envelope(
      "error",
      {
        code: "workspace_busy",
        message: "Another session is working in this folder.",
        retryable: true,
        ...extra,
      },
      90,
      null,
    );
  const file = { id: "f1", filename: "notes.md", kind: "text", byte_size: 5 } as never;

  it("puts a message back in its task's box, with its files", async () => {
    const socket = await openTask("a", before);
    await useSession.getState().sendPrompt("Third", { attachments: [file] });
    expect(shown()).toEqual([...everything, "user: Third"]);
    // Typed since: it stays, after what comes back.
    useComposer.getState().setDraft("and one more thing");

    socket.message(refusal());

    expect(shown()).toEqual([...everything, "error"]);
    expect(useSession.getState()).toMatchObject({ busy: false, outgoing: null });
    expect(useComposer.getState().draft).toBe("Third\n\nand one more thing");
    expect(useComposer.getState().files["session:a"]).toEqual([file]);
  });

  it("puts a new task's first message back in that task's box", async () => {
    useComposer.setState({ context: "draft:coding", draft: "" });
    api.createSession.mockResolvedValueOnce({ id: "a" });
    useSession.getState().startConversation("coding");
    const sending = useSession.getState().sendPrompt("Hello");
    await waitForSockets(1);
    const socket = FakeWebSocket.instances[0];
    socket.open();
    socket.message({ ...ready(), session_id: "a" });
    expect(await sending).toBe(true);

    socket.message(refusal());

    expect(shown()).toEqual(["error"]);
    useComposer.getState().setContext("session:a");
    expect(useComposer.getState().draft).toBe("Hello");
  });

  it("restores what a refused edit had taken off the screen, and the edit itself", async () => {
    const socket = await openTask("a", before);
    useSession.getState().startEdit(0);
    await useSession.getState().sendPrompt("First, but better", { branchFrom: 0 });
    expect(shown()).toEqual(["user: First, but better"]);
    expect(useSession.getState().editing).toBeNull();

    socket.message(
      refusal({ code: "session_sync_pending", message: "Still saving.", retryable: false }),
    );

    expect(shown()).toEqual([...everything, "error"]);
    expect(useSession.getState().editing).toEqual({
      seq: 0,
      text: "First, but better",
      attachments: [],
    });
    expect(useComposer.getState().draft).toBe("");
  });

  it("restores the answer when asking again was refused, with nothing in the box", async () => {
    const socket = await openTask("a", before);
    await useSession.getState().regenerate();
    expect(shown()).toEqual(["user: First", "assistant: One.", "user: Second"]);

    socket.message(refusal());

    expect(shown()).toEqual([...everything, "error"]);
    expect(useSession.getState().editing).toBeNull();
    expect(useComposer.getState().draft).toBe("");
  });

  it("puts a queued message back at the front of the queue, waiting for the user", async () => {
    const socket = await openTask("a", before);
    useFollowups.getState().enqueue("a", "then this");
    useFollowups.getState().enqueue("a", "then that");
    await useSession.getState().sendNextQueued();
    expect(useFollowups.getState().queues.a).toHaveLength(1);

    socket.message(refusal());

    expect(useFollowups.getState().queues.a.map((item) => item.text)).toEqual([
      "then this",
      "then that",
    ]);
    expect(useFollowups.getState().paused.a).toBe(true);
    expect(useComposer.getState().draft).toBe("");
  });

  it("brings back the research that was on screen", async () => {
    api.session.mockImplementation(async (id: string) => row(id, { mode: "research" }));
    const socket = await openTask("a", before);
    useSession.setState({ mode: "research" });
    useResearchRun.getState().startRun("a");
    useResearchRun.getState().apply("run", { mode: "deep" });
    await useSession.getState().sendPrompt("Another question");
    expect(useResearchRun.getState().run.mode).toBeNull();

    socket.message(refusal({ retryable: false }));

    expect(useResearchRun.getState().run).toMatchObject({ sessionId: "a", mode: "deep" });
  });

  it("goes on with another window's run, which is what refused it", async () => {
    const socket = await openTask("a", before);
    await useSession.getState().sendPrompt("Third");
    socket.message(envelope("prompt_started", { text: "From the other window" }, 1, "run-9"));

    socket.message(refusal({ code: "session_busy", message: "Already working." }));

    expect(shown()).toEqual([...everything, "user: From the other window", "error"]);
    expect(useSession.getState().busy).toBe(true);
    expect(useComposer.getState().draft).toBe("Third");
  });

  it("leaves a message alone once its run has started", async () => {
    const socket = await openTask("a", before);
    await useSession.getState().sendPrompt("Third");
    socket.message(envelope("prompt_started", { text: "Third" }, 1, "run-9"));

    socket.message(refusal({ code: "provider_error", message: "It failed." }));

    expect(shown()).toEqual([...everything, "user: Third", "error"]);
    expect(useComposer.getState().draft).toBe("");
  });

  describe("typed while a run works", () => {
    const run = (type: string, payload: Record<string, unknown>, sequence: number) =>
      envelope(type, payload, sequence, "run-9");

    async function working(): Promise<FakeWebSocket> {
      const socket = await openTask("a", before);
      await useSession.getState().sendPrompt("Third");
      socket.message(run("prompt_started", { text: "Third" }, 1));
      return socket;
    }

    it("goes back in the box, and the run and its Stop stay", async () => {
      const socket = await working();
      const long = "அ".repeat(30_000);
      useSession.getState().steerAgent("in metres");
      useSession.getState().steerAgent(long);
      socket.message(
        run("error", { code: "prompt_too_large", message: "Too long.", retryable: false }, 2),
      );

      expect(useComposer.getState().draft).toBe(long);
      // The other one was taken, and is still to be read.
      expect(useSession.getState()).toMatchObject({ busy: true, pendingSteers: ["in metres"] });
      expect(shown()).toEqual([...everything, "user: Third", "error"]);
      useSession.getState().stop();
      expect(JSON.parse(socket.sent.at(-1) ?? "{}")).toEqual({ type: "cancel" });
    });

    it.each([
      ["workspace_busy", true],
      ["session_sync_failed", false],
    ])("comes back when it came too late and was refused (%s)", async (code, retryable) => {
      const socket = await working();
      useSession.getState().steerAgent("one thing");
      useSession.getState().steerAgent("and another");
      socket.message(run("run_completed", { status: "completed" }, 2));
      socket.message(envelope("error", { code, message: "Not now.", retryable }, 3, null));

      expect(useComposer.getState().draft).toBe("one thing\n\nand another");
      expect(useSession.getState()).toMatchObject({ busy: false, pendingSteers: [] });
    });

    it("goes back in the box when the run is stopped before it was read", async () => {
      const socket = await working();
      useSession.getState().steerAgent("in metres");
      socket.message(run("steer_accepted", { text: "in metres" }, 2));
      // From another window: that one has it back.
      socket.message(run("steer_accepted", { text: "said elsewhere" }, 3));
      expect(useSession.getState().waitingMessages).toHaveLength(2);

      socket.message(run("run_completed", { status: "cancelled", stopped: true }, 4));

      expect(useComposer.getState().draft).toBe("in metres");
      expect(useSession.getState().waitingMessages).toEqual([]);
      expect(shown().filter((line) => line.includes("in metres"))).toEqual([]);
    });

    it("goes back in the box after a look at another task as well", async () => {
      // The events are played again then, as another window's would be (B-323).
      const first = await working();
      const { sessionId } = useSession.getState();
      useSession.getState().steerAgent("in metres");
      const taken = run("steer_accepted", { text: "in metres" }, 2);
      first.message(taken);
      await openTask("b");
      expect(useSession.getState().waitingMessages).toEqual([]);
      const socket = await openTask("a", before);
      socket.message(run("prompt_started", { text: "Third" }, 1));
      socket.message(taken);
      expect(useSession.getState().waitingMessages).toMatchObject([{ own: true }]);

      socket.message(run("run_completed", { status: "cancelled", stopped: true }, 4));
      expect(useComposer.getState().draft).toBe("in metres");
      expect(useSession.getState().sessionId).toBe(sessionId);

      // Only once: the same words from another window later are not this one's.
      socket.message(run("prompt_started", { text: "Fourth" }, 5));
      socket.message(run("steer_accepted", { text: "in metres" }, 6));
      expect(useSession.getState().waitingMessages).toMatchObject([{ own: false }]);
    });

    it("is stopped another way while the connection is down (B-330)", async () => {
      const socket = await working();
      socket.readyState = FakeWebSocket.CLOSED;
      const sent = socket.sent.length;
      const known = { id: "run-9", session_id: "a", status: "running" } as RunRecord;
      api.cancelRun.mockResolvedValue({ accepted: true, status: "cancelled", run_id: "run-9" });

      // Nothing is known of the run yet: the button says so instead of nothing.
      useSession.getState().stop();
      await vi.waitFor(() =>
        expect(useToasts.getState().toasts.at(-1)?.title).toBe("Not stopped yet"),
      );
      expect(useSession.getState()).toMatchObject({ busy: true, stopping: false });

      useRuns.setState({ runs: [{ ...known, session_id: "b" }, known] });
      useSession.getState().stop();
      await vi.waitFor(() => expect(useSession.getState().stopping).toBe(true));
      expect(api.cancelRun).toHaveBeenCalledExactlyOnceWith("run-9");
      expect(socket.sent).toHaveLength(sent);
      useRuns.setState({ runs: [] });
      useToasts.setState({ toasts: [] });
    });

    it("is not put back once it was read", async () => {
      const socket = await working();
      useSession.getState().steerAgent("in metres");
      socket.message(run("steer_accepted", { text: "in metres" }, 2));
      socket.message(run("steer_read", { count: 1 }, 3));
      socket.message(run("run_completed", { status: "cancelled", stopped: true }, 4));

      expect(useComposer.getState().draft).toBe("");
      expect(shown()).toContain("user: in metres");
    });

    it("is shown once when another window's run read it", async () => {
      const socket = await openTask("a", before);
      await useSession.getState().sendPrompt("Third");
      socket.message(run("prompt_started", { text: "From the other window" }, 1));
      socket.message(run("steer_accepted", { text: "Third" }, 2));
      expect(shown()).toEqual([...everything, "user: From the other window"]);
      socket.message(run("steer_read", { count: 1 }, 3));

      expect(shown()).toEqual([...everything, "user: From the other window", "user: Third"]);
      expect(useSession.getState().outgoing).toBeNull();
    });
  });

  describe("sent to research that is already writing", () => {
    const late = (sequence: number) =>
      envelope(
        "error",
        { code: "research_not_running", message: "Already writing.", fatal: false },
        sequence,
        "run-9",
      );
    const queued = () => (useFollowups.getState().queues.a ?? []).map((item) => item.text);

    async function researching(): Promise<FakeWebSocket> {
      api.session.mockImplementation(async (id: string) => row(id, { mode: "research" }));
      const socket = await openTask("a");
      for (const frame of runSoFar("a", "Why?")) socket.message(frame);
      return socket;
    }

    it("runs next instead of being lost", async () => {
      const socket = await researching();
      useSession.getState().steerResearch("focus on ice");
      socket.message(late(4));

      expect(queued()).toEqual(["focus on ice"]);
      expect(shownKinds()).not.toContain("error");
    });

    it("tells a refused direction from a refused Write now", async () => {
      const socket = await researching();
      useSession.getState().steerResearch("focus on  ice");
      useSession.getState().writeNowResearch();
      // Write now came too late; the direction before it was taken.
      socket.message(late(4));
      socket.message(
        envelope("research_update", { kind: "steer", text: "focus on ice" }, 5, "run-9"),
      );
      expect(queued()).toEqual([]);
      expect(shownKinds()).toContain("error");

      useSession.getState().steerResearch("and on snow");
      socket.message(late(6));
      expect(queued()).toEqual(["and on snow"]);
    });

    it("goes back in the box when the queue is full", async () => {
      const socket = await researching();
      for (let index = 0; index < 10; index += 1) {
        useFollowups.getState().enqueue("a", `next ${index}`);
      }
      useSession.getState().steerResearch("focus on ice");
      socket.message(late(4));

      expect(useComposer.getState().draft).toBe("focus on ice");
      expect(shownKinds()).toContain("error");
    });
  });
});

describe("a connection lost between Send and the server's first word", () => {
  const before = [
    stored("user", "First", { seq: 0, run_id: "run-1" }),
    stored("assistant", "One."),
  ];
  const everything = ["user: First", "assistant: One."];
  const S = () => useSession.getState();
  const box = () => useComposer.getState().draft;
  const sockets = () => FakeWebSocket.instances;
  /** Every prompt that went out, over whichever connection. */
  const prompts = () =>
    sockets().flatMap((socket) =>
      socket.sent.map((frame) => JSON.parse(frame)).filter((frame) => frame.type === "prompt"),
    );
  const later = (ms: number) => vi.advanceTimersByTimeAsync(ms);
  const runRow = (id: string, status: string) => ({
    id,
    session_id: "a",
    status,
    started_at: Date.now() / 1000,
    error_code: null,
  });
  const began = (text: string) => [{ type: "prompt_started", frame: { payload: { text } } }];

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    vi.stubGlobal("WebSocket", FakeWebSocket);
    FakeWebSocket.instances = [];
    localStorage.clear();
    useFollowups.setState({ queues: {}, paused: {} });
    useToasts.setState({ toasts: [] });
    useComposer.setState({ context: "session:a", draft: "", files: {}, setAside: null });
    api.session.mockReset().mockImplementation(async (id: string) => row(id));
    api.runs.mockReset().mockResolvedValue([]);
    api.runEvents.mockReset().mockResolvedValue([]);
    api.transcript.mockReset().mockResolvedValue({ ...row("a"), history: before });
    S().setTransportEnabled(false);
    useSession.setState({ mode: "coding", sessionId: null, timeline: [], busy: false });
    useSession.setState({ outgoing: null });
    S().setTransportEnabled(true);
  });

  afterEach(() => {
    useSession.setState({ outgoing: null, busy: false });
    S().setTransportEnabled(false);
    vi.clearAllTimers();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  /** The connection drops, and the window is connected again. */
  async function drop(history: unknown[] = before): Promise<FakeWebSocket> {
    const count = sockets().length;
    sockets()[count - 1].close();
    S().reconnectNow();
    await waitForSockets(count + 1);
    return connect(count, history);
  }

  function connect(index: number, history: unknown[]): FakeWebSocket {
    const socket = sockets()[index];
    socket.open();
    socket.message({ ...readyWith(history), session_id: "a" });
    return socket;
  }

  it("puts a message that never arrived back in the box, and ends the wait", async () => {
    await openTask("a", before);
    await S().sendPrompt("Second");
    await drop();
    // Until it is known, it stays where it was sent.
    expect(shown()).toEqual([...everything, "user: Second"]);
    expect(S().busy).toBe(true);

    await later(5_000);

    expect(shown()).toEqual([...everything, "error"]);
    expect(S()).toMatchObject({ busy: false, stopping: false, outgoing: null });
    expect(box()).toBe("Second");
    expect(prompts()).toHaveLength(1);
  });

  it("puts an edit back as the edit it was, over what it had replaced", async () => {
    await openTask("a", before);
    S().startEdit(0);
    await S().sendPrompt("First, but better", { branchFrom: 0 });
    await drop();
    await later(5_000);

    expect(shown()).toEqual([...everything, "error"]);
    expect(S().editing).toMatchObject({ seq: 0, text: "First, but better" });
    expect(S().busy).toBe(false);
  });

  it("leaves a run that did start alone, however slow it is", async () => {
    await openTask("a", before);
    await S().sendPrompt("Second");
    api.runs.mockResolvedValue([runRow("run-9", "planning")]);
    const socket = await drop();
    socket.message(envelope("prompt_started", { text: "Second" }, 1, "run-9"));
    await later(60_000);

    expect(sockets()).toHaveLength(2);
    expect(S().busy).toBe(true);
    expect(box()).toBe("");
    socket.message(envelope("message_delta", { delta: "Two." }, 2, "run-9"));
    socket.message(envelope("run_completed", { status: "completed" }, 3, "run-9"));
    expect(shown()).toEqual([...everything, "user: Second", "assistant: Two."]);
    expect(S().busy).toBe(false);
  });

  it("shows what was answered while the connection was lost", async () => {
    await openTask("a", before);
    await S().sendPrompt("Second");
    const history = [
      ...before,
      stored("user", "Second", { seq: 2, run_id: "run-9" }),
      stored("assistant", "Two."),
    ];
    api.runs.mockResolvedValue([runRow("run-9", "completed")]);
    api.transcript.mockResolvedValue({ ...row("a"), history });
    await drop(history);
    await later(2_100);
    await waitForSockets(3);
    connect(2, history);

    expect(shown()).toEqual([...everything, "user: Second", "assistant: Two."]);
    expect(S().busy).toBe(false);
    expect(box()).toBe("");
    expect(prompts()).toHaveLength(1);
  });

  it("follows a run that began only after the window was back", async () => {
    await openTask("a", before);
    await S().sendPrompt("Second");
    await drop();
    // The first look finds nothing: its files were still being read.
    await later(2_100);
    expect(S().busy).toBe(true);
    api.runs.mockResolvedValue([runRow("run-9", "planning")]);
    api.runEvents.mockResolvedValue(began("Second"));
    await later(2_100);
    await waitForSockets(3);
    const socket = connect(2, before);
    socket.message(envelope("prompt_started", { text: "Second" }, 1, "run-9"));

    expect(shown()).toEqual([...everything, "user: Second"]);
    expect(S().busy).toBe(true);
    await later(10_000);
    expect(box()).toBe("");
    expect(prompts()).toHaveLength(1);
  });

  it("starts looking again when the connection is lost once more", async () => {
    await openTask("a", before);
    await S().sendPrompt("Second");
    await drop();
    await later(1_000);
    sockets()[1].close();
    await later(3_000);
    // Not connected: nothing is decided, and nothing is asked in vain.
    expect(S().busy).toBe(true);
    expect(box()).toBe("");
    const last = sockets().length - 1;
    connect(last, before);
    await later(5_000);

    expect(S().busy).toBe(false);
    expect(box()).toBe("Second");
    expect(shown()).toEqual([...everything, "error"]);
    expect(prompts()).toHaveLength(1);
  });

  it("does not take the end of the run before for its own", async () => {
    // With history off its end is told again to every window that comes back.
    await openTask("a", before);
    await S().sendPrompt("Second");
    const socket = await drop();
    socket.message(envelope("run_completed", { status: "completed" }, 9, "run-8"));
    expect(S().busy).toBe(true);
    await later(5_000);

    expect(box()).toBe("Second");
    expect(S().busy).toBe(false);
  });

  it("is not mistaken for an earlier message in the same words", async () => {
    await openTask("a", before);
    api.runs.mockResolvedValue([{ ...runRow("run-1", "completed"), started_at: 5 }]);
    await S().sendPrompt("First");
    await drop();
    await later(5_000);

    expect(box()).toBe("First");
  });

  it("comes back while the run of a message typed since goes on", async () => {
    await openTask("a", before);
    await S().sendPrompt("Second");
    const socket = await drop();
    S().steerAgent("Hello?");
    api.runs.mockResolvedValue([runRow("run-9", "planning")]);
    api.runEvents.mockResolvedValue(began("Hello?"));
    socket.message(envelope("prompt_started", { text: "Hello?" }, 1, "run-9"));
    await later(5_000);

    expect(box()).toBe("Second");
    expect(shown()).toEqual([...everything, "user: Hello?", "error"]);
    expect(S().busy).toBe(true);
  });

  it("comes back also when another message was sent before that was known", async () => {
    await openTask("a", before);
    await S().sendPrompt("Second");
    const socket = await drop();
    S().steerAgent("Hello?");
    api.runs.mockResolvedValue([runRow("run-9", "completed")]);
    api.runEvents.mockResolvedValue(began("Hello?"));
    socket.message(envelope("prompt_started", { text: "Hello?" }, 1, "run-9"));
    socket.message(envelope("run_completed", { status: "completed" }, 2, "run-9"));
    expect(S().busy).toBe(false);
    await S().sendPrompt("Third");
    socket.message(envelope("prompt_started", { text: "Third" }, 1, "run-10"));
    await later(5_000);

    expect(box()).toBe("Second");
    expect(shown()).toEqual([...everything, "user: Hello?", "user: Third"]);
    // Not counted: an earlier test's search, on the real clock, may end here.
    expect(useToasts.getState().toasts).toContainEqual(
      expect.objectContaining({ title: "A message was not sent" }),
    );
    expect(S().busy).toBe(true);
  });

  it("says so when it was answered and nothing of it is kept", async () => {
    await openTask("a", before);
    await S().sendPrompt("Second");
    api.runs.mockResolvedValue([runRow("run-9", "completed")]);
    await drop();
    await later(5_000);

    expect(shown()).toEqual([...everything, "user: Second", "error"]);
    expect(S().busy).toBe(false);
    expect(box()).toBe("");
  });

  it.each([
    ["before the handshake", false],
    ["after it", true],
  ])("does not wait for a connection that will not come back (%s)", async (_when, handshake) => {
    await openTask("a", before);
    await S().sendPrompt("Second");
    sockets()[0].close();
    S().reconnectNow();
    await waitForSockets(2);
    if (handshake) connect(1, before);
    else sockets()[1].open();
    sockets()[1].message(
      envelope("error", { code: "session_start_failed", message: "No model." }, 1, null),
    );
    sockets()[1].close();
    expect(S().connectionHalted).toBe(true);
    await later(5_000);

    expect(S().busy).toBe(false);
    expect(box()).toBe("Second");
  });

  it("gives a new task's first message back when the task cannot start after all", async () => {
    // The handshake came, the message went, and the start failed behind it.
    api.createSession.mockResolvedValueOnce({ id: "a" });
    api.transcript.mockResolvedValue({ ...row("a"), history: [] });
    S().startConversation("coding");
    const sending = S().sendPrompt("Hello");
    await waitForSockets(1);
    const socket = connect(0, []);
    expect(await sending).toBe(true);
    socket.message(
      envelope("error", { code: "session_start_failed", message: "No folder." }, 2, null),
    );
    socket.close();
    expect(S().connectionHalted).toBe(true);
    await later(60_000);

    // One connection, one reason, and the text in the box.
    expect(sockets()).toHaveLength(1);
    expect(S().busy).toBe(false);
    expect(box()).toBe("Hello");
    expect(shown()).toEqual(["error", "error"]);
  });

  it("keeps the message of a task that was left before the answer came", async () => {
    await openTask("a", before);
    await S().sendPrompt("Second");
    await openTask("b");
    useComposer.setState({ context: "session:b", draft: "for b" });
    await later(5_000);

    expect(box()).toBe("for b");
    expect(shown()).toEqual([]);
    expect(useToasts.getState().toasts).toMatchObject([{ title: "A message was not sent" }]);
    useComposer.getState().setContext("session:a");
    expect(box()).toBe("Second");
  });

  it("says nothing of a message that a task left behind did take", async () => {
    await openTask("a", before);
    await S().sendPrompt("Second");
    api.runs.mockResolvedValue([runRow("run-9", "planning")]);
    api.runEvents.mockResolvedValue(began("Second"));
    await openTask("b");
    await later(30_000);

    expect(useToasts.getState().toasts).toEqual([]);
    useComposer.getState().setContext("session:a");
    expect(box()).toBe("");
    expect(sockets()).toHaveLength(2);
  });

  it("ends the wait for research that never heard it should go on", async () => {
    await openTask("a", before);
    S().resumeResearch("run-1");
    await drop();
    expect(S().busy).toBe(true);
    await later(5_000);
    expect(S().busy).toBe(false);
  });

  it("keeps waiting for a run that is going on", async () => {
    await openTask("a", before);
    S().resumeResearch("run-1");
    api.runs.mockResolvedValue([runRow("run-9", "executing")]);
    await drop();
    await later(30_000);
    expect(S().busy).toBe(true);
  });
});

describe("a saved task without a connection", () => {
  const history = [
    stored("user", "What did we decide?", { seq: 0 }),
    stored("assistant", "To ship on Friday."),
  ];

  beforeEach(() => {
    vi.stubGlobal("WebSocket", FakeWebSocket);
    FakeWebSocket.instances = [];
    api.session.mockReset().mockImplementation(async (id: string) => row(id));
    api.transcript.mockReset().mockResolvedValue({ ...row("a", { mode: "chat" }), history });
    useSession.getState().setTransportEnabled(false);
    useSession.setState({ mode: "work", sessionId: null, timeline: [] });
  });

  afterEach(() => {
    // Nothing is looked for once a test is over (findLost).
    useSession.setState({ outgoing: null });
    useSession.getState().setTransportEnabled(false);
    vi.unstubAllGlobals();
  });

  it("can be read while no model is ready", async () => {
    useSession.getState().connect("work", "a");

    await vi.waitFor(() => expect(useSession.getState().historyLoaded).toBe(true));
    expect(shown()).toEqual(["user: What did we decide?", "assistant: To ship on Friday."]);
    expect(useSession.getState()).toMatchObject({ connected: false, sessionTitle: "Task a" });
    expect(FakeWebSocket.instances).toHaveLength(0);
  });

  it("can be read when its own model was removed", async () => {
    api.session.mockResolvedValue(row("a", { requires_rebind: true }));
    useSession.getState().setTransportEnabled(true);
    useSession.getState().connect("work", "a");

    await vi.waitFor(() => expect(useSession.getState().historyLoaded).toBe(true));
    expect(shown()).toHaveLength(2);
    expect(FakeWebSocket.instances).toHaveLength(0);
  });

  it("gives way to the connection when a model is ready after all", async () => {
    // Opening a task and learning that a model is ready are two steps of one render.
    useSession.getState().connect("work", "a");
    useSession.getState().setTransportEnabled(true);
    await waitForSockets(1);

    expect(api.transcript).not.toHaveBeenCalled();
  });

  it("does not blank another task that was opened meanwhile", async () => {
    let answer: (value: unknown) => void = () => undefined;
    api.transcript.mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
    useSession.getState().connect("work", "a");
    await vi.waitFor(() => expect(api.transcript).toHaveBeenCalledTimes(1));
    api.transcript.mockResolvedValue({ ...row("b"), history: [stored("user", "Task b")] });
    useSession.getState().connect("work", "b");
    await vi.waitFor(() => expect(shown()).toEqual(["user: Task b"]));
    answer({ ...row("a"), history });
    await Promise.resolve();

    expect(shown()).toEqual(["user: Task b"]);
  });

  it("marks a step that failed as failed", async () => {
    const calls = [
      { id: "c1", name: "read_file", arguments: "{}" },
      { id: "c2", name: "read_file", arguments: "{}" },
      { id: "c3", name: "write_file", arguments: "{}" },
    ];
    api.transcript.mockResolvedValue({
      ...row("a"),
      history: [
        stored("assistant", "", { tool_calls: calls }),
        stored("tool", "ERROR: no such file", { tool_call_id: "c1" }),
        stored("tool", "1: hello", { tool_call_id: "c2" }),
        // The server's own word for it, where the text does not say.
        stored("tool", "Rejected by you.", { tool_call_id: "c3", ok: false }),
      ],
    });
    useSession.getState().connect("work", "a");
    await vi.waitFor(() => expect(useSession.getState().timeline).toHaveLength(3));

    expect(useSession.getState().timeline).toMatchObject([
      { status: "error" },
      { status: "ok" },
      { status: "error" },
    ]);
  });
});

describe("a task that could not be opened", () => {
  beforeEach(() => {
    vi.stubGlobal("WebSocket", FakeWebSocket);
    FakeWebSocket.instances = [];
    api.session.mockReset().mockImplementation(async (id: string) => row(id));
    useSession.getState().setTransportEnabled(false);
    useSession.setState({ mode: "coding", sessionId: null, timeline: [] });
    useSession.getState().setTransportEnabled(true);
  });

  afterEach(() => {
    // Nothing is looked for once a test is over (findLost).
    useSession.setState({ outgoing: null });
    useSession.getState().setTransportEnabled(false);
    vi.unstubAllGlobals();
  });

  it("shows what is saved when the server's handshake cannot be read", async () => {
    // It used to wait for a better one for ever, saying "Restoring the history".
    api.transcript.mockReset().mockResolvedValue({
      ...row("a"),
      history: [
        {
          role: "user",
          content: "Task a",
          name: null,
          tool_call_id: null,
          tool_calls: [],
        },
      ],
    });
    const opened = useSession.getState().connect("coding", "a");
    await waitForSockets(1);
    FakeWebSocket.instances[0].open();
    FakeWebSocket.instances[0].message(envelope("ready", { mode: "coding" }, 1, null));

    await vi.waitFor(() => expect(shownKinds()).toEqual(["user", "error"]));
    expect(useSession.getState()).toMatchObject({ connectionHalted: true, historyLoaded: true });
    await opened;
    expect(FakeWebSocket.instances).toHaveLength(1);
  });

  it("says so, and Retry opens it", async () => {
    // The lookup failed before there was a socket, so Retry had nothing to
    // retry, under a banner saying it was still connecting.
    api.session.mockRejectedValueOnce(new Error("The database is busy."));
    useSession.getState().connect("coding", "a");
    await vi.waitFor(() => expect(shownKinds()).toEqual(["error"]));
    expect(useSession.getState().connectionHalted).toBe(true);

    useSession.getState().reconnectNow();
    await waitForSockets(1);
    const socket = FakeWebSocket.instances[0];
    socket.open();
    socket.message({ ...readyWith([stored("user", "Hello")]), session_id: "a" });

    expect(shown()).toEqual(["user: Hello"]);
    expect(useSession.getState()).toMatchObject({ connected: true, connectionHalted: false });
  });

  it("offers to resume its cut-off research, and leaves the run on screen", async () => {
    useResearchRun.getState().startRun("a");
    useResearchRun.getState().apply("run", { mode: "deep" });
    useSession.getState().connect("coding", "a");
    await waitForSockets(1);
    FakeWebSocket.instances[0].open();
    const resumable = { run_id: "r1", stage: "search", question: "Why?", updated_at: 1 };
    FakeWebSocket.instances[0].message({
      ...readyWith([], {
        research: {
          basis: "model_knowledge",
          web_search_available: false,
          search_profile_id: null,
          warning: null,
          resumable,
        },
      }),
      session_id: "a",
    });

    expect(useResearchRun.getState().resumable).toEqual({ ...resumable, sessionId: "a" });
    // Turning research on again says so too: the chat must not change for it.
    expect(useResearchRun.getState().run.mode).toBe("deep");
  });
});

describe("the approval mode picked before the first message", () => {
  beforeEach(() => {
    vi.stubGlobal("WebSocket", FakeWebSocket);
    FakeWebSocket.instances = [];
    api.createSession.mockReset().mockResolvedValue({ id: "new-session" });
    useSession.getState().setTransportEnabled(false);
    useConversationModel.setState({ pendingPermission: "strict" });
  });

  afterEach(() => {
    useConversationModel.setState({ pendingPermission: null });
    useSession.getState().setTransportEnabled(false);
    vi.unstubAllGlobals();
  });

  it.each([
    ["coding" as const, { permission_mode: "strict" }],
    // Work has no such choice; one left from a Code draft must not go along.
    ["work" as const, {}],
  ])("goes with a new %s item: %o", async (mode, sent) => {
    useSession.getState().startConversation(mode);
    useSession.getState().setTransportEnabled(true);

    await useSession.getState().ensureSession();

    const [body] = api.createSession.mock.calls[0] as unknown as [Record<string, unknown>];
    expect(body.permission_mode).toBe("permission_mode" in sent ? sent.permission_mode : undefined);
  });
});
