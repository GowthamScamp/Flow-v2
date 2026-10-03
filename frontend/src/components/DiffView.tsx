import { useMemo, useState } from "react";
import { Columns2, Rows3 } from "lucide-react";

type LineKind = "add" | "del" | "hunk" | "meta" | "context";
type ViewMode = "unified" | "split";

function classify(line: string): LineKind {
  if (line.startsWith("+++") || line.startsWith("---")) return "meta";
  if (line.startsWith("@@")) return "hunk";
  if (line.startsWith("+")) return "add";
  if (line.startsWith("-")) return "del";
  return "context";
}

export function DiffView({ diff }: { diff: string }) {
  const [view, setView] = useState<ViewMode>("unified");
  const lines = useMemo(() => diff.split("\n"), [diff]);
  const added = lines.filter((line) => classify(line) === "add").length;
  const removed = lines.filter((line) => classify(line) === "del").length;
  const split = useMemo(() => splitRows(lines), [lines]);

  return (
    <div className="diff-view">
      <header>
        <span className="diff-added">+{added}</span>
        <span className="diff-removed">−{removed}</span>
        <div className="diff-mode" role="group" aria-label="Diff layout">
          <button className={view === "unified" ? "active" : ""} onClick={() => setView("unified")}>
            <Rows3 aria-hidden size={11} /> Unified
          </button>
          <button className={view === "split" ? "active" : ""} onClick={() => setView("split")}>
            <Columns2 aria-hidden size={11} /> Side by side
          </button>
        </div>
      </header>
      {view === "unified" ? (
        <div className="diff-unified" role="region" aria-label="Unified file diff">
          {lines.map((line, index) => (
            <div key={index} className={`diff-line ${classify(line)}`}>
              <span>{index + 1}</span>
              <code>{line || " "}</code>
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

function splitRows(lines: string[]): SplitRow[] {
  const rows: SplitRow[] = [];
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    const kind = classify(line);
    if (kind === "meta" || kind === "hunk") {
      rows.push({ left: line, right: line, leftKind: kind, rightKind: kind, kind });
      index += 1;
      continue;
    }
    if (kind === "del") {
      const deleted: string[] = [];
      const added: string[] = [];
      while (index < lines.length && classify(lines[index]) === "del") {
        deleted.push(lines[index++]);
      }
      while (index < lines.length && classify(lines[index]) === "add") {
        added.push(lines[index++]);
      }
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
      rows.push({ left: "", right: line, leftKind: "context", rightKind: "add" });
    } else {
      rows.push({ left: line, right: line, leftKind: "context", rightKind: "context" });
    }
    index += 1;
  }
  return rows;
}
