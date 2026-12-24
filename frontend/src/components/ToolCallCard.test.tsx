import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { useSession } from "../store/session";
import { ToolCallCard } from "./ToolCallCard";

describe("ToolCallCard", () => {
  it("opens automatically and exposes live command output", async () => {
    render(
      <ToolCallCard
        card={{
          kind: "tool",
          id: "timeline-1",
          toolCallId: "call-1",
          name: "run_tests",
          args: { command: "npm test" },
          status: "running",
          liveOutput: "PASS src/example.test.ts\n",
        }}
      />,
    );

    expect(await screen.findByText("live output")).toBeInTheDocument();
    // One growing text: as a live region it was read again from the top at
    // every line.
    expect(screen.getByText(/PASS src/).closest("[aria-live]")).toBeNull();
    expect(screen.getByText(/PASS src\/example\.test\.ts/)).toBeInTheDocument();
    expect(screen.getByRole("button")).toHaveAttribute("aria-expanded", "true");
  });

  it("identifies a call by its argument value, not its argument names", () => {
    // The header used to read "(command)" -- the one part of a call already
    // implied by the tool name. Scanning a trace means asking *which* file or
    // *which* command, so the value is what belongs here.
    render(
      <ToolCallCard
        card={{
          kind: "tool",
          id: "timeline-2",
          toolCallId: "call-2",
          name: "read_file",
          args: { path: "src/app/main.py", start: 1 },
          status: "ok",
          result: "ok",
        }}
      />,
    );

    expect(screen.getByText("src/app/main.py")).toBeInTheDocument();
    expect(screen.queryByText("(path, start)")).toBeNull();
  });

  it("never shows the tool's own name or status code", () => {
    render(
      <ToolCallCard
        card={{
          kind: "tool",
          id: "timeline-6",
          toolCallId: "call-6",
          name: "use_tool",
          args: { name: "github__create_issue", arguments: { title: "Bug" } },
          status: "error",
          result: "ERROR: refused",
        }}
      />,
    );
    expect(screen.getByRole("button")).toHaveAccessibleName(
      "Use app github · create issue: Failed",
    );
    expect(screen.getByText("Failed")).toBeInTheDocument();
    expect(screen.queryByText("error")).not.toBeInTheDocument();
  });

  it("calls a Work task a task when it says what was approved", () => {
    useSession.setState({ mode: "work" });
    render(
      <ToolCallCard
        card={{
          kind: "tool",
          id: "timeline-7",
          toolCallId: "call-7",
          name: "office_write",
          args: { path: "report.docx" },
          status: "ok",
          decision: "approved_session",
        }}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Write report.docx: Done" }));
    expect(screen.getByText("Approved for this task")).toBeInTheDocument();
    useSession.setState({ mode: "coding" });
  });

  it("truncates a long argument rather than wrapping the header", () => {
    const long = `src/${"nested/".repeat(30)}file.ts`;
    render(
      <ToolCallCard
        card={{
          kind: "tool",
          id: "timeline-3",
          toolCallId: "call-3",
          name: "read_file",
          args: { path: long },
          status: "ok",
        }}
      />,
    );

    const summary = screen.getByText(/^src\/nested/);
    expect(summary.textContent!.length).toBeLessThanOrEqual(72);
    expect(summary.textContent!.endsWith("…")).toBe(true);
  });

  it("falls back to a count when no argument is a string", () => {
    render(
      <ToolCallCard
        card={{
          kind: "tool",
          id: "timeline-4",
          toolCallId: "call-4",
          name: "plan",
          args: { steps: 3, done: true },
          status: "ok",
        }}
      />,
    );

    expect(screen.getByText("2 arguments")).toBeInTheDocument();
  });

  it("shows the duration the server measured and how the call was decided", () => {
    // B-017: the duration was timed in the browser from when the card mounted,
    // so a card restored from history or remounted by the virtual list showed
    // nothing or the wrong time, and the approval decision was never shown.
    render(
      <ToolCallCard
        card={{
          kind: "tool",
          id: "timeline-5",
          toolCallId: "call-5",
          name: "run_command",
          args: { command: "npm test" },
          status: "ok",
          result: "done",
          durationMs: 2_500,
          decision: "approved_session",
          decidedBy: "session",
        }}
      />,
    );

    expect(screen.getByText("2.5s")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Run npm test: Done" }));
    expect(screen.getByText("Approved for this session")).toBeInTheDocument();
  });
});
