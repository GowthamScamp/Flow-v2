import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MarkdownMessage } from "./MarkdownMessage";
import { useTheme } from "../store/theme";
import * as syntax from "../lib/syntaxHighlight";

describe("MarkdownMessage", () => {
  it("lets a list, a quote and a table run the way their words do, and code left to right", () => {
    const { container } = render(
      <MarkdownMessage
        text={
          "3. ثبّت `npm test` أولا\n4. ثم\n\n> اقتباس\n\n| أ | ب |\n| --- | --- |\n| 1 | 2 |\n\n```text\nnpm test\n```"
        }
      />,
    );

    for (const tag of ["ol", "blockquote", "table"]) {
      expect(container.querySelector(tag)).toHaveAttribute("dir", "auto");
    }
    // Its own first number is kept.
    expect(container.querySelector("ol")).toHaveAttribute("start", "3");
    // With a direction of its own, code does not decide the text around it.
    expect(container.querySelector("li code")).toHaveAttribute("dir", "ltr");
    expect(container.querySelector(".code-block")).toHaveAttribute("dir", "ltr");
  });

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
    useTheme.setState({ theme: "dark" });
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

  it("rests between highlights of a long block while it is written", async () => {
    vi.useFakeTimers();
    const highlight = vi.spyOn(syntax, "highlightCode").mockResolvedValue(null);
    const wait = (ms: number) =>
      act(async () => {
        await vi.advanceTimersByTimeAsync(ms);
      });
    try {
      const long = "x = 1\n".repeat(2_000);
      const { rerender } = render(<MarkdownMessage streaming text={`\`\`\`python\n${long}`} />);
      await wait(120);
      expect(highlight).toHaveBeenCalledTimes(1);
      // A word every 200 ms, as a model on a CPU writes: 12,000 characters rest 1.2 s.
      for (let word = 1; word <= 5; word += 1) {
        rerender(<MarkdownMessage streaming text={`\`\`\`python\n${long}${"y ".repeat(word)}`} />);
        await wait(200);
      }
      expect(highlight).toHaveBeenCalledTimes(1);
      await wait(1_000);
      expect(highlight).toHaveBeenCalledTimes(2);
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

  it("leaves numbers in code and in links alone", () => {
    const { container } = render(
      <MarkdownMessage
        text={"Use `rows[0]` as in [2](https://example.com/two), see [1].\n\n```js\na[3]\n```"}
        onCitation={vi.fn()}
      />,
    );
    expect(screen.getAllByRole("button", { name: /Open citation/ })).toHaveLength(1);
    expect(container.querySelector("p code")?.textContent).toBe("rows[0]");
    expect(screen.getByRole("link", { name: "2" })).toHaveAttribute(
      "href",
      "https://example.com/two",
    );
  });

  it("never fetches a picture a model names; it links to it", () => {
    const { container } = render(
      <MarkdownMessage text={"![chart](https://example.com/c.png?q=private) ![x](file:///c:/a)"} />,
    );
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByRole("link", { name: "Image: chart" })).toBeInTheDocument();
    expect(screen.getByText("Image: x").tagName).toBe("SPAN");
  });

  it("shows the source of a diagram that cannot be drawn", async () => {
    vi.doMock("mermaid", () => ({
      default: {
        initialize: vi.fn(),
        render: vi.fn(async () => {
          throw new Error("Parse error");
        }),
      },
    }));
    render(<MarkdownMessage text={"```mermaid\ngraph TD; A--\n```"} />);
    // The diagram component loads on first use: about 0.8 s alone, more in the suite.
    expect(
      await screen.findByText(/could not be drawn/, {}, { timeout: 10_000 }),
    ).toBeInTheDocument();
    expect(screen.getByText("graph TD; A--")).toBeInTheDocument();
    vi.doUnmock("mermaid");
  });

  it("draws with a layout the build contains", async () => {
    const initialize = vi.fn();
    vi.doMock("mermaid", () => ({
      default: { initialize, render: vi.fn(async () => ({ svg: "<svg/>" })) },
    }));
    render(<MarkdownMessage text={"```mermaid\ngraph TD; A-->B\n```"} />);
    expect(await screen.findByRole("img", { name: "Diagram" })).toBeInTheDocument();
    expect(initialize).toHaveBeenCalledWith(
      expect.objectContaining({
        layout: "dagre",
        secure: expect.arrayContaining(["layout", "securityLevel"]) as string[],
      }),
    );
    vi.doUnmock("mermaid");
  });

  it("shows a diagram at the size it was drawn", async () => {
    const svg =
      '<svg id="m" width="100%" xmlns="http://www.w3.org/2000/svg" viewBox="-8 -8 141.5 174" style="max-width: 141.5px;"></svg>';
    vi.doMock("mermaid", () => ({
      default: { initialize: vi.fn(), render: vi.fn(async () => ({ svg })) },
    }));
    render(<MarkdownMessage text={"```mermaid\ngraph TD; A-->B\n```"} />);
    expect(await screen.findByRole("img", { name: "Diagram" })).toHaveStyle({ width: "142px" });
    vi.doUnmock("mermaid");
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

  it("recolours a code block when the theme changes", async () => {
    // It was drawn for a dark page always, black on a light one.
    const firstColour = () =>
      (container.querySelector(".shiki-line span") as HTMLElement | null)?.style.color;
    useTheme.setState({ theme: "dark" });
    const { container } = render(<MarkdownMessage text={"```python\n# weighted sum\n```"} />);
    await waitFor(() => expect(firstColour()).toBe("rgb(139, 148, 158)"), { timeout: 10_000 });

    act(() => useTheme.setState({ theme: "light" }));

    await waitFor(() => expect(firstColour()).toBe("rgb(106, 115, 125)"), { timeout: 10_000 });
  });
});
