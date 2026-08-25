import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import { reduce, useSession } from "./session";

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
      added("https://b.example", 2)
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
      added("https://a.example", 1, "call-2")
    );

    expect(again.liveSources).toHaveLength(1);
    expect(again.liveSources![0].toolCallId).toBe("call-2");
  });

  it("keeps a dismissible notification feed capped", () => {
    const state = useSession.getState();
    let notifications = state.notifications;
    for (let i = 0; i < 25; i += 1) {
      notifications = reduce({ ...state, notifications }, {
        type: "notification",
        level: "info",
        title: `n${i}`,
        message: "m",
      }).notifications!;
    }

    expect(notifications).toHaveLength(20);
    expect(notifications[notifications.length - 1].title).toBe("n24");
  });
});
