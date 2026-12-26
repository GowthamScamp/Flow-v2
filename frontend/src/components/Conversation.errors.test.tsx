import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useResearchRun } from "../store/researchRun";
import { reduce, useSession } from "../store/session";
import type { ServerEvent } from "../ws/events";

// jsdom does no layout, so the real virtualizer shows no rows: render them all.
vi.mock("@tanstack/react-virtual", () => ({
  useVirtualizer: (options: { count: number }) => ({
    getTotalSize: () => options.count * 120,
    getVirtualItems: () =>
      Array.from({ length: options.count }, (_, index) => ({
        index,
        key: index,
        start: index * 120,
        size: 120,
      })),
    measureElement: () => undefined,
    measure: () => undefined,
    scrollToIndex: () => undefined,
  }),
}));

import { CONTINUE_PROMPT, Conversation } from "./Conversation";

function showError(event: { code: string; message: string; hint?: string }) {
  useSession.setState({
    connected: true,
    timeline: [{ kind: "user", id: "u1", text: "Add a median function" }],
  });
  useSession.setState(reduce(useSession.getState(), { type: "error", ...event }));
  render(<Conversation />);
}

describe("how a run's end is named (B-206)", () => {
  beforeEach(() => {
    useSession.setState({
      timeline: [],
      transportEnabled: true,
      sessionId: "session-1",
      usage: null,
      busy: false,
      stopping: false,
    });
  });

  it("says a run stopped at its own limit, not that the provider failed", () => {
    showError({
      code: "run_budget_reached",
      message: "budget limit reached: max turns = 20",
      hint: "Send another message to continue, narrow the task, or raise Maximum agent turns or Context window in Settings → Agent.",
    });

    expect(screen.getByText("The run stopped at its limit")).toBeInTheDocument();
    expect(screen.getByText(/raise Maximum agent turns/)).toBeInTheDocument();
    expect(screen.queryByText(/model provider returned an error/i)).toBeNull();
  });

  it("says the tool calls kept failing, not that the provider failed", () => {
    showError({
      code: "run_tools_failed",
      message: "Stopped after 4 rounds in which every tool call failed.",
    });

    expect(screen.getByText("The tool calls kept failing")).toBeInTheDocument();
    expect(screen.queryByText(/model provider returned an error/i)).toBeNull();
  });

  it("says a run stopped going round in circles (B-208)", () => {
    showError({
      code: "run_stuck",
      message:
        "Stopped going round in circles: changing value.txt back to what it held when run_tests last failed, and seeing it fail the same way again.",
    });

    expect(screen.getByText("The run stopped going round in circles")).toBeInTheDocument();
    expect(screen.queryByText(/model provider returned an error/i)).toBeNull();
  });

  it("still names a provider failure as one", () => {
    showError({ code: "provider_server_error", message: "HTTP 500" });

    expect(screen.getByText("The model provider returned an error")).toBeInTheDocument();
  });

  it("says that the model ran out of memory", () => {
    showError({ code: "model_out_of_memory", message: "model requires more system memory" });

    expect(screen.getByText("The model ran out of memory")).toBeInTheDocument();
    expect(screen.getByText(/lower the context size in Settings/)).toBeInTheDocument();
  });

  it.each(["rewind_failed", "memory_degraded", "search_degraded", "artifact_read_only", undefined])(
    "does not send the user to the provider for %s",
    (code) => {
      showError({ code: code as string, message: "This did not work." });

      expect(screen.getByRole("alert")).toHaveTextContent(/^This did not work\.$/);
    },
  );
});

describe("what a run leaves behind when it is over", () => {
  const apply = (event: ServerEvent) =>
    act(() => useSession.setState((state) => reduce(state, event)));
  const sendPrompt = vi.fn(async () => true);

  beforeEach(() => {
    sendPrompt.mockClear();
    useSession.setState({
      timeline: [{ kind: "user", id: "u1", text: "Add a median function" }],
      transportEnabled: true,
      connected: true,
      sessionId: "session-1",
      mode: "work",
      usage: null,
      busy: true,
      stopping: false,
      submitting: false,
      sendPrompt,
    });
  });

  it("shows an expired request as a notice, not as an error", () => {
    render(<Conversation />);
    apply({
      type: "approval_expired",
      id: "ask-1",
      message: "This request expired; the step was skipped.",
    });

    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByText("This request expired; the step was skipped.")).toHaveClass(
      "conversation-notice",
    );
  });

  it("speaks of a retry in the past once something came after it", () => {
    const { container } = render(<Conversation />);
    const retry = {
      type: "retry",
      attempt: 1,
      max_attempts: 3,
      delay_s: 1,
      reason: "HTTP 503",
    } as ServerEvent;
    apply(retry);
    expect(screen.getByText(/retrying \(1 of 3\)/)).toBeInTheDocument();
    expect(container.querySelector(".retry-message")).not.toBeNull();

    apply({ type: "text_delta", delta: "Here it is" });
    expect(screen.getByText(/retried \(1 of 3\)/)).toBeInTheDocument();
    expect(container.querySelector(".retry-message")).toBeNull();
  });

  it("speaks of a retry in the past when the run ended on it", () => {
    const { container } = render(<Conversation />);
    apply({ type: "retry", attempt: 3, max_attempts: 3, reason: "HTTP 503" } as ServerEvent);
    apply({ type: "turn_end", stopped: false, status: "failed", error_code: "provider_error" });

    expect(screen.getByText(/retried \(3 of 3\)/)).toBeInTheDocument();
    expect(container.querySelector(".retry-message")).toBeNull();
  });

  it("leaves no step running", () => {
    apply({ type: "tool_call", tool_call_id: "c1", name: "run_command", args: {} } as ServerEvent);
    apply({ type: "turn_end", stopped: false, status: "failed", error_code: "run_failed" });

    expect(useSession.getState().timeline[1]).toMatchObject({ kind: "tool", status: "error" });
  });

  it("offers to continue a stopped turn, once, while it can be sent", () => {
    render(<Conversation />);
    apply({ type: "turn_end", stopped: true, status: "cancelled" });

    act(() => useSession.setState({ connected: false }));
    expect(screen.queryByRole("button", { name: "Continue" })).toBeNull();
    act(() => useSession.setState({ connected: true }));
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(sendPrompt).toHaveBeenCalledWith(CONTINUE_PROMPT);

    apply({ type: "prompt_started", text: CONTINUE_PROMPT });
    apply({ type: "turn_end", stopped: false, status: "completed" });
    // Not the last turn any more.
    expect(screen.getByText("Turn stopped.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Continue" })).toBeNull();
  });

  it("leaves stopped research to its own offer", () => {
    useSession.setState({ mode: "research" });
    render(<Conversation />);
    apply({ type: "turn_end", stopped: true, status: "cancelled" });

    expect(screen.getByText("Turn stopped.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Continue" })).toBeNull();
  });

  it("offers no Continue on stopped research once research is off, only on what follows", () => {
    const { sessionId, timeline } = useSession.getState();
    useResearchRun.getState().startRun(sessionId, timeline.at(-1)?.id);
    useResearchRun.getState().apply("run", { mode: "standard" });
    useSession.setState({ mode: "work" });
    render(<Conversation />);
    apply({ type: "turn_end", stopped: true, status: "cancelled" });
    // A normal answer cannot take up what the research had found.
    expect(screen.queryByRole("button", { name: "Continue" })).toBeNull();

    apply({ type: "prompt_started", text: "Now draft the letter" });
    apply({ type: "turn_end", stopped: true, status: "cancelled" });
    expect(screen.getAllByRole("button", { name: "Continue" })).toHaveLength(1);
    act(() => useResearchRun.getState().startRun(null));
  });
});
