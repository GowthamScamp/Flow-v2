import { useMemo, useState } from "react";
import { Check, Copy, FileText } from "lucide-react";
import { useSession, type TimelineItem, type ToolCard } from "../store/session";

/** A document this task made or changed, as its own steps say. */
export interface MadeDocument {
  path: string;
  name: string;
  /** The folder it is in; empty when the step named only the file. */
  folder: string;
}

/**
 * What a finished step says of its file (backend/app/tools/office/tools.py).
 * Its words hold the whole path; the call may have named only the file.
 */
const WRITTEN = [
  /^(?:Made|Replaced) (.+) \((?:Word document|Excel workbook|PowerPoint presentation), /,
  /^Changed (.+?\.docx): /i,
];

function writtenPath(result: string | undefined, asked: unknown): string {
  for (const pattern of WRITTEN) {
    const match = pattern.exec(result ?? "");
    if (match) return match[1];
  }
  return typeof asked === "string" ? asked.trim() : "";
}

/** A step that made or changed a document, and is done. */
export function isDocumentStep(item: TimelineItem): item is ToolCard {
  return (
    item.kind === "tool" &&
    item.status === "ok" &&
    (item.name === "office_write" || item.name === "office_edit")
  );
}

/**
 * The documents of the finished `office_write` and `office_edit` steps: the
 * newest first, each file once. The timeline holds them live and after the
 * task is opened again, so nothing else has to be kept.
 */
export function documentsOf(timeline: readonly TimelineItem[]): MadeDocument[] {
  const seen = new Set<string>();
  const documents: MadeDocument[] = [];
  for (let index = timeline.length - 1; index >= 0; index -= 1) {
    const item = timeline[index];
    if (!isDocumentStep(item)) continue;
    const path = writtenPath(item.result, item.args.path);
    // Windows does not tell capitals apart, so neither may this.
    const key = /^[a-z]:/i.test(path) ? path.toLowerCase() : path;
    if (!path || seen.has(key)) continue;
    seen.add(key);
    const cut = Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\"));
    documents.push({ path, name: path.slice(cut + 1), folder: path.slice(0, Math.max(cut, 0)) });
  }
  return documents;
}

/** The documents this task made or changed: which file, and where it is. */
export function DocumentsList() {
  const timeline = useSession((state) => state.timeline);
  const documents = useMemo(() => documentsOf(timeline), [timeline]);
  const [copied, setCopied] = useState<{ path: string; ok: boolean } | null>(null);

  async function copy(path: string) {
    try {
      await navigator.clipboard.writeText(path);
      setCopied({ path, ok: true });
    } catch {
      setCopied({ path, ok: false });
    }
  }

  return (
    <section className="documents-list" aria-labelledby="documents-list-title">
      <h3 id="documents-list-title">Documents</h3>
      <ul>
        {documents.map((item) => {
          const done = copied?.path === item.path && copied.ok;
          return (
            <li key={item.path}>
              <FileText aria-hidden size={14} />
              <span title={item.path}>
                <strong>{item.name}</strong>
                {item.folder && <small>{item.folder}</small>}
              </span>
              <button
                type="button"
                aria-label={`Copy the path of ${item.name}`}
                onClick={() => void copy(item.path)}
              >
                {done ? <Check aria-hidden size={12} /> : <Copy aria-hidden size={12} />}
                {done ? "Copied" : "Copy path"}
              </button>
            </li>
          );
        })}
      </ul>
      <p className="sr-only" role="status">
        {copied
          ? copied.ok
            ? "Path copied."
            : "The path could not be copied: clipboard access was refused."
          : ""}
      </p>
    </section>
  );
}
