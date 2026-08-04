import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useSession } from "../store/session";
import { Composer } from "./Composer";

describe("Composer", () => {
  const sendPrompt = vi.fn();

  beforeEach(() => {
    sendPrompt.mockReset();
    sendPrompt.mockReturnValue(true);
    useSession.setState({
      connected: true,
      busy: false,
      stopping: false,
      sendPrompt,
    });
  });

  /**
   * The prompt box grew from `rows={1}` and never again: a two-line prompt was
   * read through a one-line slot with its own scrollbar, so you could not see
   * the sentence you were writing. jsdom reports `scrollHeight` as 0, so the
   * measurement the component depends on is stubbed here — one line per newline,
   * which is what a real layout would report for hard-wrapped text.
   */
  function stubMeasuredHeight(lineHeight = 24, padding = 20, cssFloor = 0) {
    const descriptor = Object.getOwnPropertyDescriptor(
      HTMLElement.prototype,
      "scrollHeight"
    );
    Object.defineProperty(HTMLTextAreaElement.prototype, "scrollHeight", {
      configurable: true,
      get(this: HTMLTextAreaElement) {
        // Faithful to the browser: `scrollHeight` is the content height *or* the
        // current box height, whichever is larger. Modelling only the content
        // would make this stub agree with a component that forgot to reset
        // `height` to `auto` first — and that omission is exactly what stops the
        // box shrinking again.
        const content = this.value.split("\n").length * lineHeight + padding;
        const current = Number.parseFloat(this.style.height);
        const box = Number.isNaN(current) ? 0 : current;
        // `cssFloor` stands in for a `min-height`/`rows` floor: it applies only
        // while the element has no explicit height of its own, which is why
        // measuring from an explicit `0px` escapes it and `auto` does not.
        const floor = this.style.height === "0px" ? 0 : cssFloor;
        return Math.max(content, box, floor);
      },
    });
    return () => {
      Reflect.deleteProperty(HTMLTextAreaElement.prototype, "scrollHeight");
      if (descriptor) {
        Object.defineProperty(HTMLElement.prototype, "scrollHeight", descriptor);
      }
    };
  }

  it("grows to fit a multi-line prompt and shrinks back", () => {
    const restore = stubMeasuredHeight();
    try {
      render(<Composer />);
      const input = screen.getByPlaceholderText(
        "Ask, @file, or use /commands…"
      ) as HTMLTextAreaElement;

      expect(input.style.height).toBe("44px");

      fireEvent.change(input, { target: { value: "one\ntwo\nthree\nfour" } });
      expect(input.style.height).toBe("116px");

      fireEvent.change(input, { target: { value: "one" } });
      expect(input.style.height).toBe("44px");
    } finally {
      restore();
    }
  });

  it("rests at one line when empty, whatever the CSS floor would allow", () => {
    // The regression this exists for: an *empty* composer rendered as a slab
    // several hundred pixels tall. `scrollHeight` never reports less than the
    // element's own padding box, so a CSS floor holding that box open makes an
    // empty field measure its way straight to the ceiling. The stub reproduces
    // exactly that — a floor far taller than one line — and the component must
    // still come out at one line.
    const restore = stubMeasuredHeight(24, 20, 320);
    try {
      render(<Composer />);
      const input = screen.getByPlaceholderText(
        "Ask, @file, or use /commands…"
      ) as HTMLTextAreaElement;

      expect(input.style.height).toBe("44px");
    } finally {
      restore();
    }
  });

  it("re-measures after the frame settles, so a bad first reading does not stick", async () => {
    // The shipped failure: at mount the composer is measured before the
    // resizable panels have taken their sizes, the reading is far too large, it
    // clamps to the ceiling, and nothing ever re-measures because an untouched
    // prompt never changes its text. Here the first reading is deliberately
    // wrong and only later readings are honest.
    let firstReadingTaken = false;
    const descriptor = Object.getOwnPropertyDescriptor(
      HTMLElement.prototype,
      "scrollHeight"
    );
    Object.defineProperty(HTMLTextAreaElement.prototype, "scrollHeight", {
      configurable: true,
      get(this: HTMLTextAreaElement) {
        if (!firstReadingTaken) {
          firstReadingTaken = true;
          return 9_999;
        }
        return this.value.split("\n").length * 24 + 20;
      },
    });

    try {
      render(<Composer />);
      const input = screen.getByPlaceholderText(
        "Ask, @file, or use /commands…"
      ) as HTMLTextAreaElement;

      expect(input.style.height).toBe("216px");
      await waitFor(() => expect(input.style.height).toBe("44px"));
    } finally {
      Reflect.deleteProperty(HTMLTextAreaElement.prototype, "scrollHeight");
      if (descriptor) {
        Object.defineProperty(HTMLElement.prototype, "scrollHeight", descriptor);
      }
    }
  });

  it("stops growing at the ceiling and only then scrolls", () => {
    const restore = stubMeasuredHeight();
    try {
      render(<Composer />);
      const input = screen.getByPlaceholderText(
        "Ask, @file, or use /commands…"
      ) as HTMLTextAreaElement;

      expect(input.style.overflowY).toBe("hidden");

      fireEvent.change(input, {
        target: { value: Array.from({ length: 40 }, (_, i) => `line ${i}`).join("\n") },
      });

      expect(input.style.height).toBe("216px");
      expect(input.style.overflowY).toBe("auto");
    } finally {
      restore();
    }
  });

  it("does not submit an unfinished IME composition", () => {
    render(<Composer />);
    const input = screen.getByPlaceholderText("Ask, @file, or use /commands…");
    fireEvent.change(input, { target: { value: "編集中" } });
    fireEvent.keyDown(input, { key: "Enter", isComposing: true });
    expect(sendPrompt).not.toHaveBeenCalled();

    fireEvent.keyDown(input, { key: "Enter", isComposing: false });
    expect(sendPrompt).toHaveBeenCalledWith("編集中");
  });

  it("expands supported slash commands before sending", () => {
    render(<Composer />);
    const input = screen.getByPlaceholderText("Ask, @file, or use /commands…");
    fireEvent.change(input, { target: { value: "/test provider adapters" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(sendPrompt).toHaveBeenCalledWith(
      "Run the appropriate repository tests for provider adapters, diagnose failures, and report the exact results."
    );
  });

  it("preserves the draft when the socket rejects the send", async () => {
    sendPrompt.mockReturnValue(false);
    render(<Composer />);
    const input = screen.getByPlaceholderText("Ask, @file, or use /commands…");
    fireEvent.change(input, { target: { value: "keep this draft" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    expect(input).toHaveValue("keep this draft");
    await waitFor(() =>
      expect(screen.getByText(/draft is preserved/i)).toBeInTheDocument()
    );
  });

  it("states what Enter does, rather than leaving it to be discovered", () => {
    // Enter sends. That is a surprising thing to learn by accident with a half
    // written prompt on screen, and `.composer-hint` was styled but never
    // rendered — so nothing said so anywhere in the interface.
    const { container } = render(<Composer />);
    const hint = container.querySelector(".composer-hint");

    expect(hint).not.toBeNull();
    expect(hint).toHaveTextContent(/Enter.*send/i);
    expect(hint).toHaveTextContent(/Shift.*new line/i);
  });
});
