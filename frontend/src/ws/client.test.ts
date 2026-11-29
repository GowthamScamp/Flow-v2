import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  authToken: vi.fn(async () => null as string | null),
}));

vi.mock("../api/client", () => ({ authToken: api.authToken }));

import { ChatSocket, sessionMode } from "./client";
import type { ServerEvent } from "./events";

class FakeWebSocket {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;
  static instances: FakeWebSocket[] = [];

  readonly url: string;
  readonly protocols: string | string[];
  readyState = FakeWebSocket.CONNECTING;
  sent: string[] = [];
  onopen: ((event: Event) => unknown) | null = null;
  onmessage: ((event: MessageEvent) => unknown) | null = null;
  onclose: ((event: CloseEvent) => unknown) | null = null;
  onerror: ((event: Event) => unknown) | null = null;

  constructor(url: string | URL, protocols: string | string[] = []) {
    this.url = String(url);
    this.protocols = protocols;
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

function envelope(runId: string, sequence: number, delta: string) {
  return {
    version: "2.0",
    type: "message_delta",
    session_id: "session-1",
    run_id: runId,
    turn_id: "turn-1",
    sequence,
    timestamp: 1_700_000_000,
    payload: { delta },
  };
}

async function waitForSockets(count: number): Promise<void> {
  await vi.waitFor(() => expect(FakeWebSocket.instances).toHaveLength(count));
}

describe("ChatSocket", () => {
  beforeEach(() => {
    FakeWebSocket.instances = [];
    api.authToken.mockResolvedValue(null);
    vi.stubGlobal("WebSocket", FakeWebSocket);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("closes an overlapping socket and ignores callbacks captured from it", async () => {
    const events: ServerEvent[] = [];
    const opened = vi.fn();
    const closed = vi.fn();
    const client = new ChatSocket(
      "coding",
      {
        onEvent: (event) => events.push(event),
        onOpen: opened,
        onClose: closed,
      },
      false,
      "session-1",
    );

    client.connect();
    await waitForSockets(1);
    const first = FakeWebSocket.instances[0];
    const staleMessage = first.onmessage;
    const staleClose = first.onclose;

    client.connect();
    await waitForSockets(2);
    const second = FakeWebSocket.instances[1];

    expect(first.readyState).toBe(FakeWebSocket.CLOSED);
    staleMessage?.(
      new MessageEvent("message", {
        data: JSON.stringify(envelope("run-old", 1, "stale")),
      }),
    );
    staleClose?.(new CloseEvent("close"));
    second.open();
    second.message(envelope("run-new", 1, "current"));

    expect(opened).toHaveBeenCalledTimes(1);
    expect(closed).not.toHaveBeenCalled();
    expect(events).toEqual([{ type: "text_delta", delta: "current" }]);
    client.close();
  });

  it("drops duplicate and out-of-order run envelopes", async () => {
    const events: ServerEvent[] = [];
    const client = new ChatSocket(
      "research",
      {
        onEvent: (event) => events.push(event),
        onOpen: () => undefined,
        onClose: () => undefined,
      },
      false,
      "session-1",
    );

    client.connect();
    await waitForSockets(1);
    const ws = FakeWebSocket.instances[0];
    ws.open();
    ws.message(envelope("run-1", 2, "two"));
    ws.message(envelope("run-1", 2, "duplicate"));
    ws.message(envelope("run-1", 1, "late"));
    ws.message(envelope("run-1", 3, "three"));
    // A new run owns a separate sequence and may validly restart at one.
    ws.message(envelope("run-2", 1, "next run"));

    expect(events).toEqual([
      { type: "text_delta", delta: "two" },
      { type: "text_delta", delta: "three" },
      { type: "text_delta", delta: "next run" },
    ]);
    client.close();
  });

  it("does not let a malformed high-sequence frame poison replay", async () => {
    const events: ServerEvent[] = [];
    const client = new ChatSocket(
      "coding",
      {
        onEvent: (event) => events.push(event),
        onOpen: () => undefined,
        onClose: () => undefined,
      },
      false,
      "session-1",
    );

    client.connect();
    await waitForSockets(1);
    const ws = FakeWebSocket.instances[0];
    ws.open();
    ws.message({ ...envelope("run-1", 99, "bad"), payload: { delta: 17 } });
    ws.message(envelope("run-1", 1, "valid"));

    expect(events).toEqual([{ type: "text_delta", delta: "valid" }]);
    client.close();
  });

  it("ignores a frame that is not JSON but lets a handler failure surface", async () => {
    // B-080. The catch meant for non-JSON frames also wrapped the handler, so
    // an exception applying an event made the event vanish without a trace.
    const client = new ChatSocket(
      "work",
      {
        onEvent: () => {
          throw new Error("store failed");
        },
        onOpen: () => undefined,
        onClose: () => undefined,
      },
      false,
      "session-1",
    );

    client.connect();
    await waitForSockets(1);
    const ws = FakeWebSocket.instances[0];
    ws.open();

    expect(() => ws.onmessage?.(new MessageEvent("message", { data: "{not json" }))).not.toThrow();
    expect(() => ws.message(envelope("run-1", 1, "text"))).toThrow("store failed");
    client.close();
  });

  it("pairs a reconnect cursor with the run that produced it", async () => {
    const client = new ChatSocket(
      "coding",
      {
        onEvent: () => undefined,
        onOpen: () => undefined,
        onClose: () => undefined,
      },
      false,
      "session-1",
    );

    client.connect();
    await waitForSockets(1);
    const first = FakeWebSocket.instances[0];
    first.open();
    first.message(envelope("run-7", 23, "saved"));

    client.connect();
    await waitForSockets(2);
    const reconnectUrl = new URL(FakeWebSocket.instances[1].url);
    expect(reconnectUrl.searchParams.get("after_run_id")).toBe("run-7");
    expect(reconnectUrl.searchParams.get("after_sequence")).toBe("23");
    client.close();
  });

  it("asks for a Work task as mode=work", async () => {
    const client = new ChatSocket(
      "work",
      { onEvent: () => undefined, onOpen: () => undefined, onClose: () => undefined },
      false,
      "session-1",
    );

    client.connect();
    await waitForSockets(1);
    expect(new URL(FakeWebSocket.instances[0].url).searchParams.get("mode")).toBe("work");
    client.close();
  });
});

describe("sessionMode", () => {
  it("reads a 2.x chat conversation as Work and keeps the rest", () => {
    expect(sessionMode("chat")).toBe("work");
    expect(sessionMode("work")).toBe("work");
    expect(sessionMode("research")).toBe("research");
    expect(sessionMode("coding")).toBe("coding");
    expect(sessionMode("skeleton")).toBe("skeleton");
    expect(sessionMode("nonsense")).toBeNull();
    expect(sessionMode(undefined)).toBeNull();
  });
});
