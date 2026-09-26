import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useSession } from "../store/session";
import { RuntimePanel } from "./RuntimePanel";

describe("RuntimePanel", () => {
  beforeEach(() => useSession.setState({ timeline: [] }));

  it("uses a single tab stop and activates tabs from the keyboard", () => {
    render(<RuntimePanel onClose={vi.fn()} />);
    const terminal = screen.getByRole("tab", { name: "Terminal" });
    const problems = screen.getByRole("tab", { name: "Problems" });

    expect(terminal).toHaveAttribute("tabindex", "0");
    expect(problems).toHaveAttribute("tabindex", "-1");
    expect(terminal).toHaveAttribute("aria-controls", "runtime-panel-body");
    expect(problems).toHaveAttribute("aria-controls", "runtime-panel-body");
    terminal.focus();
    fireEvent.keyDown(terminal, { key: "ArrowRight" });

    expect(problems).toHaveFocus();
    expect(problems).toHaveAttribute("aria-selected", "true");
    expect(terminal).toHaveAttribute("tabindex", "-1");
    expect(screen.getByRole("tabpanel")).toHaveAttribute(
      "aria-labelledby",
      "runtime-tab-problems"
    );
  });
});
