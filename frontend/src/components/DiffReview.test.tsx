import { act, fireEvent, render, screen } from "@testing-library/react";
import { EditorView } from "@codemirror/view";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { useTheme } from "../store/theme";
import DiffReview from "./DiffReview";

const text = (label: string) =>
  EditorView.findFromDOM(screen.getByRole("textbox", { name: label }))!.state.doc.toString();
const PROPOSED = "Proposed file, with changes marked";

describe("DiffReview", () => {
  beforeAll(() => {
    // jsdom lays nothing out, and CodeMirror measures text ranges.
    Range.prototype.getClientRects = () => [] as unknown as DOMRectList;
    Range.prototype.getBoundingClientRect = () => new DOMRect();
  });

  it("applies the whole proposal until a change is rejected", () => {
    const onChange = vi.fn();
    render(<DiffReview original={"a\nb\n"} proposed={"a\nB\n"} onChange={onChange} />);
    expect(onChange).toHaveBeenLastCalledWith("a\nB\n");

    const reject = document.querySelector<HTMLButtonElement>('.cm-chunkButtons [name="reject"]')!;
    act(() => void fireEvent.mouseDown(reject));

    expect(onChange).toHaveBeenLastCalledWith("a\nb\n");
  });

  // One step can change several places of a file: each is decided for itself.
  it.each([
    [0, "one\n2\n3\n4\n5\n6\n7\n8\nNINE\n"],
    [1, "ONE\n2\n3\n4\n5\n6\n7\n8\nnine\n"],
  ])("applies the other change when change %i of two is rejected", (rejected, applied) => {
    const onChange = vi.fn();
    const original = "one\n2\n3\n4\n5\n6\n7\n8\nnine\n";
    const proposed = "ONE\n2\n3\n4\n5\n6\n7\n8\nNINE\n";
    render(<DiffReview original={original} proposed={proposed} onChange={onChange} />);
    const rejects = document.querySelectorAll('.cm-chunkButtons [name="reject"]');
    expect(rejects).toHaveLength(2);

    act(() => void fireEvent.mouseDown(rejects[rejected]));

    expect(onChange).toHaveBeenLastCalledWith(applied);
    // What is on screen is what is sent.
    expect(text(PROPOSED)).toBe(applied);
  });

  it("keeps what was decided when the layout changes", () => {
    const onChange = vi.fn();
    render(<DiffReview original={"a\nb\n"} proposed={"a\nB\n"} onChange={onChange} />);
    const reject = document.querySelector<HTMLButtonElement>('.cm-chunkButtons [name="reject"]')!;
    act(() => void fireEvent.mouseDown(reject));
    fireEvent.click(screen.getByRole("button", { name: "Side by side" }));
    expect(text("Proposed file")).toBe("a\nb\n");
  });

  // The new text was reported as what would be applied while the old one
  // stayed on screen: an approval of something nobody had read.
  it("shows a second proposal for the same file, not only applies it", () => {
    const onChange = vi.fn();
    const view = render(<DiffReview original="a" proposed="first" onChange={onChange} />);
    expect(text(PROPOSED)).toBe("first");
    view.rerender(<DiffReview original="a" proposed="second" onChange={onChange} />);
    expect(onChange).toHaveBeenLastCalledWith("second");
    expect(text(PROPOSED)).toBe("second");
  });

  // Its line numbers stayed on a white strip and its caret black.
  it("follows the dark theme, and keeps what was decided when it changes", () => {
    const before = useTheme.getState().theme;
    const dark = () =>
      EditorView.findFromDOM(screen.getByRole("textbox", { name: PROPOSED }))!.state.facet(
        EditorView.darkTheme,
      );
    useTheme.setState({ theme: "light" });
    try {
      render(<DiffReview original={"a\nb\n"} proposed={"a\nB\n"} onChange={vi.fn()} />);
      expect(dark()).toBe(false);
      const reject = document.querySelector<HTMLButtonElement>('.cm-chunkButtons [name="reject"]')!;
      act(() => void fireEvent.mouseDown(reject));
      act(() => useTheme.setState({ theme: "dark" }));
      expect(dark()).toBe(true);
      expect(text(PROPOSED)).toBe("a\nb\n");
    } finally {
      act(() => useTheme.setState({ theme: before }));
    }
  });
});
