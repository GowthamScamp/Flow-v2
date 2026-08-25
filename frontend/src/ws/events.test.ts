import { describe, expect, it } from "vitest";
import { normalizeServerEvent } from "./events";

function envelope(type: string, payload: Record<string, unknown>, version = "1.0") {
  return {
    version,
    type,
    session_id: "session-1",
    run_id: "run-1",
    turn_id: "turn-1",
    sequence: 4,
    timestamp: 1_700_000_000,
    payload,
  };
}

describe("normalizeServerEvent", () => {
  it("preserves tool call identity across start and completion frames", () => {
    expect(normalizeServerEvent(envelope("tool_started", {
      tool_call_id: "call-17",
      name: "read_file",
      arguments: { path: "src/app.ts" },
    }))).toEqual({
      type: "tool_call",
      tool_call_id: "call-17",
      name: "read_file",
      args: { path: "src/app.ts" },
    });

    expect(normalizeServerEvent(envelope("tool_completed", {
      tool_call_id: "call-17",
      name: "read_file",
      ok: true,
      summary: "12 lines",
    }))).toEqual({
      type: "tool_result",
      tool_call_id: "call-17",
      name: "read_file",
      ok: true,
      summary: "12 lines",
    });
  });

  it("maps exactly one terminal frame and ignores acknowledgement-only frames", () => {
    expect(normalizeServerEvent(envelope("prompt_ack", { accepted: true }))).toBeNull();
    expect(normalizeServerEvent(envelope("run_completed", {
      status: "cancelled",
      stopped: true,
    }))).toEqual({ type: "turn_end", stopped: true });
  });

  it("rejects malformed values without throwing", () => {
    expect(normalizeServerEvent(null)).toBeNull();
    expect(normalizeServerEvent("not an event")).toBeNull();
    expect(normalizeServerEvent(envelope("future_event", {}))).toBeNull();
    expect(normalizeServerEvent(envelope("message_delta", { delta: 17 }))).toBeNull();
    expect(normalizeServerEvent(envelope("tool_started", {
      name: "read_file",
      arguments: {},
    }))).toBeNull();
  });

  it("accepts the open Friday v2 envelope", () => {
    expect(normalizeServerEvent(envelope("message_delta", {
      delta: "hello",
    }, "2.0"))).toEqual({ type: "text_delta", delta: "hello" });
  });

  it("decodes v2 run coordination and capability events", () => {
    expect(normalizeServerEvent(envelope("run_snapshot", {
      state: "planning",
      snapshot: { workspace_profile_id: "workspace-1" },
    }, "2.0"))).toEqual({
      type: "run_snapshot",
      state: "planning",
      snapshot: { workspace_profile_id: "workspace-1" },
    });
    expect(normalizeServerEvent(envelope("task_progress", {
      state: "executing",
      message: "Running tests",
    }, "2.0"))).toEqual({
      type: "task_progress",
      state: "executing",
      message: "Running tests",
    });
    expect(normalizeServerEvent(envelope("capabilities_updated", {
      mode: "coding",
      workspace_available: true,
      web_search_available: false,
      provider: { tool_calling: true },
      permissions: { shell_commands: "ask" },
    }, "2.0"))).toEqual({
      type: "capabilities_updated",
      mode: "coding",
      workspaceAvailable: true,
      webSearchAvailable: false,
      provider: { tool_calling: true },
      permissions: { shell_commands: "ask" },
    });
    expect(normalizeServerEvent(envelope("notification", {
      level: "info",
      title: "open Friday task completed",
      message: "completed",
    }, "2.0"))).toEqual({
      type: "notification",
      level: "info",
      title: "open Friday task completed",
      message: "completed",
    });
  });

  it("rejects malformed v2 coordination payloads", () => {
    expect(normalizeServerEvent(envelope("task_progress", {
      state: "unknown",
      message: "bad state",
    }, "2.0"))).toBeNull();
    expect(normalizeServerEvent(envelope("notification", {
      level: "fatal",
      title: "bad",
      message: "bad",
    }, "2.0"))).toBeNull();
  });

  it("carries the active search adapter and code-graph state on capabilities", () => {
    expect(normalizeServerEvent(envelope("capabilities_updated", {
      mode: "coding",
      workspace_available: true,
      web_search_available: true,
      search: "auto:duckduckgo",
      code_graph: "building",
      provider: {},
      permissions: {},
    }, "2.0"))).toEqual({
      type: "capabilities_updated",
      mode: "coding",
      workspaceAvailable: true,
      webSearchAvailable: true,
      search: "auto:duckduckgo",
      codeGraph: "building",
      provider: {},
      permissions: {},
    });
  });

  it("decodes streamed research sources and rejects malformed ones", () => {
    expect(normalizeServerEvent(envelope("research_source_added", {
      source_id: "row-1",
      ordinal: 2,
      title: "A page",
      url: "https://example.com/a",
      tool_call_id: "call-9",
    }, "2.0"))).toEqual({
      type: "research_source_added",
      sourceId: "row-1",
      ordinal: 2,
      title: "A page",
      url: "https://example.com/a",
      toolCallId: "call-9",
    });

    // Persistence can be unavailable; the ordinal and URL still identify it.
    expect(normalizeServerEvent(envelope("research_source_added", {
      source_id: null,
      ordinal: 1,
      title: null,
      url: "https://example.com/b",
      tool_call_id: null,
    }, "2.0"))).toMatchObject({ sourceId: null, ordinal: 1 });

    expect(normalizeServerEvent(envelope("research_source_added", {
      source_id: "row-1",
      ordinal: 0,
      title: null,
      url: "https://example.com/c",
      tool_call_id: null,
    }, "2.0"))).toBeNull();
  });
});
