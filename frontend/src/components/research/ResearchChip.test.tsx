import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { onNewItemRequest, type StartKind } from "../../lib/modeMemory";
import { useComposer } from "../../store/composer";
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

  it("takes the question being written along, on and off again", () => {
    localStorage.clear();
    useComposer.setState({ context: "draft:work", draft: "", files: {}, notice: null });
    useComposer.getState().setDraft("How do tides work?");
    render(<ResearchChip />);
    open(/^Research: Off$/);
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Standard/ }));

    expect(useComposer.getState().draft).toBe("");
    act(() => {
      useComposer.getState().setContext("draft:research");
      useSession.setState({ mode: "research" });
    });
    expect(useComposer.getState().draft).toBe("How do tides work?");

    open(/^Research: Standard$/);
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Off/ }));
    act(() => useComposer.getState().setContext("draft:work"));
    expect(useComposer.getState().draft).toBe("How do tides work?");
    expect(useComposer.getState().notice).toBeNull();
  });

  it("loses neither text when the other new task's box has a draft of its own", () => {
    localStorage.clear();
    useComposer.setState({ context: "draft:research", draft: "", files: {}, notice: null });
    useComposer.getState().setDraft("An older research question");
    useComposer.getState().setContext("draft:work");
    useComposer.getState().setDraft("How do tides work?");
    render(<ResearchChip />);
    open(/^Research: Off$/);
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Standard/ }));
    act(() => {
      useComposer.getState().setContext("draft:research");
      useSession.setState({ mode: "research" });
    });
    expect(useComposer.getState().draft).toBe("How do tides work?");
    // The older one waits in the box this text came from.
    act(() => useComposer.getState().setContext("draft:work"));
    expect(useComposer.getState().draft).toBe("An older research question");

    // Switched back, the two trade places again.
    act(() => useComposer.getState().setContext("draft:research"));
    open(/^Research: Standard$/);
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Off/ }));
    act(() => useComposer.getState().setContext("draft:work"));
    expect(useComposer.getState().draft).toBe("How do tides work?");
    act(() => useComposer.getState().setContext("draft:research"));
    expect(useComposer.getState().draft).toBe("An older research question");
  });

  it("keeps an older draft below the text that comes from a task under way", () => {
    localStorage.clear();
    useComposer.setState({ context: "draft:research", draft: "", files: {}, notice: null });
    useComposer.getState().setDraft("An older research question");
    useComposer.getState().setContext("session:s1");
    useComposer.getState().setDraft("How do tides work?");
    useSession.setState({ sessionId: "s1" });
    render(<ResearchChip />);
    open(/^Research: Off$/);
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Standard/ }));
    // Nothing of another task's turns up in this one.
    expect(useComposer.getState().draft).toBe("");
    act(() => useComposer.getState().setContext("draft:research"));
    expect(useComposer.getState().draft).toBe("How do tides work?\n\nAn older research question");
  });

  it("says before and after that attached files cannot come", () => {
    const attached = {
      id: "a1",
      filename: "notes.md",
      media_type: "text/plain",
      kind: "text" as const,
      byte_size: 4,
    };
    useComposer.setState({
      context: "session:s1",
      draft: "",
      files: { "session:s1": [attached] },
      notice: null,
    });
    useSession.setState({ sessionId: "s1" });
    render(<ResearchChip />);
    open(/^Research: Off$/);
    const standard = screen.getByRole("menuitemradio", { name: /^Standard/ });
    expect(standard).toHaveTextContent("attached files stay here");
    fireEvent.click(standard);
    expect(useComposer.getState().notice).toMatch(/Attach them again/);
    // They are still in the task they belong to.
    expect(useComposer.getState().files["session:s1"]).toHaveLength(1);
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
