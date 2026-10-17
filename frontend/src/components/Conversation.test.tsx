import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useSession } from "../store/session";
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
      contextSummary: null,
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

  it("shows the summary that replaced earlier messages, expandable to read", () => {
    useSession.setState({
      connected: true,
      contextSummary: "Earlier: the user set up the project.",
      contextSummarySource: "model",
    });
    render(<Conversation />);

    const summary = screen.getByText("Earlier messages summarized");
    expect(summary.closest("details")).not.toHaveAttribute("open");
    expect(screen.getByText("Earlier: the user set up the project.")).toBeInTheDocument();
  });

  it("still offers the empty state on a brand-new conversation", () => {
    useSession.setState({ sessionId: null, connected: false });
    render(<Conversation />);

    expect(screen.queryByText(/restoring this conversation/i)).toBeNull();
    expect(screen.getByText(/what are we working on/i)).toBeInTheDocument();
  });
});
