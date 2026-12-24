import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { undo } from "@codemirror/commands";
import { EditorView } from "@codemirror/view";
import { useState } from "react";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { CodeEditor } from "./CodeEditor";

/** The CodeMirror view behind the editor on screen. */
function view(): EditorView {
  const found = EditorView.findFromDOM(document.querySelector<HTMLElement>(".cm-editor")!);
  if (!found) throw new Error("no editor");
  return found;
}

const FILES: Record<string, string> = { "a.txt": "text of a", "b.txt": "one\ntwo\nthree\nfour" };

function TwoFiles({ onChange }: { onChange: (path: string, value: string) => void }) {
  const [path, setPath] = useState("a.txt");
  return (
    <>
      <button onClick={() => setPath("b.txt")}>b</button>
      <CodeEditor
        path={path}
        value={FILES[path]}
        onChange={(value) => onChange(path, value)}
        onSave={vi.fn()}
      />
    </>
  );
}

describe("CodeEditor", () => {
  beforeAll(() => {
    // jsdom lays nothing out, and CodeMirror measures text ranges.
    Range.prototype.getClientRects = () => [] as unknown as DOMRectList;
    Range.prototype.getBoundingClientRect = () => new DOMRect();
  });

  it("names the text box after its file", async () => {
    render(<CodeEditor path="src/a.ts" value="x" onChange={vi.fn()} onSave={vi.fn()} />);
    expect(await screen.findByRole("textbox", { name: "Edit src/a.ts" })).toBeInTheDocument();
  });

  // One editor served every tab, so undo after changing tabs went back to the
  // previous file's text, and saving wrote it into this one.
  it("cannot undo its way into another file's text", async () => {
    const onChange = vi.fn();
    render(<TwoFiles onChange={onChange} />);
    expect(view().state.doc.toString()).toBe("text of a");

    fireEvent.click(screen.getByText("b"));
    await waitFor(() => expect(view().state.doc.toString()).toBe(FILES["b.txt"]));
    act(() => void undo(view()));

    expect(view().state.doc.toString()).toBe(FILES["b.txt"]);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("puts the cursor on the line it was asked to show, once", async () => {
    const onRevealed = vi.fn();
    render(
      <CodeEditor
        path="b.txt"
        value={FILES["b.txt"]}
        onChange={vi.fn()}
        onSave={vi.fn()}
        reveal={{ line: 3, nonce: 1 }}
        onRevealed={onRevealed}
      />,
    );
    await waitFor(() => expect(onRevealed).toHaveBeenCalledTimes(1));
    expect(view().state.doc.lineAt(view().state.selection.main.head).number).toBe(3);
  });

  it("goes to the last line when asked for one past the end", async () => {
    const onRevealed = vi.fn();
    render(
      <CodeEditor
        path="b.txt"
        documentKey="short"
        value={FILES["b.txt"]}
        onChange={vi.fn()}
        onSave={vi.fn()}
        reveal={{ line: 900, nonce: 1 }}
        onRevealed={onRevealed}
      />,
    );
    await waitFor(() => expect(onRevealed).toHaveBeenCalled());
    expect(view().state.doc.lineAt(view().state.selection.main.head).number).toBe(4);
  });
});
