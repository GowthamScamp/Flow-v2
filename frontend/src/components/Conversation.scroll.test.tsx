import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { forgetSession } from "../lib/modeMemory";
import { useSession, type TimelineItem } from "../store/session";

// Spy on the virtualizer rather than the DOM: jsdom does no layout, so the real
// scroll behaviour is only observable through the calls the component makes.
const virtual = vi.hoisted(() => ({
  render: vi.fn(),
  measure: vi.fn(),
  scrollToIndex: vi.fn(),
}));

vi.mock("@tanstack/react-virtual", () => ({
  useVirtualizer: (options: { count: number }) => {
    virtual.render();
    return {
      getTotalSize: () => options.count * 120,
      getVirtualItems: () =>
        Array.from({ length: options.count }, (_, index) => ({
          index,
          key: index,
          start: index * 120,
          size: 120,
        })),
      measureElement: () => undefined,
      measure: virtual.measure,
      scrollToIndex: virtual.scrollToIndex,
    };
  },
}));

import { Conversation } from "./Conversation";

const PROMPT: TimelineItem = {
  kind: "user",
  id: "u1",
  text: "Explain me about general relativity",
};

function answer(text: string): TimelineItem {
  return { kind: "assistant", id: "a1", text, streaming: true };
}

function stream(text: string) {
  act(() => {
    useSession.setState({ timeline: [PROMPT, answer(text)] });
  });
}

/** jsdom reports every box as zero-sized; give the scroller a real geometry. */
function scrolledUp(element: HTMLElement) {
  Object.defineProperty(element, "scrollHeight", { value: 5000, configurable: true });
  Object.defineProperty(element, "clientHeight", { value: 800, configurable: true });
  Object.defineProperty(element, "scrollTop", { value: 200, configurable: true });
}

describe("Conversation scrolling", () => {
  beforeEach(() => {
    // Scrolling up is remembered per conversation; each test opens it fresh.
    forgetSession("session-1");
    virtual.measure.mockReset();
    virtual.scrollToIndex.mockReset();
    useSession.setState({
      timeline: [PROMPT],
      transportEnabled: true,
      connected: true,
      reconnectAttempt: 0,
      sessionId: "session-1",
      mode: "coding",
      usage: null,
      busy: false,
      stopping: false,
    });
  });

  it("never resets the measurement cache while a turn streams", () => {
    // `measure()` drops every row back to `estimateSize`, which collapses the
    // scroll height mid-gesture and throws the viewport.
    render(<Conversation />);
    stream("General");
    stream("General relativity");

    expect(virtual.measure).not.toHaveBeenCalled();
  });

  it("keeps the conversation shell unchanged when only the existing answer grows", () => {
    render(<Conversation />);
    stream("General");
    virtual.render.mockClear();
    stream("General relativity");
    expect(virtual.render).not.toHaveBeenCalled();
  });

  it("releases the tail once the reader scrolls up", () => {
    const { container } = render(<Conversation />);
    const scroller = container.querySelector(".conversation-scroll");
    expect(scroller).not.toBeNull();
    scrolledUp(scroller as HTMLElement);

    fireEvent.scroll(scroller as HTMLElement);

    expect(screen.getByRole("button", { name: /jump to latest/i })).toBeInTheDocument();
  });

  it("does not drag the reader back when new tokens arrive", () => {
    const { container } = render(<Conversation />);
    const scroller = container.querySelector(".conversation-scroll") as HTMLElement;
    scrolledUp(scroller);
    fireEvent.scroll(scroller);
    virtual.scrollToIndex.mockClear();

    stream("General relativity, continued at length");

    expect(virtual.scrollToIndex).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: /jump to latest/i })).toBeInTheDocument();
  });

  it("does not re-scroll on a render that changed nothing", () => {
    // `useVirtualizer` returns a new object every render. Depending on it makes
    // the follow effect fire on every render, including renders caused by
    // scrolling — which is what re-anchored the viewport mid-gesture.
    const { rerender } = render(<Conversation />);
    stream("General relativity");
    virtual.scrollToIndex.mockClear();

    rerender(<Conversation />);

    expect(virtual.scrollToIndex).not.toHaveBeenCalled();
  });

  it("still follows the tail while pinned to the bottom", () => {
    render(<Conversation />);
    virtual.scrollToIndex.mockClear();

    stream("General relativity");

    expect(virtual.scrollToIndex).toHaveBeenCalled();
  });
});

describe("Conversation announcements", () => {
  beforeEach(() => {
    useSession.setState({
      timeline: [PROMPT],
      transportEnabled: true,
      connected: true,
      reconnectAttempt: 0,
      sessionId: "session-1",
      mode: "coding",
      usage: null,
      busy: false,
      stopping: false,
    });
  });

  /** The polite mirror of the assistant turn, excluding the mode banner. */
  function liveRegion(container: HTMLElement) {
    return container.querySelector(".sr-only[aria-live='polite']");
  }

  it("announces a streaming turn, then its finished text", () => {
    // The virtualized transcript cannot carry `aria-live` itself, so without
    // this mirror a streaming answer is entirely silent to a screen reader.
    const { container } = render(<Conversation />);
    stream("General relativity");

    expect(liveRegion(container)?.textContent).toBe("open Friday is responding…");

    act(() => {
      useSession.setState({
        timeline: [PROMPT, { kind: "assistant", id: "a1", text: "Done.", streaming: false }],
      });
    });

    expect(liveRegion(container)?.textContent).toBe("Done.");
  });

  it("stays silent when an existing conversation is opened", () => {
    // The last answer of a restored conversation was never watched streaming,
    // so reading it aloud on mount would be an unprompted interruption.
    useSession.setState({
      timeline: [
        PROMPT,
        { kind: "assistant", id: "old", text: "Earlier answer.", streaming: false },
      ],
    });

    const { container } = render(<Conversation />);

    expect(liveRegion(container)?.textContent).toBe("");
  });

  it("hides the streaming caret from assistive technology", () => {
    const { container } = render(<Conversation />);
    stream("General");

    const caret = container.querySelector(".caret");
    expect(caret).not.toBeNull();
    expect(caret).toHaveAttribute("aria-hidden");
  });
});
