import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MarkdownMessage } from "./MarkdownMessage";
import { useTheme } from "../store/theme";

describe("MarkdownMessage", () => {
  it("routes numbered citations through the provenance callback", () => {
    const onCitation = vi.fn();
    render(
      <MarkdownMessage
        text="A grounded statement [2]."
        onCitation={onCitation}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: "Open citation 2" }));

    expect(onCitation).toHaveBeenCalledWith(2);
  });

  it("renders unsupported fenced languages as safe plain text", () => {
    useTheme.setState({ theme: "dark" });
    const { container } = render(
      <MarkdownMessage text={"```unsupported-language\n<script>alert('x')</script>\n```"} />
    );

    expect(screen.getByText("<script>alert('x')</script>")).toBeInTheDocument();
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector(".shiki-line")).toBeNull();
  });

  it("scrolls a wide table instead of widening the transcript", () => {
    const { container } = render(
      <MarkdownMessage text={"| a | b |\n| --- | --- |\n| 1 | 2 |"} />
    );

    const table = container.querySelector("table");
    expect(table).not.toBeNull();
    expect(table?.parentElement).toHaveClass("markdown-table-scroll");
  });

  it("keeps a streamed code block highlighted while it grows", async () => {
    // Highlighting is async, so it always describes an older, shorter value.
    // Clearing the tokens on each delta made the block flicker between
    // highlighted and plain for the whole answer.
    useTheme.setState({ theme: "dark" });
    const { container, rerender } = render(
      <MarkdownMessage text={"```python\nx = 1\n```"} />
    );
    // Shiki loads its grammar through a dynamic import, so the first highlight
    // is bounded by module loading rather than by rendering. The default 1s
    // budget is met when this file runs alone but not when the whole suite
    // loads in parallel.
    await waitFor(
      () => expect(container.querySelector(".shiki-line")).not.toBeNull(),
      { timeout: 10_000 }
    );

    rerender(<MarkdownMessage text={"```python\nx = 1\ny = 2\n```"} />);

    // Highlighting survives the delta, and no characters are lost to the
    // prefix/tail split.
    expect(container.querySelector(".shiki-line")).not.toBeNull();
    expect(container.querySelector("code")?.textContent).toBe("x = 1\ny = 2");
  });
});
