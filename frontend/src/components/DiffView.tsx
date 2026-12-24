import { useMemo, useState } from "react";
import { Columns2, Rows3 } from "lucide-react";

type LineKind = "add" | "del" | "hunk" | "meta" | "context";
type ViewMode = "unified" | "split";

interface DiffRow {
  text: string;
  kind: LineKind;
  /** The line's number in the file: before the change for a removed line, after it otherwise. */
  number: number | null;
}

/**
 * Each line's kind and place in the file. The `---` and `+++` headers only come
 * before a file's first `@@`: inside a hunk, a removed SQL comment or a removed
 * Markdown rule also starts with `---`, and it is a change, not a header.
 */
function parse(diff: string): DiffRow[] {
  let inHunk = false;
  let before = 0;
  let after = 0;
  const lines = diff.replace(/\n$/, "").split("\n");
  return lines.map((text, index) => {
    const hunk = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(text);
    if (hunk) {
      inHunk = true;
      before = Number(hunk[1]);
      after = Number(hunk[2]);
      return { text, kind: "hunk", number: null };
    }
    const nextFile = text.startsWith("--- ") && lines[index + 1]?.startsWith("+++ ");
    if (nextFile && /^@@ /.test(lines[index + 2] ?? "")) inHunk = false;
    // "\\ No newline at end of file", and the note where a long diff was cut.
    if (!inHunk || (text && !/^[ +-]/.test(text))) return { text, kind: "meta", number: null };
    if (text.startsWith("+")) return { text, kind: "add", number: after++ };
    if (text.startsWith("-")) return { text, kind: "del", number: before++ };
    before += 1;
    return { text, kind: "context", number: after++ };
  });
}

export function DiffView({ diff }: { diff: string }) {
  const [view, setView] = useState<ViewMode>("unified");
  const lines = useMemo(() => parse(diff), [diff]);
  const added = lines.filter((line) => line.kind === "add").length;
  const removed = lines.filter((line) => line.kind === "del").length;
  const split = useMemo(() => splitRows(lines), [lines]);

  return (
    <div className="diff-view">
      <header>
        <span className="diff-added">+{added}</span>
        <span className="diff-removed">−{removed}</span>
        <div className="diff-mode" role="group" aria-label="Diff layout">
          <button
            className={view === "unified" ? "active" : ""}
            aria-pressed={view === "unified"}
            onClick={() => setView("unified")}
          >
            <Rows3 aria-hidden size={11} /> Unified
          </button>
          <button
            className={view === "split" ? "active" : ""}
            aria-pressed={view === "split"}
            onClick={() => setView("split")}
          >
            <Columns2 aria-hidden size={11} /> Side by side
          </button>
        </div>
      </header>
      {view === "unified" ? (
        <div className="diff-unified" role="region" aria-label="Unified file diff">
          {lines.map((line, index) => (
            <div key={index} className={`diff-line ${line.kind}`}>
              <span>{line.number}</span>
              <code>{line.text || " "}</code>
            </div>
          ))}
        </div>
      ) : (
        <div className="diff-split" role="region" aria-label="Side-by-side file diff">
          {split.map((row, index) =>
            row.kind === "hunk" || row.kind === "meta" ? (
              <div className={`diff-span ${row.kind}`} key={index}>
                {row.left || row.right || " "}
              </div>
            ) : (
              <div className="diff-pair" key={index}>
                <code className={row.leftKind}>{row.left || " "}</code>
                <code className={row.rightKind}>{row.right || " "}</code>
              </div>
            ),
          )}
        </div>
      )}
    </div>
  );
}

interface SplitRow {
  left: string;
  right: string;
  leftKind: LineKind;
  rightKind: LineKind;
  kind?: "hunk" | "meta";
}

function splitRows(lines: DiffRow[]): SplitRow[] {
  const rows: SplitRow[] = [];
  let index = 0;
  while (index < lines.length) {
    const { text, kind } = lines[index];
    if (kind === "meta" || kind === "hunk") {
      rows.push({ left: text, right: text, leftKind: kind, rightKind: kind, kind });
      index += 1;
      continue;
    }
    if (kind === "del") {
      const deleted: string[] = [];
      const added: string[] = [];
      while (lines[index]?.kind === "del") deleted.push(lines[index++].text);
      while (lines[index]?.kind === "add") added.push(lines[index++].text);
      const length = Math.max(deleted.length, added.length);
      for (let offset = 0; offset < length; offset += 1) {
        rows.push({
          left: deleted[offset] ?? "",
          right: added[offset] ?? "",
          leftKind: deleted[offset] ? "del" : "context",
          rightKind: added[offset] ? "add" : "context",
        });
      }
      continue;
    }
    if (kind === "add") {
      rows.push({ left: "", right: text, leftKind: "context", rightKind: "add" });
    } else {
      rows.push({ left: text, right: text, leftKind: "context", rightKind: "context" });
    }
    index += 1;
  }
  return rows;
}
