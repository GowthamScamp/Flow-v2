import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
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

/**
 * jsdom does no layout. Give the scroller a real geometry and record every
 * offset the component writes, which is how following the tail is observable.
 */
function geometry(element: HTMLElement, initialTop: number) {
  let top = initialTop;
  const writes: number[] = [];
  Object.defineProperty(element, "scrollHeight", { value: 5000, configurable: true });
  Object.defineProperty(element, "clientHeight", { value: 800, configurable: true });
  Object.defineProperty(element, "clientWidth", { value: 600, configurable: true });
  Object.defineProperty(element, "scrollTop", {
    configurable: true,
    get: () => top,
    set: (value: number) => {
      top = value;
      writes.push(value);
    },
  });
  element.scrollTo = ((options: ScrollToOptions) => {
    top = Number(options.top ?? top);
    writes.push(top);
  }) as typeof element.scrollTo;
  return {
    writes,
    /** The reader's own scroll: moves the offset and fires the event. */
    scrollTo(next: number) {
      top = next;
      fireEvent.scroll(element);
    },
  };
}

const END = 5000 - 800;

let frames: FrameRequestCallback[] = [];
function flushFrames() {
  const pending = frames;
  frames = [];
  for (const frame of pending) frame(0);
}

function mount() {
  const view = render(<Conversation />);
  const scroller = view.container.querySelector(".conversation-scroll") as HTMLElement;
  expect(scroller).not.toBeNull();
  return { view, scroller };
}

describe("Conversation scrolling", () => {
  beforeEach(() => {
    // Scrolling up is remembered per conversation; each test opens it fresh.
    forgetSession("session-1");
    virtual.measure.mockReset();
    virtual.scrollToIndex.mockReset();
    frames = [];
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => {
      frames.push(callback);
      return frames.length;
    });
    vi.spyOn(window, "cancelAnimationFrame").mockImplementation(() => undefined);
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

  afterEach(() => {
    vi.restoreAllMocks();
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

  it("still follows the tail while pinned to the bottom", () => {
    const { scroller } = mount();
    const box = geometry(scroller, END);

    stream("General relativity");
    flushFrames();
    // The answer grew; the end moved with it.
    Object.defineProperty(scroller, "scrollHeight", { value: 5600, configurable: true });
    stream("General relativity, continued");
    flushFrames();

    expect(box.writes.at(-1)).toBe(5600 - 800);
    // Never through the virtualizer: its multi-frame re-anchoring is what
    // cancelled the reader's wheel scroll.
    expect(virtual.scrollToIndex).not.toHaveBeenCalled();
  });

  it("lets a reader a few pixels from the end scroll back mid-answer", () => {
    // The bug: within 96 px of the end the view still counted as "following",
    // and every token pulled it back before a wheel flick could get further.
    const { scroller } = mount();
    const box = geometry(scroller, END - 20);

    fireEvent.wheel(scroller, { deltaY: -40 });
    box.writes.length = 0;
    stream("General relativity, continued at length");
    flushFrames();

    expect(box.writes).toEqual([]);
    expect(screen.getByRole("button", { name: /jump to latest/i })).toBeInTheDocument();
  });

  it("releases the tail on Page Up, a touch drag and the scrollbar", () => {
    for (const release of [
      (scroller: HTMLElement) => fireEvent.keyDown(scroller, { key: "PageUp" }),
      (scroller: HTMLElement) => {
        // Built by hand: jsdom's TouchEvent cannot be given a touch list.
        for (const [type, clientY] of [
          ["touchstart", 100],
          ["touchmove", 160],
        ] as const) {
          const touch = new Event(type, { bubbles: true });
          Object.defineProperty(touch, "touches", { value: [{ clientY }] });
          scroller.dispatchEvent(touch);
        }
      },
      (scroller: HTMLElement) => {
        const down = new MouseEvent("pointerdown", { bubbles: true });
        Object.defineProperty(down, "offsetX", { value: 605 });
        scroller.dispatchEvent(down);
      },
    ]) {
      const { view, scroller } = mount();
      geometry(scroller, END);
      act(() => release(scroller));
      expect(screen.getByRole("button", { name: /jump to latest/i })).toBeInTheDocument();
      view.unmount();
    }
  });

  it("releases the tail when the view moves back some other way", () => {
    const { scroller } = mount();
    const box = geometry(scroller, END);
    box.scrollTo(END);

    box.scrollTo(END - 300);

    expect(screen.getByRole("button", { name: /jump to latest/i })).toBeInTheDocument();
  });

  it("keeps following when a shrinking row clamps the offset", () => {
    // A thinking card collapses as the answer starts: the end moves up and the
    // browser clamps the offset to it. The view is still at the end.
    const { scroller } = mount();
    const box = geometry(scroller, END);
    box.scrollTo(END);
    Object.defineProperty(scroller, "scrollHeight", { value: 4700, configurable: true });

    box.scrollTo(4700 - 800);

    expect(screen.queryByRole("button", { name: /jump to latest/i })).toBeNull();
  });

  it("follows again once the reader is back at the end", () => {
    const { scroller } = mount();
    const box = geometry(scroller, END);
    fireEvent.wheel(scroller, { deltaY: -120 });
    box.scrollTo(END - 900);
    expect(screen.getByRole("button", { name: /jump to latest/i })).toBeInTheDocument();

    box.scrollTo(END);

    expect(screen.queryByRole("button", { name: /jump to latest/i })).toBeNull();
    box.writes.length = 0;
    Object.defineProperty(scroller, "scrollHeight", { value: 5400, configurable: true });
    stream("More of the answer");
    flushFrames();
    expect(box.writes.at(-1)).toBe(5400 - 800);
  });

  it("does not re-scroll on a render that changed nothing", () => {
    // `useVirtualizer` returns a new object every render. Depending on it made
    // the follow effect fire on every render, including renders caused by
    // scrolling -- which is what re-anchored the viewport mid-gesture.
    const { view, scroller } = mount();
    const box = geometry(scroller, END);
    stream("General relativity");
    flushFrames();
    box.writes.length = 0;

    view.rerender(<Conversation />);
    flushFrames();

    expect(box.writes).toEqual([]);
  });

  it("jumps back to the latest output and follows it", () => {
    const { scroller } = mount();
    const box = geometry(scroller, END - 900);
    fireEvent.wheel(scroller, { deltaY: -120 });

    fireEvent.click(screen.getByRole("button", { name: /jump to latest/i }));

    expect(box.writes.at(-1)).toBe(END);
    expect(screen.queryByRole("button", { name: /jump to latest/i })).toBeNull();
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

    expect(liveRegion(container)?.textContent).toBe("Flow is responding…");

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
    // Drawn by the style sheet: the character it was looked like a missing letter.
    expect(caret?.textContent).toBe("");
  });

  it("shows a message sent meanwhile below the answer, as waiting", () => {
    const { container } = render(<Conversation />);
    stream("General");
    expect(screen.queryByText("Waiting: Flow answers this next")).toBeNull();

    act(() => {
      useSession.setState({ waitingMessages: [{ id: "w1", text: "In metres", own: true }] });
    });

    const note = screen.getByText("Waiting: Flow answers this next");
    const answer = container.querySelector(".assistant-message") as HTMLElement;
    expect(screen.getByText("In metres")).toBeInTheDocument();
    expect(answer.compareDocumentPosition(note)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });
});
