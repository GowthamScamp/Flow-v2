import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * How the agent may act is fixed when a task connects. Changing it closes that
 * connection, saves, and connects again: nothing may run under the old rules,
 * and the chat stays where it is (2026-12-25).
 */

const api = vi.hoisted(() => ({
  session: vi.fn(),
  transcript: vi.fn(),
  runs: vi.fn(),
  artifacts: vi.fn(async () => []),
  sources: vi.fn(async (): Promise<unknown[]> => []),
  createSession: vi.fn(),
  updateSession: vi.fn(),
  runEvents: vi.fn<(id: string, after?: number) => Promise<unknown[]>>(async () => []),
}));

vi.mock("../api/client", () => ({
  authToken: async () => null,
  backend: api,
}));

import type { Bootstrap } from "../api/types";
import { reportForAnswer } from "../components/research/ResearchReportCard";
import { useApp } from "./app";
import { useComposer } from "./composer";
import { useFollowups } from "./followups";
import { useResearchRun } from "./researchRun";
import { isResearchTurn, researchQuestion, researchViews, useSession } from "./session";
import { useTaskLists } from "./taskLists";
import { useToasts } from "./toasts";

class FakeWebSocket {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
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

  /** The handshake, for the task it was opened for. */
  ready(
    session: string,
    history: unknown[] = HISTORY,
    mode = "coding",
    research: Record<string, unknown> = {},
  ): void {
    this.readyState = FakeWebSocket.OPEN;
    this.onopen?.(new Event("open"));
    this.message({
      version: "2.0",
      type: "ready",
      session_id: session,
      run_id: null,
      turn_id: null,
      sequence: 1,
      timestamp: 1,
      payload: {
        mode,
        demo: false,
        history,
        adapters: { llm: "test", search: "none", sandbox: "local", memory: "none" },
        research: {
          basis: "model_knowledge",
          web_search_available: false,
          search_profile_id: null,
          warning: null,
          ...research,
        },
      },
    });
  }

  /** The prompts sent over this connection, as the server gets them. */
  promptFrames(): { type: string; text: string; research?: unknown; attachments?: string[] }[] {
    return this.sent
      .map((frame) => JSON.parse(frame) as { type: string; text: string })
      .filter((frame) => frame.type === "prompt");
  }

  prompts(): string[] {
    return this.promptFrames().map((frame) => frame.text);
  }

  /** An event of a run, as the server sends it. */
  event(type: string, payload: Record<string, unknown>, sequence: number, run = "r2"): void {
    this.message({
      version: "2.0",
      type,
      session_id: "a",
      run_id: run,
      turn_id: "t",
      sequence,
      timestamp: 1,
      payload,
    });
  }
}

const message = (role: string, content: string, extra = {}) => ({
  role,
  content,
  name: null,
  tool_call_id: null,
  tool_calls: [],
  ...extra,
});
const HISTORY = [message("user", "First", { seq: 0, run_id: "r1" }), message("assistant", "One.")];

/** Settings, Privacy: "Keep task and session history" is off. */
const PRIVATE = {
  settings: { privacy: { retain_history: false }, research: { web_search: "ask" } },
} as unknown as Bootstrap;

const S = () => useSession.getState();
const sockets = () => FakeWebSocket.instances;
const everyPrompt = () => sockets().flatMap((socket) => socket.prompts());
const settle = () => vi.advanceTimersByTimeAsync(0);

/** A save that ends when the test says so. */
function save() {
  let resolve: (value: string) => void = () => undefined;
  let reject: (cause: Error) => void = () => undefined;
  const run = vi.fn(
    () =>
      new Promise<string>((yes, no) => {
        resolve = yes;
        reject = no;
      }),
  );
  return { run, done: (value: string) => resolve(value), fail: () => reject(new Error("busy")) };
}

async function open(id: string): Promise<FakeWebSocket> {
  const count = sockets().length;
  S().connect("coding", id);
  await vi.waitFor(() => expect(sockets()).toHaveLength(count + 1));
  sockets()[count].ready(id);
  return sockets()[count];
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  vi.stubGlobal("WebSocket", FakeWebSocket);
  FakeWebSocket.instances = [];
  localStorage.clear();
  api.session.mockReset().mockImplementation(async (id: string) => ({
    id,
    mode: "coding",
    title: id,
    requires_rebind: false,
  }));
  api.transcript.mockReset().mockResolvedValue({ id: "a", mode: "coding", history: HISTORY });
  api.runs.mockReset().mockResolvedValue([]);
  useComposer.setState({ context: "session:a", draft: "", files: {}, setAside: null });
  useSession.setState({ sessionId: null, timeline: [], busy: false, outgoing: null });
  S().setTransportEnabled(true);
});

afterEach(() => {
  useSession.setState({ outgoing: null, busy: false });
  useApp.setState({ bootstrap: null });
  S().setTransportEnabled(false);
  vi.clearAllTimers();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("changing how the agent may act", () => {
  it("connects again without touching the chat", async () => {
    const old = await open("a");
    const chat = S().timeline;
    const mode = save();

    const changing = S().reopenWith(mode.run);

    // The old connection is gone before anything is saved.
    expect(old.readyState).toBe(FakeWebSocket.CLOSED);
    await settle();
    expect(mode.run).toHaveBeenCalledTimes(1);
    expect(sockets()).toHaveLength(1);
    mode.done("saved");
    await settle();
    expect(sockets()).toHaveLength(2);
    expect(S().connected).toBe(true);
    sockets()[1].ready("a");

    await expect(changing).resolves.toBe("saved");
    // The very same rows: nothing was redrawn, so nothing jumped.
    expect(S().timeline).toBe(chat);
    expect(S()).toMatchObject({ connected: true, sessionId: "a", busy: false });
  });

  it("holds a message sent meanwhile for the connection with the new rules", async () => {
    const old = await open("a");
    const mode = save();
    const changing = S().reopenWith(mode.run);
    const sending = S().sendPrompt("Delete the folder");

    await settle();
    // Neither over the old connection nor over a new one opened too early, which
    // the server would open with the rules still stored.
    expect(sockets()).toHaveLength(1);
    expect(S()).toMatchObject({ submitting: true, busy: false });

    mode.done("saved");
    await settle();
    expect(everyPrompt()).toEqual([]);
    sockets()[1].ready("a");
    await changing;

    await expect(sending).resolves.toBe(true);
    expect(old.prompts()).toEqual([]);
    expect(sockets()[1].prompts()).toEqual(["Delete the folder"]);
    expect(sockets()).toHaveLength(2);
    expect(S()).toMatchObject({ submitting: false, busy: true });
  });

  it("sends nothing, and is as it was, when the change could not be saved", async () => {
    await open("a");
    const mode = save();
    const changing = S().reopenWith(mode.run);
    const refused = expect(changing).rejects.toThrow("busy");
    const sending = S().sendPrompt("Delete the folder");

    await settle();
    mode.fail();
    await settle();
    sockets()[1].ready("a");

    await refused;
    // False keeps the text in the box, for the user to send or not.
    await expect(sending).resolves.toBe(false);
    expect(everyPrompt()).toEqual([]);
    expect(S()).toMatchObject({ connected: true, submitting: false, busy: false });
  });

  it("ends on the last of two quick changes, saved in the order they were chosen", async () => {
    await open("a");
    const first = save();
    const second = save();
    const one = S().reopenWith(first.run);
    const two = S().reopenWith(second.run);
    const sending = S().sendPrompt("Go");

    await settle();
    expect(second.run).not.toHaveBeenCalled();
    first.done("plan");
    await settle();
    expect(second.run).toHaveBeenCalledTimes(1);
    // Not connected for the first: a message would have run under it.
    expect(sockets()).toHaveLength(1);
    second.done("ask");
    await settle();
    sockets()[1].ready("a");

    await expect(one).resolves.toBe("plan");
    await expect(two).resolves.toBe("ask");
    await expect(sending).resolves.toBe(true);
    expect(sockets()).toHaveLength(2);
    expect(sockets()[1].prompts()).toEqual(["Go"]);
  });

  it("drops what was allowed for the rest of a turn", async () => {
    await open("a");
    useSession.setState({ autoApproveWrites: true, autoApproveWeb: true });
    const mode = save();
    const changing = S().reopenWith(mode.run);

    expect(S()).toMatchObject({ autoApproveWrites: false, autoApproveWeb: false });
    await settle();
    mode.done("saved");
    await settle();
    sockets()[1].ready("a");
    await changing;
  });

  it("says that it is connecting only when that takes a while", async () => {
    await open("a");
    const mode = save();
    void S().reopenWith(mode.run);
    await settle();
    mode.done("saved");
    await vi.advanceTimersByTimeAsync(1_000);
    expect(S().connected).toBe(true);

    await vi.advanceTimersByTimeAsync(1_000);
    expect(S().connected).toBe(false);

    sockets()[1].ready("a");
    expect(S().connected).toBe(true);
  });

  it("lets go of the box when a message was still connecting", async () => {
    // Sent while the connection was away; then another mode is chosen.
    await open("a");
    useSession.setState({ connected: false });
    const sending = S().sendPrompt("Still on its way");
    await settle();
    expect(S().submitting).toBe(true);

    const change = save();
    const changing = S().reopenWith(change.run);
    await settle();
    expect(await sending).toBe(false);
    expect(S().submitting).toBe(false);

    change.done("saved");
    await settle();
    sockets().at(-1)?.ready("a");
    await changing;
    expect(await S().sendPrompt("Again")).toBe(true);
    expect(everyPrompt()).toEqual(["Again"]);
  });

  it("says when the agent no longer knows what is above: with history off", async () => {
    await open("a");
    useToasts.setState({ toasts: [] });
    useApp.setState({
      bootstrap: PRIVATE,
    });
    const change = save();
    const changing = S().reopenWith(change.run);
    await settle();
    change.done("saved");
    await settle();
    sockets().at(-1)?.ready("a", []);
    await changing;

    expect(S().timeline).not.toHaveLength(0);
    expect(S().forgotAbove).toBe(true);
    expect(useToasts.getState().toasts).toMatchObject([{ title: "The agent starts afresh here" }]);
  });

  it("leaves another task alone that was opened meanwhile", async () => {
    await open("a");
    const mode = save();
    const changing = S().reopenWith(mode.run);
    const waiting = S().sendPrompt("For a");
    const other = await open("b");

    // It does not wait for the first one's change.
    await expect(S().sendPrompt("For b")).resolves.toBe(true);
    mode.done("saved");
    await expect(changing).resolves.toBe("saved");

    await expect(waiting).resolves.toBe(false);
    expect(other.readyState).toBe(FakeWebSocket.OPEN);
    expect(sockets()).toHaveLength(2);
    expect(everyPrompt()).toEqual(["For b"]);
  });

  it("does not end the connection of a run that is going on", async () => {
    const socket = await open("a");
    useSession.setState({ busy: true });
    const mode = save();
    const changing = S().reopenWith(mode.run);
    const refused = expect(changing).rejects.toThrow("busy");
    mode.fail();

    await refused;
    expect(socket.readyState).toBe(FakeWebSocket.OPEN);
  });
});

describe("turning research on and off in the same task", () => {
  /** How the server has the task: it answers this row, and connects as it. */
  let stored: string;

  beforeEach(() => {
    stored = "chat";
    api.session.mockImplementation(async (id: string) => ({
      id,
      mode: stored,
      title: id,
      requires_rebind: false,
    }));
    api.updateSession.mockReset().mockImplementation(async (id: string, { mode }) => {
      stored = mode === "work" ? "chat" : mode;
      return { id, mode: stored };
    });
    api.createSession.mockReset();
    api.sources.mockReset().mockResolvedValue([]);
    api.runEvents.mockReset().mockResolvedValue([]);
    useToasts.setState({ toasts: [] });
    useResearchRun.setState({ resumable: null, mode: "standard", format: null });
    useResearchRun.getState().startRun(null);
    useFollowups.setState({ queues: {}, paused: {} });
  });

  async function openWork(): Promise<FakeWebSocket> {
    const count = sockets().length;
    S().connect("work", "a");
    await vi.waitFor(() => expect(sockets()).toHaveLength(count + 1));
    sockets()[count].ready("a", HISTORY, stored);
    return sockets()[count];
  }

  /** The connection that a change opened answers. */
  async function connected(): Promise<FakeWebSocket> {
    await settle();
    const socket = sockets().at(-1)!;
    socket.ready("a", HISTORY, stored);
    return socket;
  }

  it("shows at once, keeps the chat, and changes only what the next message is", async () => {
    const old = await openWork();
    const chat = S().timeline;
    const lists = useTaskLists.getState().revision;

    const turning = S().setResearch(true);
    expect(S()).toMatchObject({ mode: "research", sessionId: "a" });
    expect(old.readyState).toBe(FakeWebSocket.CLOSED);
    const socket = await connected();

    expect(await turning).toBe(true);
    expect(api.updateSession).toHaveBeenCalledExactlyOnceWith("a", { mode: "research" });
    expect(api.createSession).not.toHaveBeenCalled();
    // The task's row in the lists has an icon for it.
    expect(useTaskLists.getState().revision).toBe(lists + 1);
    expect(S().timeline).toBe(chat);
    expect(await S().sendPrompt("Why is the sea salty?")).toBe(true);
    expect(socket.promptFrames()).toMatchObject([
      { text: "Why is the sea salty?", research: { preset: "standard" } },
    ]);

    // And back, once that run is over.
    socket.event("prompt_started", { text: "Why is the sea salty?" }, 1);
    socket.event("run_completed", { status: "completed", stopped: false }, 2);
    const off = S().setResearch(false);
    expect(S().mode).toBe("work");
    const last = await connected();
    expect(await off).toBe(true);
    await S().sendPrompt("Thanks");
    expect(last.promptFrames()).toHaveLength(1);
    expect(last.promptFrames()[0]).not.toHaveProperty("research");
    expect(S().timeline.filter((item) => item.kind === "user")).toHaveLength(3);
  });

  it("sends a message typed meanwhile as research, and never over the old connection", async () => {
    const old = await openWork();
    const turning = S().setResearch(true);
    const sending = S().sendPrompt("Why is the sea salty?");
    const socket = await connected();

    expect(await turning).toBe(true);
    expect(await sending).toBe(true);
    expect(old.prompts()).toEqual([]);
    expect(socket.promptFrames()[0]).toHaveProperty("research");
  });

  it("ends on the last of several quick choices", async () => {
    await openWork();
    const choices = [S().setResearch(true), S().setResearch(false), S().setResearch(true)];
    expect(S().mode).toBe("research");
    await settle();
    await connected();

    expect(await Promise.all(choices)).toEqual([true, true, true]);
    expect(api.updateSession.mock.calls.map(([, value]) => value.mode)).toEqual([
      "research",
      "work",
      "research",
    ]);
    expect(stored).toBe("research");
    // One connection for all of them.
    expect(sockets()).toHaveLength(2);
    expect(S().mode).toBe("research");
  });

  it("comes back to the old choice, and says why, when it cannot be saved", async () => {
    await openWork();
    api.updateSession.mockRejectedValue(new Error("Stop this task first."));
    const turning = S().setResearch(true);
    const sending = S().sendPrompt("Why is the sea salty?");
    await settle();

    // Before the task has connected again.
    expect(S().mode).toBe("work");
    expect(useToasts.getState().toasts).toMatchObject([
      { title: "Could not turn research on", message: "Stop this task first." },
    ]);
    const socket = await connected();
    expect(await turning).toBe(false);
    // False keeps the text in the box.
    expect(await sending).toBe(false);
    expect(socket.prompts()).toEqual([]);
    expect(S()).toMatchObject({ mode: "work", connected: true, submitting: false });
  });

  it("keeps the chat and the old choice with the server away, and Retry goes on", async () => {
    await openWork();
    const chat = S().timeline;
    api.updateSession.mockRejectedValue(new Error("Flow's server did not answer."));
    api.session.mockRejectedValueOnce(new Error("Flow's server did not answer."));

    expect(await S().setResearch(true)).toBe(false);

    expect(S()).toMatchObject({ mode: "work", sessionId: "a", connectionHalted: true });
    expect(S().timeline.slice(0, chat.length)).toEqual(chat);
    expect(useToasts.getState().toasts).toHaveLength(1);

    S().reconnectNow();
    await connected();
    expect(S()).toMatchObject({ mode: "work", connected: true });
    expect(S().timeline.filter((item) => item.kind === "user")).toHaveLength(1);
  });

  it("goes back to what was saved last when only the newest choice fails", async () => {
    await openWork();
    const first = S().setResearch(true);
    api.updateSession.mockImplementationOnce(async () => {
      stored = "research";
      return {};
    });
    api.updateSession.mockRejectedValueOnce(new Error("No answer."));
    const second = S().setResearch(false);
    await settle();
    await connected();

    expect(await first).toBe(true);
    expect(await second).toBe(false);
    expect(S().mode).toBe("research");
    expect(useToasts.getState().toasts).toMatchObject([{ title: "Could not turn research off" }]);
  });

  it("never ends a run: it asks to stop that first", async () => {
    const socket = await openWork();
    await S().sendPrompt("Work on this");

    expect(await S().setResearch(true)).toBe(false);

    expect(S()).toMatchObject({ mode: "work", busy: true });
    expect(socket.readyState).toBe(FakeWebSocket.OPEN);
    expect(api.updateSession).not.toHaveBeenCalled();
    expect(useToasts.getState().toasts).toMatchObject([{ title: "Stop the current run first" }]);
  });

  it("keeps a choice made while the first file was creating the task", async () => {
    let created: (row: unknown) => void = () => undefined;
    api.createSession.mockReturnValue(new Promise((resolve) => (created = resolve)));
    S().connect("work", null);
    const attaching = S().ensureSession();
    await S().setResearch(true);
    created({ id: "a", mode: "chat", project_id: null });

    expect(await attaching).toBe("a");
    expect(S()).toMatchObject({ mode: "research", sessionId: "a" });
    await settle();
    await connected();
    expect(api.createSession).toHaveBeenCalledWith(expect.objectContaining({ mode: "work" }));
    expect(stored).toBe("research");
    expect(S().mode).toBe("research");
  });

  it("asks a suggested question as research, turning it on for that", async () => {
    await openWork();
    const asking = S().askResearch("And how salty is it?");
    const socket = await connected();

    expect(await asking).toBe(true);
    expect(S().mode).toBe("research");
    expect(socket.promptFrames()).toMatchObject([{ research: { preset: "standard" } }]);
  });

  it("leaves queued messages where they are, for whatever the task is set to then", async () => {
    await openWork();
    useFollowups.getState().enqueue("a", "then this");
    useFollowups.getState().setPaused("a", true);
    void S().setResearch(true);
    const socket = await connected();
    await settle();

    expect(socket.prompts()).toEqual([]);
    expect(useFollowups.getState().queues.a).toHaveLength(1);
    expect(await S().sendNextQueued()).toBe(true);
    expect(socket.promptFrames()).toMatchObject([{ text: "then this", research: {} }]);
  });

  it("keeps the research run with its own question when another turn follows", async () => {
    stored = "research";
    const socket = await openWork();
    await S().sendPrompt("Why is the sea salty?");
    socket.event("prompt_started", { text: "Why is the sea salty?" }, 1);
    socket.event("research_update", { kind: "run", mode: "standard" }, 2);
    socket.event("research_update", { kind: "stage", stage: "search", label: "Searching" }, 3);
    socket.event("run_completed", { status: "completed", stopped: false }, 4);
    const { run } = useResearchRun.getState();
    const asked = () => {
      const item = S().timeline[researchQuestion(S().timeline, useResearchRun.getState().run)];
      return item?.kind === "user" ? item.text : null;
    };
    expect(asked()).toBe("Why is the sea salty?");
    expect(isResearchTurn(S().timeline, run)).toBe(true);

    void S().setResearch(false);
    const next = await connected();
    await settle();
    await S().sendPrompt("Thanks");
    expect(next.prompts()).toEqual(["Thanks"]);
    expect(useResearchRun.getState().run).toBe(run);
    expect(asked()).toBe("Why is the sea salty?");
    expect(isResearchTurn(S().timeline, run)).toBe(false);

    // Drawn again from what is stored, it is found by its run.
    const again = message("user", "Why is the sea salty?", { seq: 2, run_id: "r2" });
    next.event("run_completed", { status: "completed", stopped: false }, 5, "r3");
    next.event("history_replaced", { history: [...HISTORY, again] }, 6, "r3");
    expect(asked()).toBe("Why is the sea salty?");
    // Another version of that question was not answered by this run.
    next.event("history_replaced", { history: HISTORY }, 7, "r3");
    expect(asked()).toBeNull();
  });

  it("asks an earlier question again as the task is set now", async () => {
    await openWork();
    void S().setResearch(true);
    const socket = await connected();
    await settle();
    expect(await S().regenerate()).toBe(true);
    expect(socket.promptFrames()).toMatchObject([
      { text: "First", branch_from: 0, research: { preset: "standard" } },
    ]);
  });

  it("takes research off the screen with the answer that a normal one replaces", async () => {
    const socket = await openWork();
    useResearchRun.getState().startRun("a");
    useResearchRun.getState().apply("run", { mode: "deep" });
    useResearchRun.setState(({ run }) => ({ run: { ...run, runId: "r1" } }));
    const { run } = useResearchRun.getState();
    const isShown = () => researchQuestion(S().timeline, run) >= 0;
    expect(isShown()).toBe(true);

    await S().regenerate();
    expect(socket.promptFrames()[0]).not.toHaveProperty("research");
    expect(isShown()).toBe(false);

    // Refused, both are back.
    socket.event("error", { code: "session_busy", message: "Busy.", retryable: false }, 1);
    expect(S().timeline.map((item) => item.kind)).toEqual(["user", "assistant", "error"]);
    expect(isShown()).toBe(true);
  });

  it("puts resumed research under its question, asked again below other turns", async () => {
    stored = "research";
    const socket = await openWork();
    useResearchRun.getState().setResumable("a", {
      run_id: "r0",
      stage: "search",
      question: "Why is the sea salty?",
      updated_at: 1,
    });
    expect(S().resumeResearch("r0")).toBe(true);
    socket.event("prompt_started", { text: "Why is the sea salty?" }, 1);
    socket.event("research_update", { kind: "run", mode: "deep" }, 2);

    const { run, resumable } = useResearchRun.getState();
    const { timeline } = S();
    expect(timeline[researchQuestion(timeline, run)]).toMatchObject({
      text: "Why is the sea salty?",
    });
    expect(isResearchTurn(timeline, run)).toBe(true);
    expect(resumable).toBeNull();
  });

  /** Another task, and back to this one as it is stored. */
  async function leaveAndReturn(history: unknown[]): Promise<FakeWebSocket> {
    (await open("b")).ready("b", [], stored);
    S().connect("work", "a");
    await settle();
    const socket = sockets().at(-1)!;
    socket.ready("a", history, stored);
    return socket;
  }

  it("says what a run rested on after another task, with research off", async () => {
    stored = "research";
    const setup = { limited_sources: true, warning: "The built-in search was used." };
    const count = sockets().length;
    S().connect("work", "a");
    await vi.waitFor(() => expect(sockets()).toHaveLength(count + 1));
    const socket = sockets()[count];
    socket.ready("a", HISTORY, stored, setup);
    await S().sendPrompt("Why is the sea salty?");
    const rest = (basis: string, sequence: number, run: string, limited?: boolean) => ({
      payload: {
        basis,
        web_search_available: true,
        ...(limited === undefined ? {} : { limited_sources: limited }),
      },
      sequence,
      run,
    });
    const say = (over: FakeWebSocket, { payload, sequence, run }: ReturnType<typeof rest>) =>
      over.event("research_basis_changed", payload, sequence, run);
    socket.event("prompt_started", { text: "Why is the sea salty?" }, 1);
    say(socket, rest("model_knowledge", 2, "r2"));
    socket.event("research_update", { kind: "run", mode: "standard" }, 3);
    // What the connection knew as the run began.
    expect(useResearchRun.getState().run).toMatchObject({
      limited: true,
      warning: "The built-in search was used.",
    });
    say(socket, rest("externally_verified", 4, "r2", false));
    socket.event("run_completed", { status: "completed", stopped: false }, 5);

    void S().setResearch(false);
    await connected();
    const asked = message("user", "Why is the sea salty?", { seq: 2, run_id: "r2" });
    const again = await leaveAndReturn([...HISTORY, asked]);
    // Nor does a normal turn whose own search failed change it.
    say(again, rest("verification_unavailable", 1, "r3"));

    const { run } = useResearchRun.getState();
    expect(run).toMatchObject({ basis: "externally_verified", limited: false });
    expect(researchQuestion(S().timeline, run)).toBe(2);
  });

  it("finds a run resumed in place again: its question keeps the run cut off", async () => {
    stored = "research";
    const cut = [message("user", "Why is the sea salty?", { seq: 0, run_id: "r1" })];
    const count = sockets().length;
    S().connect("work", "a");
    await vi.waitFor(() => expect(sockets()).toHaveLength(count + 1));
    const socket = sockets()[count];
    socket.ready("a", cut, stored);
    S().resumeResearch("r1");
    socket.event("research_update", { kind: "run", mode: "deep" }, 1);
    socket.event("run_completed", { status: "completed", stopped: false }, 2);

    await leaveAndReturn([...cut, message("assistant", "Rivers.")]);
    const { run } = useResearchRun.getState();
    expect(run).toMatchObject({ runId: "r2", mode: "deep" });
    expect(researchQuestion(S().timeline, run)).toBe(0);
  });

  it("finds it again too when the server went away before it had stored the question", async () => {
    stored = "research";
    const socket = await openWork();
    await S().sendPrompt("Why is the sea salty?");
    socket.event("prompt_started", { text: "Why is the sea salty?" }, 1, "r1");
    // It started again: this window still shows the question, without a place.
    useSession.setState({ busy: false });
    S().resumeResearch("r1");
    socket.event("research_update", { kind: "run", mode: "deep" }, 1);
    const history = [
      ...HISTORY,
      message("user", "Why is the sea salty?", { seq: 2, run_id: "r1" }),
    ];
    api.transcript.mockResolvedValue({ id: "a", mode: stored, history });
    socket.event("run_completed", { status: "completed", stopped: false }, 2);
    // The stored places are asked for once the turn has ended.
    await vi.advanceTimersByTimeAsync(1_000);

    await leaveAndReturn(history);
    expect(researchQuestion(S().timeline, useResearchRun.getState().run)).toBe(2);
  });

  describe("a run that ended while another task was open", () => {
    const asked = message("user", "Why is the sea salty?", { seq: 2, run_id: "r2" });
    const site = { url: "https://noaa.gov/sea", title: "Sea water", host: "noaa.gov", tier: "T1" };

    /** The run as the server has stored it, frame by frame. */
    const frames = (...events: [string, Record<string, unknown>][]) =>
      events.map(([type, payload], at) => ({
        run_id: "r2",
        sequence: at + 1,
        type,
        frame: {
          version: "2.0",
          type,
          session_id: "a",
          run_id: "r2",
          turn_id: "t",
          sequence: at + 1,
          timestamp: 1,
          payload,
        },
      }));
    const began: [string, Record<string, unknown>][] = [
      ["prompt_started", { text: "Why is the sea salty?" }],
      ["research_update", { kind: "run", mode: "standard" }],
      ["research_update", { kind: "stage", stage: "search", label: "Searching" }],
    ];

    /** Left while it searched; opened again with its last word long said. */
    async function comeBackTo(status: string, ...pages: unknown[][]) {
      stored = "research";
      const socket = await openWork();
      await S().sendPrompt("Why is the sea salty?");
      began.forEach(([type, payload], at) => socket.event(type, payload, at + 1));
      api.runs.mockResolvedValue([
        { id: "r2", session_id: "a", status, started_at: 1, snapshot: { mode: "research" } },
      ]);
      for (const page of pages) api.runEvents.mockResolvedValueOnce(page);
      await leaveAndReturn([...HISTORY, asked, message("assistant", "Rivers.")]);
      await settle();
      return useResearchRun.getState().run;
    }

    it("says that it finished, with what it read", async () => {
      const run = await comeBackTo(
        "completed",
        frames(
          ...began,
          ["research_update", { kind: "sources", sources: [site] }],
          ["research_update", { kind: "finished", timings: [], sources: 1, report: false }],
          [
            "research_basis_changed",
            { basis: "externally_verified", web_search_available: true, limited_sources: false },
          ],
          ["run_completed", { status: "completed", stopped: false }],
        ),
      );
      expect(run).toMatchObject({
        mode: "standard",
        basis: "externally_verified",
        finished: { sources: 1 },
        sources: [{ host: "noaa.gov" }],
      });
      // Told once, not on top of what this window had seen.
      expect(run.stages).toHaveLength(1);
      expect(researchQuestion(S().timeline, run)).toBe(2);
    });

    it("reads a long run to its end", async () => {
      const started = frames(...began);
      const text = Array.from({ length: 997 }, (_, at) => ({ sequence: at + 4, frame: {} }));
      const rest = frames(
        ["research_update", { kind: "finished", timings: [], sources: 1, report: false }],
        ["run_completed", { status: "completed", stopped: false }],
      );
      const run = await comeBackTo("completed", [...started, ...text], rest);
      expect(api.runEvents.mock.calls).toEqual([
        ["r2", -1],
        ["r2", 1_000],
      ]);
      expect(run).toMatchObject({ mode: "standard", finished: { sources: 1 } });
    });

    it.each(["cancelled", "failed"])("still says so when it was %s", async (status) => {
      const run = await comeBackTo(
        status,
        frames(...began, ["run_completed", { status, stopped: status === "cancelled" }]),
      );
      expect(run).toMatchObject({ mode: "standard", finished: null });
    });

    it("claims nothing when it finished and its events are gone", async () => {
      // As after a reload: the answer and its report stay, without the block.
      expect((await comeBackTo("completed", [])).mode).toBeNull();
    });

    it("leaves one alone whose end nobody can tell", async () => {
      api.runEvents.mockRejectedValue(new Error("offline"));
      stored = "research";
      const socket = await openWork();
      await S().sendPrompt("Why is the sea salty?");
      began.forEach(([type, payload], at) => socket.event(type, payload, at + 1));
      await leaveAndReturn([...HISTORY, asked]);
      await settle();
      expect(useResearchRun.getState().run).toMatchObject({ mode: "standard", finished: null });
    });
  });

  it("keeps the report card of research resumed in place, live and stored", async () => {
    stored = "research";
    const cut = [message("user", "Why is the sea salty?", { seq: 0, run_id: "r1" })];
    const count = sockets().length;
    S().connect("work", "a");
    await vi.waitFor(() => expect(sockets()).toHaveLength(count + 1));
    const socket = sockets()[count];
    socket.ready("a", cut, stored);
    S().resumeResearch("r1");
    const report = { id: "p2", kind: "report", title: "Salt", content: "# Salt", metadata: {} };
    socket.event("message_delta", { delta: "Rivers." }, 1);
    socket.event("artifact_upserted", report, 2);
    socket.event("run_completed", { status: "completed", stopped: false }, 3);

    const card = () => {
      const answer = [...S().timeline].reverse().find((item) => item.kind === "assistant");
      return reportForAnswer(S().timeline, S().artifacts, answer!.id)?.id;
    };
    expect(card()).toBe("p2");
    // Another research run takes the progress block over; the card stays.
    useResearchRun.getState().startRun("a");
    expect(card()).toBe("p2");

    // An edit saved after another turn is still that run's report.
    socket.event("artifact_upserted", { ...report, content: "# Salt, edited" }, 4, "r9");
    expect(S().artifacts).toMatchObject([{ content: "# Salt, edited", run_id: "r2" }]);
    expect(card()).toBe("p2");

    api.artifacts.mockResolvedValue([{ ...report, session_id: "a", run_id: "r2" }] as never);
    await leaveAndReturn([...cut, message("assistant", "Rivers.", { run_id: "r2" })]);
    expect(card()).toBe("p2");
    api.artifacts.mockResolvedValue([]);
  });

  it("says, with history off, that this change ended what the agent remembers", async () => {
    await openWork();
    useApp.setState({ bootstrap: PRIVATE });
    void S().setResearch(true);
    await settle();
    sockets().at(-1)!.ready("a", [], "research");

    const [told] = useToasts.getState().toasts;
    expect(told.title).toBe("The agent starts afresh here");
    expect(told.message).toMatch(/^History is off, so this change also ended/);
    expect(S().timeline).not.toHaveLength(0);
  });

  it("knows after a reload that a task has research, whatever it is set to", async () => {
    api.sources.mockResolvedValue([{ id: "x1" }]);
    await openWork();
    await settle();
    expect(api.sources).toHaveBeenCalledWith("a");
    expect(researchViews(S())).toEqual(["sources"]);

    useSession.setState({ artifacts: [{ id: "p1", kind: "report" }] as never });
    expect(researchViews(S())).toEqual(["report", "sources"]);
    // A normal task with neither shows neither; one set to research, both.
    useSession.setState({ artifacts: [], hasSources: false });
    expect(researchViews(S())).toEqual([]);
    useSession.setState({ mode: "research" });
    expect(researchViews(S())).toEqual(["report", "sources"]);
  });
});

describe("a message sent just before Flow was closed", () => {
  const KEPT = "flow:unheard-prompts";
  const DRAFT = `flow:prompt-draft:${encodeURIComponent("session:a")}`;

  /** Everything in memory is gone; what the window stored is not. */
  async function sendCloseAndStartAgain() {
    await open("a");
    await S().sendPrompt("Do not lose me");
    const kept = localStorage.getItem(KEPT);
    expect(kept).toContain("Do not lose me");
    // Closing leaves no time to tidy up, as clearing the old window here does.
    useSession.setState({ outgoing: null });
    S().setTransportEnabled(false);
    localStorage.setItem(KEPT, kept!);
    vi.resetModules();
    const next = (await import("./session")).useSession;
    next.getState().setTransportEnabled(true);
    return next;
  }

  it("is back in its task's box at the next start when it never arrived", async () => {
    const next = await sendCloseAndStartAgain();

    await vi.advanceTimersByTimeAsync(5_000);

    expect(localStorage.getItem(DRAFT)).toBe("Do not lose me");
    expect(localStorage.getItem(KEPT)).toBeNull();
    // Never sent by itself: only the first window ever did.
    expect(everyPrompt()).toEqual(["Do not lose me"]);
    next.getState().setTransportEnabled(false);
  });

  it("is not offered again when it did arrive", async () => {
    api.runs.mockImplementation(async () => [
      { id: "r2", session_id: "a", status: "completed", started_at: Date.now() / 1000 },
    ]);
    api.transcript.mockResolvedValue({
      id: "a",
      mode: "coding",
      history: [...HISTORY, message("user", "Do not lose me", { seq: 2, run_id: "r2" })],
    });
    const next = await sendCloseAndStartAgain();

    await vi.advanceTimersByTimeAsync(5_000);

    expect(localStorage.getItem(DRAFT)).toBeNull();
    expect(localStorage.getItem(KEPT)).toBeNull();
    next.getState().setTransportEnabled(false);
  });

  it("is forgotten as soon as the server says that it began", async () => {
    const socket = await open("a");
    await S().sendPrompt("Hello");
    expect(localStorage.getItem(KEPT)).not.toBeNull();

    socket.message({
      version: "2.0",
      type: "prompt_started",
      session_id: "a",
      run_id: "r2",
      turn_id: "t2",
      sequence: 1,
      timestamp: 2,
      payload: { text: "Hello" },
    });

    expect(S().outgoing).toBeNull();
    expect(localStorage.getItem(KEPT)).toBeNull();
  });

  it("is not kept at all with history off", async () => {
    await open("a");
    useApp.setState({
      bootstrap: PRIVATE,
    });
    await S().sendPrompt("Between us");
    expect(everyPrompt()).toEqual(["Between us"]);
    expect(localStorage.getItem(KEPT)).toBeNull();
  });

  it("survives a store that holds something else", () => {
    localStorage.setItem(KEPT, '{"not":"a list"}');
    expect(() => S().setTransportEnabled(true)).not.toThrow();
  });
});
