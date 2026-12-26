import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { onNewItemRequest } from "../../lib/modeMemory";
import { useResearchRun } from "../../store/researchRun";
import { useSession } from "../../store/session";
import { Composer } from "../Composer";
import { ResearchChip } from "./ResearchChip";

const setResearch = vi.fn(async () => true);

describe("ResearchChip", () => {
  beforeEach(() => {
    localStorage.clear();
    setResearch.mockClear();
    useResearchRun.setState({ mode: null, format: null });
    useSession.setState({
      mode: "work",
      sessionId: "s1",
      timeline: [{ kind: "user", id: "u1", text: "Hello" }],
      busy: false,
      submitting: false,
      setResearch,
    });
  });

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

  it("turns research on in the same task, at the depth chosen", () => {
    const newItem = vi.fn();
    const stop = onNewItemRequest(newItem);
    render(<ResearchChip />);
    const menu = open(/^Research: Off$/);
    // Nothing starts over, so nothing says that it would.
    expect(menu).not.toHaveTextContent(/new task|stay here/i);
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Deep/ }));

    expect(useResearchRun.getState().mode).toBe("deep");
    expect(setResearch).toHaveBeenCalledExactlyOnceWith(true);
    expect(newItem).not.toHaveBeenCalled();
    stop();
  });

  it("changes the depth of a task that researches", () => {
    useSession.setState({ mode: "research" });
    useResearchRun.setState({ mode: "standard" });
    render(<ResearchChip />);

    open(/^Research: Standard$/);
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Deep/ }));
    expect(useResearchRun.getState().mode).toBe("deep");
    expect(screen.getByRole("button", { name: /^Research: Deep$/ })).toHaveFocus();
  });

  it("turns research off, and leaves the focus in the box as it goes", async () => {
    useSession.setState({ mode: "research" });
    setResearch.mockImplementationOnce(async () => {
      useSession.setState({ mode: "work" });
      return true;
    });
    render(<Composer />);

    open(/^Research: Standard$/);
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Off/ }));
    expect(setResearch).toHaveBeenCalledExactlyOnceWith(false);
    expect(screen.queryByRole("button", { name: /^Research:/ })).toBeNull();
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Message" })).toHaveFocus());
  });

  it("is not shown in Code", () => {
    useSession.setState({ mode: "coding" });
    const { container } = render(<ResearchChip />);
    expect(container).toBeEmptyDOMElement();
  });
});
