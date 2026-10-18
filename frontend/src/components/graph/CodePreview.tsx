import { useEffect, useState } from "react";
import { ExternalLink, Loader2 } from "lucide-react";
import { ApiError, backend } from "../../api/client";
import { MarkdownMessage } from "../MarkdownMessage";

/**
 * The source of the selected symbol (or the top of a file), highlighted like
 * code in the transcript. Read through the editor's own file endpoint, so the
 * workspace's path rules apply; the graph itself holds no source text.
 */

/** Lines shown at most; a longer symbol says where it continues. */
export const MAX_PREVIEW_LINES = 400;
/** A whole file previews its first lines only. */
export const FILE_PREVIEW_LINES = 120;

const FENCE_LANGUAGE: Record<string, string> = {
  py: "python",
  pyi: "python",
  ts: "ts",
  mts: "ts",
  cts: "ts",
  tsx: "tsx",
  js: "js",
  mjs: "js",
  cjs: "js",
  jsx: "jsx",
  rs: "rust",
  go: "go",
  java: "java",
  c: "c",
  h: "c",
  cc: "cpp",
  cpp: "cpp",
  cxx: "cpp",
  hpp: "cpp",
  hh: "cpp",
  hxx: "cpp",
};

export interface PreviewSlice {
  text: string;
  first: number;
  last: number;
  total: number;
  /** The range continued past what is shown. */
  truncated: boolean;
}

/** Lines ``start``..``end`` (1-based, inclusive), at most ``limit`` of them. */
export function sliceLines(
  content: string,
  start: number | null,
  end: number | null,
  limit = MAX_PREVIEW_LINES,
): PreviewSlice {
  const lines = content.split(/\r?\n/);
  if (lines.length > 1 && lines[lines.length - 1] === "") lines.pop();
  const total = lines.length;
  const first = Math.min(Math.max(1, start ?? 1), Math.max(1, total));
  const wanted = end && end >= first ? end : first + FILE_PREVIEW_LINES - 1;
  const last = Math.min(total, wanted, first + limit - 1);
  return {
    text: lines.slice(first - 1, last).join("\n"),
    first,
    last,
    total,
    truncated: last < Math.min(total, wanted) || (!end && last < total),
  };
}

export function fenceLanguage(path: string): string {
  const extension = path.split(".").pop()?.toLowerCase() ?? "";
  return FENCE_LANGUAGE[extension] ?? "";
}

/** ``text`` as a fenced block whose fence no line of it can close. */
export function fenced(text: string, language: string): string {
  const longest = Math.max(2, ...[...text.matchAll(/`+/g)].map((match) => match[0].length));
  const fence = "`".repeat(longest + 1);
  return `${fence}${language}\n${text}\n${fence}`;
}

function failure(cause: unknown): string {
  if (cause instanceof ApiError) {
    if (cause.status === 413) return "This file is too large to preview (over 2 MB).";
    if (cause.status === 415) return "This file is not UTF-8 text, so it cannot be shown.";
    if (cause.status === 404) return "This file is no longer in the workspace.";
  }
  return cause instanceof Error ? cause.message : String(cause);
}

export function CodePreview({
  workspaceId,
  path,
  line,
  endLine,
  onOpen,
}: {
  workspaceId: string;
  path: string;
  line: number | null;
  endLine: number | null;
  onOpen?: (path: string, line: number | null) => void;
}) {
  const [content, setContent] = useState<{ key: string; text: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const key = `${workspaceId}\u0000${path}`;

  useEffect(() => {
    let cancelled = false;
    setError(null);
    backend
      .readFile(workspaceId, path)
      .then((file) => {
        if (!cancelled) setContent({ key, text: file.content });
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(failure(cause));
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId, path, key]);

  if (error) return <p className="graph-panel-error">{error}</p>;
  if (!content || content.key !== key) {
    return (
      <p className="cg-note" role="status">
        <Loader2 className="spin" size={12} aria-hidden /> Reading {path}…
      </p>
    );
  }
  const slice = sliceLines(content.text, line, endLine);
  return (
    <div className="cg-code">
      <div className="cg-code-head">
        <span>
          {path}:{slice.first}–{slice.last}
          {slice.truncated ? ` (of ${slice.total.toLocaleString()} lines)` : ""}
        </span>
        {onOpen && (
          <button type="button" onClick={() => onOpen(path, slice.first)}>
            <ExternalLink size={12} aria-hidden /> Open in editor
          </button>
        )}
      </div>
      <MarkdownMessage text={fenced(slice.text, fenceLanguage(path))} />
    </div>
  );
}
