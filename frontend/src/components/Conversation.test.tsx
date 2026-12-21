import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Bootstrap } from "../api/types";
import { useApp } from "../store/app";
import { reduce, useSession } from "../store/session";
import { Conversation } from "./Conversation";

describe("Conversation", () => {
  const reconnectNow = vi.fn();

  beforeEach(() => {
    reconnectNow.mockReset();
    useSession.setState({
      timeline: [],
      transportEnabled: true,
      connected: false,
      reconnectAttempt: 2,
      reconnectNow,
      sessionId: "session-1",
      usage: null,
      busy: false,
      stopping: false,
    });
  });

  it("shows an actionable reconnect state without disabling drafting", () => {
    render(<Conversation />);
    expect(screen.getByText(/retry 2 is scheduled/i)).toBeInTheDocument();

    const input = screen.getByPlaceholderText("Reconnecting…");
    expect(input).not.toBeDisabled();
    fireEvent.change(input, { target: { value: "preserved offline draft" } });
    expect(input).toHaveValue("preserved offline draft");

    fireEvent.click(screen.getByRole("button", { name: /retry now/i }));
    expect(reconnectNow).toHaveBeenCalledOnce();
  });

  it("says it is restoring, not that no model is connected", () => {
    // Reopening a conversation resets the store to FRESH: empty timeline, not
    // yet connected, session id already set. That used to render the empty
    // state's "Connect a model to begin" immediately under a banner saying
    // "Connecting to the local agent" -- two contradictory messages, and the
    // one the reader notices first is the wrong one.
    render(<Conversation />);

    expect(screen.getByText(/restoring the history/i)).toBeInTheDocument();
    expect(screen.queryByText(/connect a model to begin/i)).toBeNull();
  });

  it("keeps the summary of earlier messages out of the transcript", () => {
    useSession.setState({
      connected: true,
      ...reduce(useSession.getState(), {
        type: "context_summary",
        summary: "Fallback summary (bounded extract): tool:web_search ...",
        source: "fallback",
      }),
    });
    render(<Conversation />);

    expect(screen.queryByText(/earlier messages summarized/i)).toBeNull();
    expect(screen.queryByText(/fallback summary/i)).toBeNull();
  });

  it("still offers the empty state on a brand-new conversation", () => {
    useSession.setState({ sessionId: null, connected: false });
    render(<Conversation />);

    expect(screen.queryByText(/restoring the history/i)).toBeNull();
    expect(screen.getByText(/what should we work on/i)).toBeInTheDocument();
  });

  it("is the home on a new task: greeting, composer in the middle, ideas below", () => {
    useSession.setState({ sessionId: null, connected: false, mode: "work" });
    const { container } = render(<Conversation workingIn={<p>Working in demo</p>} />);

    expect(container.querySelector(".conversation-home")).not.toBeNull();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      /^Good (morning|afternoon|evening)\. What should we work on\?$/,
    );
    // Ideas fill the composer rather than sending.
    fireEvent.click(screen.getByRole("button", { name: "Draft some writing" }));
    expect(screen.getByRole("textbox", { name: "Message" })).toHaveValue(
      "Draft this, then tell me what is weak about it.",
    );
    expect(screen.getByText("Working in demo")).toBeInTheDocument();
  });

  it("starts a research idea as a research task, with its prompt waiting there", () => {
    useSession.setState({ sessionId: null, connected: false, mode: "work" });
    const requested = vi.fn();
    window.addEventListener("flow:new-conversation", requested);
    try {
      render(<Conversation />);
      fireEvent.click(screen.getByRole("button", { name: "Research a topic, with sources" }));

      expect(requested).toHaveBeenCalledTimes(1);
      expect((requested.mock.calls[0][0] as CustomEvent).detail).toEqual({ kind: "research" });
      expect(localStorage.getItem("flow:prompt-draft:draft%3Aresearch")).toBe(
        "Research this topic and clearly separate verified evidence from model knowledge.",
      );
    } finally {
      window.removeEventListener("flow:new-conversation", requested);
      localStorage.clear();
    }
  });

  it("puts the model set-up card where the ideas would be, with no model ready", () => {
    useSession.setState({ sessionId: null, connected: false, transportEnabled: false });
    const onOpenSettings = vi.fn();
    render(<Conversation onOpenSettings={onOpenSettings} />);

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Connect a model to begin");
    expect(screen.queryByRole("button", { name: "Draft some writing" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Set up a model" }));
    expect(onOpenSettings).toHaveBeenCalledWith("providers");
  });

  it("leaves the home layout once the task has a message", () => {
    useSession.setState({
      sessionId: "session-1",
      connected: true,
      timeline: [{ kind: "user", id: "u1", text: "hello" }],
    });
    const { container } = render(<Conversation />);

    expect(container.querySelector(".conversation-home")).toBeNull();
    expect(screen.queryByRole("button", { name: "Draft some writing" })).toBeNull();
  });
});

/**
 * A new research task is not connected until its first message, so the
 * store's "no web search" there only meant "not told yet": the screen said
 * "No web search is set up" with Tavily configured. It reads the settings now.
 */
describe("Conversation research note on a new task", () => {
  function research(selected: string | null, fallback: boolean) {
    useApp.setState({
      bootstrap: {
        settings: {
          research: { selected_search_profile_id: selected, fallback_enabled: fallback },
        },
      } as unknown as Bootstrap,
    });
    useSession.setState({
      sessionId: null,
      connected: false,
      transportEnabled: true,
      timeline: [],
      mode: "research",
      researchWebAvailable: false,
    });
  }

  afterEach(() => useApp.setState({ bootstrap: null }));

  it("says nothing when a search service is set up", () => {
    research("tavily", true);
    render(<Conversation />);

    expect(screen.queryByText(/No web search is set up/)).toBeNull();
    expect(screen.queryByText(/DuckDuckGo/)).toBeNull();
  });

  it("names the built-in search when that is all there is", () => {
    research(null, true);
    render(<Conversation />);

    expect(screen.getByText(/falls back to DuckDuckGo/)).toBeInTheDocument();
  });

  it("says what research reads with no web search at all", () => {
    research(null, false);
    render(<Conversation onOpenSettings={vi.fn()} />);

    expect(
      screen.getByText(/research reads only key-free scholarly and reference sources/),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Set up web search" })).toBeInTheDocument();
  });

  it("takes the server's word once the task is connected", () => {
    research("tavily", true);
    useSession.setState({ sessionId: "s1", connected: true, researchWebAvailable: false });
    render(<Conversation />);

    expect(screen.getByText(/No web search is set up/)).toBeInTheDocument();
  });
});

describe("greeting", () => {
  it("follows the time of day", async () => {
    const { greeting } = await import("./Conversation");
    expect(greeting(new Date(2026, 0, 1, 8))).toBe("Good morning");
    expect(greeting(new Date(2026, 0, 1, 13))).toBe("Good afternoon");
    expect(greeting(new Date(2026, 0, 1, 21))).toBe("Good evening");
    expect(greeting(new Date(2026, 0, 1, 2))).toBe("Good evening");
  });
});
