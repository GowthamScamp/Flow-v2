import { act, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { reduce, useSession } from "../store/session";
import type { ServerEvent } from "../ws/events";
import { Conversation } from "./Conversation";

/**
 * Between sending and the reply's first token, a local model can spend a
 * minute starting Ollama, loading and reading -- and the conversation used to
 * show nothing at all, which read as a frozen app (ADR-036).
 */
function apply(event: ServerEvent) {
  act(() => useSession.setState((state) => reduce(state, event)));
}

describe("the waiting row", () => {
  beforeEach(() => {
    useSession.setState({
      timeline: [],
      transportEnabled: true,
      connected: true,
      sessionId: "session-1",
      mode: "chat",
      busy: false,
      stopping: false,
      contextSummary: null,
      modelStatus: null,
    });
  });

  it("says what the wait is for, then gives way to the answer", () => {
    render(<Conversation />);
    apply({ type: "prompt_started", text: "hello" });

    expect(screen.getByText("Thinking…")).toBeInTheDocument();

    apply({
      type: "model_status",
      state: "loading",
      model: "qwen3.5:2b",
      message: "Loading qwen3.5:2b into memory…",
    });
    expect(screen.getByText("Loading qwen3.5:2b into memory…")).toBeInTheDocument();

    apply({ type: "model_status", state: "ready", model: "qwen3.5:2b", message: "Ready" });
    expect(screen.getByText("Thinking…")).toBeInTheDocument();

    apply({ type: "text_delta", delta: "Hi" });
    expect(screen.queryByText("Thinking…")).toBeNull();
  });

  it("is announced politely to a screen reader", () => {
    render(<Conversation />);
    apply({ type: "prompt_started", text: "hello" });

    const row = screen.getByText("Thinking…").closest("[role='status']");
    expect(row).toHaveAttribute("aria-live", "polite");
  });

  it("stays out of a research run, which shows its own progress", () => {
    useSession.setState({ mode: "research" });
    render(<Conversation />);
    apply({ type: "prompt_started", text: "a question" });

    expect(screen.queryByText("Thinking…")).toBeNull();
  });

  it("clears the model's state when the turn ends", () => {
    const state = useSession.getState();
    const loading = reduce(state, {
      type: "model_status",
      state: "starting",
      model: "m",
      message: "Starting Ollama…",
    });
    expect(loading.modelStatus).toEqual({
      state: "starting",
      model: "m",
      message: "Starting Ollama…",
    });
    const next = reduce({ ...state, ...loading, busy: true }, {
      type: "turn_end",
      stopped: false,
      status: "completed",
    } as ServerEvent);
    expect(next.modelStatus).toBeNull();
  });
});
