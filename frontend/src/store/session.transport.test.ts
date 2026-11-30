import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  authToken: vi.fn(async () => null as string | null),
  sessions: vi.fn(async () => [
    {
      id: "session-1",
      mode: "coding",
      requires_rebind: false,
    },
  ]),
  createSession: vi.fn(async () => ({ id: "new-session" })),
  artifacts: vi.fn(async () => []),
}));

vi.mock("../api/client", () => ({
  authToken: api.authToken,
  backend: {
    sessions: api.sessions,
    createSession: api.createSession,
    artifacts: api.artifacts,
  },
}));

import { useConversationModel } from "./conversationModel";
import { useSession } from "./session";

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

async function waitForSockets(count: number): Promise<void> {
  await vi.waitFor(() => expect(FakeWebSocket.instances).toHaveLength(count));
}

describe("session transport coordination", () => {
  beforeEach(() => {
    vi.stubGlobal("WebSocket", FakeWebSocket);
    FakeWebSocket.instances = [];
    api.sessions.mockResolvedValue([
      {
        id: "session-1",
        mode: "coding",
        requires_rebind: false,
      },
    ]);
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

    api.sessions.mockResolvedValue([
      {
        id: "session-2",
        mode: "research",
        requires_rebind: false,
      },
    ]);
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
