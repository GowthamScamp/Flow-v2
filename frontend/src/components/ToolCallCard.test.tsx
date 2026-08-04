import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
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
      />
    );

    expect(await screen.findByText("live output")).toBeInTheDocument();
    expect(screen.getByText(/PASS src\/example\.test\.ts/)).toBeInTheDocument();
    expect(screen.getByRole("button")).toHaveAttribute("aria-expanded", "true");
  });
});
