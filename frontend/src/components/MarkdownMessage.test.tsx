import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MarkdownMessage } from "./MarkdownMessage";
import { useTheme } from "../store/theme";
import * as syntax from "../lib/syntaxHighlight";

describe("MarkdownMessage", () => {
  it("keeps multi-paragraph lists, tables and fenced code intact while streaming", () => {
    const { container } = render(
      <MarkdownMessage
        streaming
        text={
          "Intro.\n\n- First\n\n  continued\n- Second\n\nAfter.\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n\n```unknown\nline\n\nnext\n```\n\nTail"
        }
      />,
    );
    expect(container.querySelectorAll("ul")).toHaveLength(1);
    expect(container.querySelectorAll("li")).toHaveLength(2);
    expect(container.querySelectorAll("table")).toHaveLength(1);
    expect(container.querySelector(".code-block code")?.textContent).toBe("line\n\nnext");
  });

  it("debounces highlighting the live fence without losing arriving text", async () => {
    vi.useFakeTimers();
    const highlight = vi.spyOn(syntax, "highlightCode").mockResolvedValue(null);
    try {
      const { container, rerender } = render(
        <MarkdownMessage streaming text={"```python\nx = 1"} />,
      );
      rerender(<MarkdownMessage streaming text={"```python\nx = 1\ny = 2"} />);
      expect(highlight).not.toHaveBeenCalled();
      expect(container.querySelector("code")?.textContent).toBe("x = 1\ny = 2");
      await act(async () => {
        await vi.advanceTimersByTimeAsync(120);
      });
      expect(highlight).toHaveBeenCalledTimes(1);
      expect(highlight).toHaveBeenCalledWith("x = 1\ny = 2", "python", true);
    } finally {
      highlight.mockRestore();
      vi.useRealTimers();
    }
  });
  it("routes numbered citations through the provenance callback", () => {
    const onCitation = vi.fn();
    render(<MarkdownMessage text="A grounded statement [2]." onCitation={onCitation} />);

    fireEvent.click(screen.getByRole("button", { name: "Open citation 2" }));

    expect(onCitation).toHaveBeenCalledWith(2);
  });

  it("renders unsupported fenced languages as safe plain text", () => {
    useTheme.setState({ theme: "dark" });
    const { container } = render(
      <MarkdownMessage text={"```unsupported-language\n<script>alert('x')</script>\n```"} />,
    );

    expect(screen.getByText("<script>alert('x')</script>")).toBeInTheDocument();
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector(".shiki-line")).toBeNull();
  });

  it("scrolls a wide table instead of widening the transcript", () => {
    const { container } = render(<MarkdownMessage text={"| a | b |\n| --- | --- |\n| 1 | 2 |"} />);

    const table = container.querySelector("table");
    expect(table).not.toBeNull();
    expect(table?.parentElement).toHaveClass("markdown-table-scroll");
  });

  it("keeps a streamed code block highlighted while it grows", async () => {
    // Highlighting is async, so it always describes an older, shorter value.
    // Clearing the tokens on each delta made the block flicker between
    // highlighted and plain for the whole answer.
    useTheme.setState({ theme: "dark" });
    const { container, rerender } = render(<MarkdownMessage text={"```python\nx = 1\n```"} />);
    // Shiki loads its grammar through a dynamic import, so the first highlight
    // is bounded by module loading rather than by rendering. The default 1s
    // budget is met when this file runs alone but not when the whole suite
    // loads in parallel.
    await waitFor(() => expect(container.querySelector(".shiki-line")).not.toBeNull(), {
      timeout: 10_000,
    });

    rerender(<MarkdownMessage text={"```python\nx = 1\ny = 2\n```"} />);

    // Highlighting survives the delta, and no characters are lost to the
    // prefix/tail split.
    expect(container.querySelector(".shiki-line")).not.toBeNull();
    expect(container.querySelector("code")?.textContent).toBe("x = 1\ny = 2");
  });
});
