import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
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

    expect(screen.getByText(/restoring this conversation/i)).toBeInTheDocument();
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

    expect(screen.queryByText(/restoring this conversation/i)).toBeNull();
    expect(screen.getByText(/what are we working on/i)).toBeInTheDocument();
  });
});
