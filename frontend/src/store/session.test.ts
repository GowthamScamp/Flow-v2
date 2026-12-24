import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { ProjectSummary } from "../api/types";
import { useProjects } from "./projects";
import { isProblem, reduce, useSession } from "./session";

vi.mock("../api/client", () => ({
  backend: {
    sessions: vi.fn(async () => []),
    createSession: vi.fn(async () => ({ id: "new-session" })),
    artifacts: vi.fn(async () => []),
  },
}));

function seedConversation() {
  useSession.setState({
    sessionId: "existing-session",
    mode: "coding",
    timeline: [
      { kind: "user", id: "u1", text: "explain this repo" },
      { kind: "assistant", id: "a1", text: "Sure — it is…", streaming: false },
    ],
  });
}

describe("incomplete answers", () => {
  it.each(["failed", "cancelled"] as const)("retains and marks partial text after %s", (status) => {
    const state = {
      ...useSession.getState(),
      busy: true,
      timeline: [
        { kind: "assistant" as const, id: "partial", text: "Keep this.", streaming: true },
      ],
    };
    const next = reduce(state, {
      type: "turn_end",
      stopped: status === "cancelled",
      status,
      error_code: status === "failed" ? "provider_timeout" : null,
    });
    expect(next.timeline?.[0]).toMatchObject({
      text: "Keep this.",
      streaming: false,
      incomplete: true,
    });
  });

  it("restores the incomplete flag separately from assistant content", () => {
    const next = reduce(useSession.getState(), {
      type: "ready",
      mode: "chat",
      demo: false,
      session_id: "restored",
      history: [
        {
          role: "assistant",
          content: "Partial answer",
          name: null,
          tool_call_id: null,
          tool_calls: [],
          incomplete: true,
          error_code: "provider_timeout",
        },
      ],
      adapters: { llm: "fixture", search: "none", sandbox: "none", memory: "sqlite" },
    });
    expect(next.timeline?.[0]).toMatchObject({
      text: "Partial answer",
      incomplete: true,
      errorCode: "provider_timeout",
      streaming: false,
    });
  });
});

describe("reopening a conversation", () => {
  const adapters = { llm: "fixture", search: "none", sandbox: "none", memory: "sqlite" };

  it("restores the basis the research run actually used", () => {
    // B-044: a web-verified run reopened as "Model knowledge", because the
    // label came from the session's current capability, not from the run.
    const fresh = { ...useSession.getState(), researchBasis: "model_knowledge" as const };
    const next = reduce(fresh, {
      type: "ready",
      mode: "research",
      demo: false,
      session_id: "verified-run",
      history: [],
      adapters,
      research: {
        basis: "externally_verified",
        web_search_available: false,
        search_profile_id: null,
        warning: null,
        limited_sources: false,
      },
    });
    expect(next.researchBasis).toBe("externally_verified");
    expect(next.researchLimited).toBe(false);
  });

  it("brings back the kept thinking, collapsed above its answer", () => {
    // B-041: reasoning was shown live but never stored, so reopening a
    // conversation lost the thinking display.
    const next = reduce(useSession.getState(), {
      type: "ready",
      mode: "chat",
      demo: false,
      session_id: "thought-through",
      history: [
        {
          role: "assistant",
          content: "Hello there.",
          name: null,
          tool_call_id: null,
          tool_calls: [],
          reasoning: "Weighing two greetings.",
        },
      ],
      adapters,
    });
    expect(next.timeline?.map((item) => item.kind)).toEqual(["thinking", "assistant"]);
    expect(next.timeline?.[0]).toMatchObject({ text: "Weighing two greetings." });
  });

  it("does not put the stored summary of earlier messages on screen", () => {
    const next = reduce(useSession.getState(), {
      type: "ready",
      mode: "chat",
      demo: false,
      session_id: "long-chat",
      history: [],
      adapters,
      context_summary: "Earlier: the user set up the project.",
    });
    expect(next.timeline).toEqual(useSession.getState().timeline);
    expect(JSON.stringify(next)).not.toContain("Earlier: the user set up the project.");
  });
});

describe("tool boundaries", () => {
  it("finishes the text before a tool call instead of leaving it streaming", () => {
    // Left streaming until turn_end, the lead-in sentence kept a blinking caret
    // and no Copy action for the whole of a multi-tool run.
    const state = {
      ...useSession.getState(),
      timeline: [
        { kind: "assistant" as const, id: "a1", text: "Let me read it.", streaming: true },
      ],
    };

    const next = reduce(state, {
      type: "tool_call",
      tool_call_id: "c1",
      name: "read_file",
      args: { file_path: "a.py" },
    });

    expect(next.timeline?.[0]).toMatchObject({ kind: "assistant", streaming: false });
    expect(next.timeline?.[1]).toMatchObject({ kind: "tool", status: "running" });
  });
});

describe("errors", () => {
  type State = ReturnType<typeof useSession.getState>;
  const apply = (state: State, event: Parameters<typeof reduce>[1]): State => ({
    ...state,
    ...reduce(state, event),
  });
  const rateLimited = {
    type: "error" as const,
    code: "provider_rate_limited",
    message: "The provider is temporarily rate limited.",
  };

  it("shows a repeated failure under every prompt that hit it", () => {
    // B-079. An error was dropped when any earlier error in the conversation
    // matched it, so the second prompt to hit a rate limit showed nothing.
    let state: State = { ...useSession.getState(), timeline: [] };
    state = apply(state, { type: "prompt_started", text: "First" });
    state = apply(state, rateLimited);
    state = apply(state, { type: "prompt_started", text: "Second" });
    state = apply(state, rateLimited);

    expect(state.timeline.map((item) => item.kind)).toEqual(["user", "error", "user", "error"]);
  });

  it("shows the same failure once within a turn", () => {
    let state: State = { ...useSession.getState(), timeline: [] };
    state = apply(state, { type: "prompt_started", text: "First" });
    state = apply(state, rateLimited);
    state = apply(state, rateLimited);

    expect(state.timeline.filter((item) => item.kind === "error")).toHaveLength(1);
  });

  it("gives the composer back when another conversation holds the folder", () => {
    // B-179. The server can retry nothing here: the run never started, so no later
    // event would ever end the turn, and the composer stayed on Stop for good.
    let state: State = { ...useSession.getState(), timeline: [], busy: true };
    state = apply(state, { type: "prompt_started", text: "List the files" });
    state = apply(state, {
      type: "error",
      code: "workspace_busy",
      message: "Another conversation is working in this folder.",
      retryable: true,
    });

    expect(state.busy).toBe(false);
    expect(state.timeline.map((item) => item.kind)).toEqual(["user", "error"]);
  });
});

type Shown = ReturnType<typeof useSession.getState>;
const then = (state: Shown, event: Parameters<typeof reduce>[1]): Shown => ({
  ...state,
  ...reduce(state, event),
});

describe("checks after an edit", () => {
  const checks = (round: number, status: "running" | "passed" | "failed") =>
    ({ type: "verification", round, status, checks: [] }) as never;

  it("belong to their own turn, though its rounds start at 1 again", () => {
    let state: Shown = { ...useSession.getState(), timeline: [], busy: true };
    state = then(state, { type: "prompt_started", text: "Add a test" });
    state = then(state, checks(1, "running"));
    state = then(state, checks(1, "passed"));
    state = then(state, { type: "prompt_started", text: "Now break it" });
    state = then(state, checks(1, "running"));
    // Said while the checks run: the same turn goes on, and so does its card.
    state = then(state, { type: "steer_accepted", text: "quietly" });
    state = then(state, checks(1, "failed"));

    expect(
      state.timeline.map((item) => (item.kind === "verification" ? item.status : item.kind)),
    ).toEqual(["user", "passed", "user", "failed", "user"]);
  });
});

describe("a question nobody answered in time", () => {
  it("is something that happened, not a problem", () => {
    const state: Shown = { ...useSession.getState(), timeline: [], busy: true };
    const next = then(state, {
      type: "approval_expired",
      id: "ask-1",
      message: "This request expired; the step was skipped.",
    });

    expect(next.timeline).toMatchObject([{ kind: "error", code: "approval_expired" }]);
    expect(next.timeline.filter(isProblem)).toEqual([]);
  });
});

describe("conversation mode", () => {
  beforeEach(() => {
    localStorage.clear();
    useSession.setState({ sessionId: null, mode: "coding", timeline: [] });
  });

  // The header toggle used to call setMode, which reset the store and nulled
  // sessionId — silently destroying an in-progress conversation.
  it("keeps an existing conversation in its immutable mode", () => {
    seedConversation();

    useSession.getState().setMode("research");

    const state = useSession.getState();
    expect(state.mode).toBe("coding");
    expect(state.sessionId).toBe("existing-session");
    expect(state.timeline).toHaveLength(2);
  });

  it("does not retarget an already-persisted empty conversation", () => {
    useSession.setState({ sessionId: "empty-session", mode: "coding", timeline: [] });

    useSession.getState().setMode("research");

    const state = useSession.getState();
    expect(state.mode).toBe("coding");
    expect(state.sessionId).toBe("empty-session");
  });

  it("only clears the transcript through the explicit startConversation path", () => {
    seedConversation();

    useSession.getState().startConversation("research");

    const state = useSession.getState();
    expect(state.mode).toBe("research");
    expect(state.sessionId).toBeNull();
    expect(state.timeline).toHaveLength(0);
  });

  it("keeps the current mode when startConversation is called without one", () => {
    useSession.setState({ mode: "research", timeline: [], sessionId: null });

    useSession.getState().startConversation();

    expect(useSession.getState().mode).toBe("research");
  });

  it("does not persist an abandoned draft conversation", () => {
    const createSession = vi.mocked(backend.createSession);
    createSession.mockClear();

    useSession.getState().connect("research", null);

    expect(useSession.getState().sessionId).toBeNull();
    expect(createSession).not.toHaveBeenCalled();
  });
});

describe("streamed research sources", () => {
  function added(url: string, ordinal: number, toolCallId = "call-1") {
    return {
      type: "research_source_added" as const,
      sourceId: `row-${ordinal}`,
      ordinal,
      title: `Source ${ordinal}`,
      url,
      toolCallId,
    };
  }

  it("appends each new source in arrival order", () => {
    const state = useSession.getState();
    const first = reduce({ ...state, liveSources: [] }, added("https://a.example", 1));
    const second = reduce(
      { ...state, liveSources: first.liveSources! },
      added("https://b.example", 2),
    );

    expect(second.liveSources!.map((item) => item.url)).toEqual([
      "https://a.example",
      "https://b.example",
    ]);
  });

  it("replaces rather than duplicates a source seen again", () => {
    // web_search registers a snippet-only source that fetch_page then replaces
    // with the full page; the list must not show the same URL twice.
    const state = useSession.getState();
    const first = reduce({ ...state, liveSources: [] }, added("https://a.example", 1, "call-1"));
    const again = reduce(
      { ...state, liveSources: first.liveSources! },
      added("https://a.example", 1, "call-2"),
    );

    expect(again.liveSources).toHaveLength(1);
    expect(again.liveSources![0].toolCallId).toBe("call-2");
  });

  it("keeps a dismissible notification feed capped", () => {
    const state = useSession.getState();
    let notifications = state.notifications;
    for (let i = 0; i < 25; i += 1) {
      notifications = reduce(
        { ...state, notifications },
        {
          type: "notification",
          level: "info",
          title: `n${i}`,
          message: "m",
        },
      ).notifications!;
    }

    expect(notifications).toHaveLength(20);
    expect(notifications[notifications.length - 1].title).toBe("n24");
  });
});

describe("terminal event recovery", () => {
  it("restores an active user prompt without duplicating the live copy", () => {
    const state = { ...useSession.getState(), timeline: [], busy: false };
    const restored = { ...state, ...reduce(state, { type: "prompt_started", text: "Continue" }) };
    expect(restored.busy).toBe(true);
    expect(restored.timeline).toMatchObject([{ kind: "user", text: "Continue" }]);

    const duplicate = {
      ...restored,
      ...reduce(restored, { type: "prompt_started", text: "Continue" }),
    };
    expect(duplicate.timeline).toEqual(restored.timeline);
  });

  it("treats a replayed terminal event as idempotent", () => {
    const state = useSession.getState();
    const active = {
      ...state,
      busy: true,
      stopping: true,
      timeline: [] as typeof state.timeline,
    };
    const completed = { ...active, ...reduce(active, { type: "turn_end", stopped: true }) };

    expect(completed.timeline).toHaveLength(1);
    expect(completed.timeline[0]).toMatchObject({ kind: "error", message: "Turn stopped." });

    const replayed = { ...completed, ...reduce(completed, { type: "turn_end", stopped: true }) };
    expect(replayed.timeline).toEqual(completed.timeline);
  });
});

describe("cited library documents", () => {
  function cited(documentId: string, ordinal: number, toolCallId: string | null = "call-1") {
    return {
      type: "document_citation_added" as const,
      documentId,
      ordinal,
      title: `${documentId}.pdf`,
      toolCallId,
    };
  }

  it("appends each cited document in arrival order", () => {
    const state = useSession.getState();
    const first = reduce({ ...state, liveDocuments: [] }, cited("handbook", 1));
    const second = reduce({ ...state, liveDocuments: first.liveDocuments! }, cited("contract", 2));

    expect(second.liveDocuments!.map((item) => item.documentId)).toEqual(["handbook", "contract"]);
  });

  it("keeps one entry when the same call cites a document twice", () => {
    const state = useSession.getState();
    const first = reduce({ ...state, liveDocuments: [] }, cited("handbook", 1));
    const second = reduce({ ...state, liveDocuments: first.liveDocuments! }, cited("handbook", 1));

    expect(second.liveDocuments).toHaveLength(1);
  });

  it("keeps a separate entry per call, so both cards show the chip", () => {
    // The ordinal is stable per document across turns, but the chip belongs
    // under every call that used it — deduplicating on the document alone
    // would leave the second answer with no visible evidence.
    const state = useSession.getState();
    const first = reduce({ ...state, liveDocuments: [] }, cited("handbook", 1, "call-1"));
    const second = reduce(
      { ...state, liveDocuments: first.liveDocuments! },
      cited("handbook", 1, "call-2"),
    );

    expect(second.liveDocuments).toHaveLength(2);
    expect(second.liveDocuments!.map((item) => item.toolCallId)).toEqual(["call-1", "call-2"]);
  });

  it("does not put a document into the research sources list", () => {
    // They render in the same row but are different kinds of evidence, and the
    // research Sources tab reads liveSources.
    const state = useSession.getState();
    const next = reduce({ ...state, liveSources: [], liveDocuments: [] }, cited("handbook", 1));

    expect(next.liveSources).toBeUndefined();
  });
});

describe("the open conversation's project (B-198)", () => {
  it("follows the open conversation when it is moved, and clears for a new one", () => {
    useSession.setState({ sessionId: "s1", projectId: null });

    useSession.getState().noteProjectOf("another", "p2");
    expect(useSession.getState().projectId).toBeNull();

    useSession.getState().noteProjectOf("s1", "p1");
    expect(useSession.getState().projectId).toBe("p1");

    useSession.getState().noteProjectOf("s1", null);
    expect(useSession.getState().projectId).toBeNull();

    useSession.setState({ projectId: "p1" });
    useSession.getState().startConversation("work");
    expect(useSession.getState().projectId).toBeNull();
  });
});

describe("the project a new conversation joins (B-202)", () => {
  const createSession = vi.mocked(backend.createSession);

  beforeEach(() => {
    createSession.mockClear();
    useSession.getState().startConversation("work");
    useSession.getState().setTransportEnabled(true);
  });

  afterEach(() => {
    useSession.getState().setTransportEnabled(false);
    useProjects.setState({ projects: null, draftProjectId: null });
  });

  it("is the project its screen was opened in", async () => {
    useProjects.setState({ projects: [project("p1")], draftProjectId: "p1" });

    await useSession.getState().ensureSession();

    expect(createSession).toHaveBeenCalledWith(expect.objectContaining({ project_id: "p1" }));
    expect(useProjects.getState().draftProjectId).toBeNull();
  });

  it("is none when that project was deleted since, instead of the first message failing", async () => {
    useProjects.setState({ projects: [project("p1")], draftProjectId: "gone" });

    await useSession.getState().ensureSession();

    expect(createSession).toHaveBeenCalledTimes(1);
    expect(createSession).not.toHaveBeenCalledWith(
      expect.objectContaining({ project_id: expect.anything() }),
    );
    expect(useSession.getState().sessionId).toBe("new-session");
  });

  it("is still sent while the project list has not loaded, for the server to check", async () => {
    useProjects.setState({ projects: null, draftProjectId: "p1" });

    await useSession.getState().ensureSession();

    expect(createSession).toHaveBeenCalledWith(expect.objectContaining({ project_id: "p1" }));
  });
});

function project(id: string): ProjectSummary {
  return {
    id,
    name: `Project ${id}`,
    instructions: "",
    created_at: 0,
    updated_at: 0,
    session_count: 0,
    origin_mode: "chat",
  };
}
