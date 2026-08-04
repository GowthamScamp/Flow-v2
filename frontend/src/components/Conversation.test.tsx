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
});
