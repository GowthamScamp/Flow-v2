import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { reduce, useSession } from "../store/session";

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

import { Conversation } from "./Conversation";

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
});
