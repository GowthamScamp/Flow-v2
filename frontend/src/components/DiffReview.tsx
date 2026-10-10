import { useEffect, useRef, useState } from "react";
import { MergeView, unifiedMergeView } from "@codemirror/merge";
import { EditorState, type Extension } from "@codemirror/state";
import { EditorView, lineNumbers } from "@codemirror/view";

type Layout = "unified" | "split";

const BASE: Extension[] = [
  lineNumbers(),
  EditorView.lineWrapping,
  EditorView.contentAttributes.of({ spellcheck: "false" }),
];

const named = (label: string): Extension =>
  EditorView.contentAttributes.of({ "aria-label": label });

/**
 * Review a proposed file change hunk by hunk (5.7).
 *
 * Unified: each change has Accept and Reject. Side by side: each change can be
 * reverted to the current file. Either way `onChange` receives the content
 * that results, which is what gets applied — the agent's whole proposal only
 * when every hunk is kept.
 */
export default function DiffReview({
  original,
  proposed,
  onChange,
}: {
  original: string;
  proposed: string;
  onChange: (content: string) => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const [layout, setLayout] = useState<Layout>("unified");
  // The content under review survives switching layouts.
  const current = useRef(proposed);
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;

  useEffect(() => {
    current.current = proposed;
    onChangeRef.current(proposed);
  }, [proposed]);

  useEffect(() => {
    const parent = host.current;
    if (!parent) return;
    const listener = EditorView.updateListener.of((update) => {
      if (!update.docChanged) return;
      current.current = update.state.doc.toString();
      onChangeRef.current(current.current);
    });
    if (layout === "unified") {
      const view = new EditorView({
        parent,
        state: EditorState.create({
          doc: current.current,
          extensions: [
            ...BASE,
            named("Proposed file, with changes marked"),
            listener,
            unifiedMergeView({
              original,
              mergeControls: true,
              highlightChanges: true,
              gutter: true,
            }),
          ],
        }),
      });
      return () => view.destroy();
    }
    const view = new MergeView({
      parent,
      a: {
        doc: original,
        extensions: [
          ...BASE,
          named("Current file"),
          EditorState.readOnly.of(true),
          EditorView.editable.of(false),
        ],
      },
      b: { doc: current.current, extensions: [...BASE, named("Proposed file"), listener] },
      revertControls: "a-to-b",
      highlightChanges: true,
      gutter: true,
    });
    return () => view.destroy();
  }, [layout, original]);

  return (
    <div className="diff-review">
      <div className="diff-review-bar" role="group" aria-label="Diff layout">
        <button aria-pressed={layout === "unified"} onClick={() => setLayout("unified")}>
          Unified
        </button>
        <button aria-pressed={layout === "split"} onClick={() => setLayout("split")}>
          Side by side
        </button>
        <span>
          {layout === "unified"
            ? "Accept or reject each change; what remains is applied."
            : "Left: the file now. Right: what will be applied; revert a change with its arrow."}
        </span>
      </div>
      <div className="diff-review-host" ref={host} />
    </div>
  );
}
