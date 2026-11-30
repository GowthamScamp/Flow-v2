import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { onNewItemRequest, type StartKind } from "../../lib/modeMemory";
import { useResearchRun } from "../../store/researchRun";
import { useSession } from "../../store/session";
import { ResearchChip } from "./ResearchChip";

describe("ResearchChip", () => {
  const requested = vi.fn<(kind: StartKind | undefined) => void>();
  let stop: () => void = () => undefined;

  beforeEach(() => {
    requested.mockReset();
    stop = onNewItemRequest(requested);
    useResearchRun.setState({ mode: null, format: null });
    useSession.setState({ mode: "work", sessionId: null, timeline: [] });
  });

  afterEach(() => stop());

  function open(name: RegExp) {
    fireEvent.click(screen.getByRole("button", { name }));
    return screen.getByRole("menu", { name: "Research" });
  }

  it("is Off in a Work task and offers Standard and Deep", () => {
    render(<ResearchChip />);
    const menu = open(/^Research: Off$/);
    expect([...menu.querySelectorAll(".menu-item-label")].map((item) => item.textContent)).toEqual([
      "Off",
      "Standard",
      "Deep",
    ]);
  });

  it("turns research on for a new task, at the depth chosen", () => {
    render(<ResearchChip />);
    open(/^Research: Off$/);
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Deep/ }));

    expect(useResearchRun.getState().mode).toBe("deep");
    expect(requested).toHaveBeenCalledWith("research");
  });

  it("says a task under way is left for a new one", () => {
    useSession.setState({ sessionId: "s1" });
    render(<ResearchChip />);
    open(/^Research: Off$/);
    expect(screen.getByRole("menuitemradio", { name: /^Standard/ })).toHaveTextContent(
      "Starts a new task.",
    );
  });

  it("shows the depth in a research task, changes it in place, and Off leaves research", () => {
    useSession.setState({ mode: "research" });
    useResearchRun.setState({ mode: "standard" });
    render(<ResearchChip />);

    open(/^Research: Standard$/);
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Deep/ }));
    expect(useResearchRun.getState().mode).toBe("deep");
    expect(requested).not.toHaveBeenCalled();

    open(/^Research: Deep$/);
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Off/ }));
    expect(requested).toHaveBeenCalledWith("work");
  });

  it("is not shown in Code", () => {
    useSession.setState({ mode: "coding" });
    const { container } = render(<ResearchChip />);
    expect(container).toBeEmptyDOMElement();
  });
});
