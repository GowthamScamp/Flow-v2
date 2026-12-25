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
}));

vi.mock("../api/client", () => ({
  authToken: async () => null,
  backend: { ...api, runEvents: async () => [], createSession: vi.fn() },
}));

import type { Bootstrap } from "../api/types";
import { useApp } from "./app";
import { useComposer } from "./composer";
import { useSession } from "./session";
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
  ready(session: string, history: unknown[] = HISTORY): void {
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
        mode: "coding",
        demo: false,
        history,
        adapters: { llm: "test", search: "none", sandbox: "local", memory: "none" },
      },
    });
  }

  prompts(): string[] {
    return this.sent
      .map((frame) => JSON.parse(frame) as { type: string; text: string })
      .filter((frame) => frame.type === "prompt")
      .map((frame) => frame.text);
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
