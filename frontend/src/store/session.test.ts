import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import { useSession } from "./session";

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
