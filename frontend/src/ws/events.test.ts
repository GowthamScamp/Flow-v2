import { describe, expect, it } from "vitest";
import { normalizeServerEvent, toolImages } from "./events";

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
  it("decodes a thinking delta into its own event, distinct from message text", () => {
    expect(normalizeServerEvent(envelope("thinking_delta", { delta: "weighing it" }))).toEqual({
      type: "reasoning_delta",
      delta: "weighing it",
    });
    // Same payload shape as message_delta, deliberately a different event: the
    // store must never append reasoning to the assistant message, which is
    // replayed to the model as history.
    expect(normalizeServerEvent(envelope("message_delta", { delta: "weighing it" }))).toEqual({
      type: "text_delta",
      delta: "weighing it",
    });
  });

  it("decodes the local model's state while a turn waits for it", () => {
    expect(
      normalizeServerEvent(
        envelope("model_status", {
          state: "loading",
          model: "qwen3.5:2b",
          message: "Loading qwen3.5:2b into memory…",
        }),
      ),
    ).toEqual({
      type: "model_status",
      state: "loading",
      model: "qwen3.5:2b",
      message: "Loading qwen3.5:2b into memory…",
    });
    // A state the client does not know is dropped, not guessed at.
    expect(
      normalizeServerEvent(envelope("model_status", { state: "warming", model: "m", message: "" })),
    ).toBeNull();
  });

  it("decodes usage, with and without a reasoning split", () => {
    expect(
      normalizeServerEvent(
        envelope("usage", {
          usage: {
            prompt_tokens: 10,
            completion_tokens: 40,
            total_tokens: 50,
            reasoning_tokens: 33,
          },
          context_tokens: 50,
          context_budget: 8_000,
        }),
      ),
    ).toEqual({
      type: "usage",
      usage: { prompt_tokens: 10, completion_tokens: 40, total_tokens: 50, reasoning_tokens: 33 },
      context_tokens: 50,
      context_budget: 8_000,
    });

    const plain = normalizeServerEvent(
      envelope("usage", {
        usage: { prompt_tokens: 1, completion_tokens: 2, total_tokens: 3 },
        context_tokens: 3,
        context_budget: 8_000,
      }),
    );
    expect(plain).not.toBeNull();
    // Absent, not zero: the provider reported no split at all.
    expect(
      (plain as { usage: { reasoning_tokens?: number } }).usage.reasoning_tokens,
    ).toBeUndefined();
  });

  it("retains reported cache counts, including zero, without inventing missing counts", () => {
    const event = normalizeServerEvent(
      envelope("usage", {
        usage: {
          prompt_tokens: 10,
          completion_tokens: 2,
          total_tokens: 12,
          cache_read_tokens: 0,
          cache_write_tokens: 4,
        },
        context_tokens: 12,
        context_budget: 8000,
      }),
    );
    expect(event?.type).toBe("usage");
    if (event?.type === "usage") {
      expect(event.usage.cache_read_tokens).toBe(0);
      expect(event.usage.cache_write_tokens).toBe(4);
      expect(event.usage.reasoning_tokens).toBeUndefined();
    }
  });

  it("preserves tool call identity across start and completion frames", () => {
    expect(
      normalizeServerEvent(
        envelope("tool_started", {
          tool_call_id: "call-17",
          name: "read_file",
          arguments: { path: "src/app.ts" },
        }),
      ),
    ).toEqual({
      type: "tool_call",
      tool_call_id: "call-17",
      name: "read_file",
      args: { path: "src/app.ts" },
    });

    expect(
      normalizeServerEvent(
        envelope("tool_completed", {
          tool_call_id: "call-17",
          name: "read_file",
          ok: true,
          summary: "12 lines",
        }),
      ),
    ).toEqual({
      type: "tool_result",
      tool_call_id: "call-17",
      name: "read_file",
      ok: true,
      summary: "12 lines",
    });
  });

  it("carries the images a tool made, from its details, and skips malformed ones", () => {
    expect(
      normalizeServerEvent(
        envelope("tool_completed", {
          tool_call_id: "call-18",
          name: "screenshot",
          ok: true,
          summary: "Took a screenshot",
          details: {
            images: [{ attachment_id: "a1b2" }, { attachment_id: 7 }, null, { other: "x" }],
          },
        }),
      ),
    ).toMatchObject({ type: "tool_result", images: ["a1b2"] });
    expect(toolImages({ images: [{ attachment_id: "../etc" }] })).toEqual([]);
    expect(toolImages(null)).toEqual([]);
  });

  it("maps exactly one terminal frame and ignores acknowledgement-only frames", () => {
    expect(normalizeServerEvent(envelope("prompt_ack", { accepted: true }))).toBeNull();
    expect(normalizeServerEvent(envelope("prompt_started", { text: "Resume me" }))).toEqual({
      type: "prompt_started",
      text: "Resume me",
    });
    expect(
      normalizeServerEvent(
        envelope("run_completed", {
          status: "cancelled",
          stopped: true,
        }),
      ),
    ).toEqual({ type: "turn_end", stopped: true, status: "cancelled", runId: "run-1" });
  });

  it("rejects malformed values without throwing", () => {
    expect(normalizeServerEvent(null)).toBeNull();
    expect(normalizeServerEvent("not an event")).toBeNull();
    expect(normalizeServerEvent(envelope("future_event", {}))).toBeNull();
    expect(normalizeServerEvent(envelope("message_delta", { delta: 17 }))).toBeNull();
    expect(
      normalizeServerEvent(
        envelope("tool_started", {
          name: "read_file",
          arguments: {},
        }),
      ),
    ).toBeNull();
  });

  it("accepts the Flow v2 envelope", () => {
    expect(
      normalizeServerEvent(
        envelope(
          "message_delta",
          {
            delta: "hello",
          },
          "2.0",
        ),
      ),
    ).toEqual({ type: "text_delta", delta: "hello" });
  });

  it("decodes v2 run coordination and capability events", () => {
    expect(
      normalizeServerEvent(
        envelope(
          "run_snapshot",
          {
            state: "planning",
            snapshot: { workspace_profile_id: "workspace-1" },
          },
          "2.0",
        ),
      ),
    ).toEqual({
      type: "run_snapshot",
      state: "planning",
      snapshot: { workspace_profile_id: "workspace-1" },
    });
    expect(
      normalizeServerEvent(
        envelope(
          "task_progress",
          {
            state: "executing",
            message: "Running tests",
          },
          "2.0",
        ),
      ),
    ).toEqual({
      type: "task_progress",
      state: "executing",
      message: "Running tests",
    });
    expect(
      normalizeServerEvent(
        envelope(
          "capabilities_updated",
          {
            mode: "coding",
            workspace_available: true,
            web_search_available: false,
            provider: { tool_calling: true },
            permissions: { shell_commands: "ask" },
          },
          "2.0",
        ),
      ),
    ).toEqual({
      type: "capabilities_updated",
      mode: "coding",
      workspaceAvailable: true,
      webSearchAvailable: false,
      provider: { tool_calling: true },
      permissions: { shell_commands: "ask" },
    });
    expect(
      normalizeServerEvent(
        envelope(
          "notification",
          {
            level: "info",
            title: "Flow task completed",
            message: "completed",
          },
          "2.0",
        ),
      ),
    ).toEqual({
      type: "notification",
      level: "info",
      title: "Flow task completed",
      message: "completed",
    });
  });

  it("rejects malformed v2 coordination payloads", () => {
    expect(
      normalizeServerEvent(
        envelope(
          "task_progress",
          {
            state: "unknown",
            message: "bad state",
          },
          "2.0",
        ),
      ),
    ).toBeNull();
    expect(
      normalizeServerEvent(
        envelope(
          "notification",
          {
            level: "fatal",
            title: "bad",
            message: "bad",
          },
          "2.0",
        ),
      ),
    ).toBeNull();
  });

  it("decodes a code-graph update and rejects one naming more than 1,000 files", () => {
    const files = Array.from({ length: 1_000 }, (_, index) => `src/file${index}.ts`);
    expect(normalizeServerEvent(envelope("graph_updated", { files, version: 3 }))).toEqual({
      type: "graph_updated",
      files,
      version: 3,
    });
    expect(
      normalizeServerEvent(
        envelope("graph_updated", { files: [...files, "src/one-more.ts"], version: 4 }),
      ),
    ).toBeNull();
  });

  it("opens a task whose history has a failed step, and shows it as failed", () => {
    const step = {
      role: "tool",
      content: "ERROR: no such file",
      name: "read_file",
      incomplete: false,
      error_code: null,
      tool_call_id: "call-1",
      tool_calls: [],
      ok: false,
      seq: 2,
    };
    const adapters = { llm: "m", search: "none", sandbox: "local", memory: "none" };
    expect(
      normalizeServerEvent(
        envelope("ready", { mode: "coding", demo: false, history: [step], adapters }),
      ),
    ).toMatchObject({ type: "ready", history: [{ ok: false }] });
    expect(normalizeServerEvent(envelope("history_replaced", { history: [step] }))).toMatchObject({
      type: "history_replaced",
      history: [{ ok: false }],
    });
  });

  it("reads an event that carries a field added later", () => {
    expect(
      normalizeServerEvent(
        envelope("tool_started", {
          tool_call_id: "call-1",
          name: "read_file",
          arguments: { path: "a.ts" },
          added_later: true,
        }),
      ),
    ).toEqual({
      type: "tool_call",
      tool_call_id: "call-1",
      name: "read_file",
      args: { path: "a.ts" },
    });
    expect(
      normalizeServerEvent(
        envelope("context", {
          input_tokens: 10,
          output_reserve: 4,
          context_budget: 100,
          estimated: false,
          added_later: true,
        }),
      ),
    ).toEqual({
      type: "context",
      input_tokens: 10,
      output_reserve: 4,
      context_budget: 100,
      estimated: false,
    });
  });

  it("carries the active search adapter and code-graph state on capabilities", () => {
    expect(
      normalizeServerEvent(
        envelope(
          "capabilities_updated",
          {
            mode: "coding",
            workspace_available: true,
            web_search_available: true,
            search: "auto:duckduckgo",
            code_graph: "building",
            provider: {},
            permissions: {},
          },
          "2.0",
        ),
      ),
    ).toEqual({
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
    expect(
      normalizeServerEvent(
        envelope(
          "research_source_added",
          {
            source_id: "row-1",
            ordinal: 2,
            title: "A page",
            url: "https://example.com/a",
            tool_call_id: "call-9",
          },
          "2.0",
        ),
      ),
    ).toEqual({
      type: "research_source_added",
      sourceId: "row-1",
      ordinal: 2,
      title: "A page",
      url: "https://example.com/a",
      toolCallId: "call-9",
    });

    // Persistence can be unavailable; the ordinal and URL still identify it.
    expect(
      normalizeServerEvent(
        envelope(
          "research_source_added",
          {
            source_id: null,
            ordinal: 1,
            title: null,
            url: "https://example.com/b",
            tool_call_id: null,
          },
          "2.0",
        ),
      ),
    ).toMatchObject({ sourceId: null, ordinal: 1 });

    expect(
      normalizeServerEvent(
        envelope(
          "research_source_added",
          {
            source_id: "row-1",
            ordinal: 0,
            title: null,
            url: "https://example.com/c",
            tool_call_id: null,
          },
          "2.0",
        ),
      ),
    ).toBeNull();
  });

  it("decodes a cited library document and rejects a malformed one", () => {
    expect(
      normalizeServerEvent(
        envelope(
          "document_citation_added",
          {
            document_id: "doc-1",
            title: "Employee Handbook.pdf",
            ordinal: 1,
            tool_call_id: "call-3",
          },
          "2.0",
        ),
      ),
    ).toEqual({
      type: "document_citation_added",
      documentId: "doc-1",
      title: "Employee Handbook.pdf",
      ordinal: 1,
      toolCallId: "call-3",
    });

    // A document with no id identifies nothing and cannot be opened.
    expect(
      normalizeServerEvent(
        envelope(
          "document_citation_added",
          {
            document_id: "",
            title: "Untitled",
            ordinal: 1,
            tool_call_id: null,
          },
          "2.0",
        ),
      ),
    ).toBeNull();

    expect(
      normalizeServerEvent(
        envelope(
          "document_citation_added",
          {
            document_id: "doc-1",
            title: "Employee Handbook.pdf",
            ordinal: 0,
            tool_call_id: null,
          },
          "2.0",
        ),
      ),
    ).toBeNull();
  });
});
