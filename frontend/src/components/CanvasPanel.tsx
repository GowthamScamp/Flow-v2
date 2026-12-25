import { useEffect, useMemo, useRef, useState } from "react";
import { MergeView } from "@codemirror/merge";
import { EditorState } from "@codemirror/state";
import { EditorView } from "@codemirror/view";
import { Check, Copy, Download, History, RotateCcw, Save } from "lucide-react";
import { backend } from "../api/client";
import type { ArtifactRecord } from "../api/types";
import { canvasExtension } from "../lib/canvas";
import { formatAbsolute, plural } from "../lib/time";
import { useApp } from "../store/app";
import { useSession } from "../store/session";
import { clearDraft, getDraft, setDraft as keepDraft } from "../store/unsavedDrafts";
import { fileNameOf } from "../lib/fileName";
import { CodeEditor } from "./CodeEditor";
import { useConfirm } from "./ConfirmDialog";

interface CanvasVersion {
  content: string;
  saved_at: number;
}

function versionsOf(record: ArtifactRecord): CanvasVersion[] {
  const raw = record.metadata.versions;
  if (!Array.isArray(raw)) return [];
  return raw.filter(
    (item): item is CanvasVersion =>
      typeof item === "object" &&
      item !== null &&
      typeof (item as CanvasVersion).content === "string" &&
      typeof (item as CanvasVersion).saved_at === "number",
  );
}

/** The canvas opened last, whatever order the list is in. */
function newest(canvases: ArtifactRecord[]): ArtifactRecord | undefined {
  return canvases.reduce<ArtifactRecord | undefined>(
    (latest, item) => (!latest || item.created_at > latest.created_at ? item : latest),
    undefined,
  );
}

function draftKey(id: string): string {
  return `canvas:${id}`;
}

/** A read-only side-by-side comparison: an earlier version against the canvas. */
function VersionDiff({ before, after }: { before: string; after: string }) {
  const host = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!host.current) return;
    const readOnly = [EditorState.readOnly.of(true), EditorView.editable.of(false)];
    const view = new MergeView({
      a: {
        doc: before,
        extensions: [
          ...readOnly,
          EditorView.contentAttributes.of({ "aria-label": "Earlier version" }),
        ],
      },
      b: {
        doc: after,
        extensions: [
          ...readOnly,
          EditorView.contentAttributes.of({ "aria-label": "This version" }),
        ],
      },
      parent: host.current,
      collapseUnchanged: { margin: 3, minSize: 6 },
    });
    return () => view.destroy();
  }, [before, after]);
  return <div className="canvas-diff" ref={host} aria-label="Changes since this version" />;
}

/**
 * Long code or documents from the conversation, editable on their own and
 * versioned on every save (4.11). Ctrl+S saves; each save keeps the previous
 * text as a version that can be compared or restored. What is typed and not yet
 * saved is kept outside this component, which unmounts with its tab.
 */
export default function CanvasPanel() {
  const artifacts = useSession((state) => state.artifacts);
  const canvases = useMemo(() => artifacts.filter((item) => item.kind === "canvas"), [artifacts]);
  const canvasId = useApp((state) => state.canvasId);
  const setCanvasId = useApp((state) => state.setCanvasId);
  const record = canvases.find((item) => item.id === canvasId) ?? newest(canvases);
  const [draft, showDraft] = useState(
    () => (record && getDraft(draftKey(record.id))?.text) ?? record?.content ?? "",
  );
  const [versionIndex, setVersionIndex] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");

  const confirm = useConfirm();

  const recordId = record?.id;
  const recordContent = record?.content;
  useEffect(() => {
    showDraft((recordId && getDraft(draftKey(recordId))?.text) ?? recordContent ?? "");
    setVersionIndex(null);
    setError("");
  }, [recordId, recordContent]);

  if (!record) {
    return (
      <div className="panel-empty">
        <strong>No canvas yet</strong>
        <span>Open a code block or an answer in a canvas to edit and version it here.</span>
      </div>
    );
  }

  const language = typeof record.metadata.language === "string" ? record.metadata.language : "text";
  const versions = versionsOf(record);
  const dirty = draft !== record.content;

  function setDraft(text: string) {
    if (!record) return;
    showDraft(text);
    if (text === record.content) clearDraft(draftKey(record.id));
    else keepDraft(draftKey(record.id), text, null, { task: record.session_id });
  }

  const shown = versionIndex !== null ? versions[versionIndex] : null;

  async function save() {
    if (!record || !dirty || saving) return;
    const sent = draft;
    setSaving(true);
    setError("");
    try {
      const updated = await backend.updateCanvas(record.id, { content: sent });
      // What was typed while the save was under way is still unsaved.
      if (getDraft(draftKey(record.id))?.text === sent) clearDraft(draftKey(record.id));
      useSession.setState((state) => ({
        artifacts: state.artifacts.map((item) => (item.id === updated.id ? updated : item)),
      }));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSaving(false);
    }
  }

  /** Bring an earlier version back into the editor, to look over and save. */
  async function restore(version: CanvasVersion) {
    if (
      dirty &&
      !(await confirm({
        title: "Replace your unsaved changes?",
        body: "They were never saved, so they are not kept as a version. Save first to keep them.",
        confirmLabel: "Replace them",
        tone: "danger",
      }))
    ) {
      return;
    }
    setDraft(version.content);
    setVersionIndex(null);
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(draft);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1_200);
    } catch {
      // Clipboard access can be denied by the desktop shell.
    }
  }

  function download() {
    const url = URL.createObjectURL(new Blob([draft], { type: "text/plain;charset=utf-8" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    const base = fileNameOf(record?.title ?? "", "canvas");
    anchor.download = `${base}.${canvasExtension(language)}`;
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
  }

  return (
    <div className="canvas-panel">
      <header className="canvas-toolbar">
        {canvases.length > 1 ? (
          <select
            aria-label="Canvas"
            value={record.id}
            onChange={(event) => setCanvasId(event.target.value)}
          >
            {canvases.map((item) => (
              <option key={item.id} value={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        ) : (
          <strong>{record.title}</strong>
        )}
        <span className="canvas-language">{language}</span>
        <label className="canvas-versions">
          <History aria-hidden size={13} />
          <select
            aria-label="Compare with a version"
            value={versionIndex ?? ""}
            onChange={(event) =>
              setVersionIndex(event.target.value === "" ? null : Number(event.target.value))
            }
            disabled={!versions.length}
          >
            <option value="">
              {versions.length ? plural(versions.length, "earlier version") : "No earlier versions"}
            </option>
            {versions.map((version, index) => (
              <option key={version.saved_at} value={index}>
                Version {index + 1} · {formatAbsolute(version.saved_at)}
              </option>
            ))}
          </select>
        </label>
        <span className="canvas-spacer" />
        {dirty && !shown && (
          <button
            onClick={() => setDraft(record.content)}
            aria-label="Discard unsaved changes"
            title="Go back to the saved text (Ctrl+Z brings your changes back)"
          >
            <RotateCcw aria-hidden size={13} />
          </button>
        )}
        <button onClick={() => void copy()} aria-label="Copy canvas">
          {copied ? <Check aria-hidden size={13} /> : <Copy aria-hidden size={13} />}
        </button>
        <button onClick={download} aria-label="Download canvas">
          <Download aria-hidden size={13} />
        </button>
        <button
          className="primary-action"
          onClick={() => void save()}
          disabled={!dirty || saving}
          aria-label="Save canvas"
        >
          <Save aria-hidden size={13} />
          {saving ? "Saving…" : dirty ? "Save" : "Saved"}
        </button>
      </header>
      {error && (
        <p className="inline-status error" role="alert">
          {error}
        </p>
      )}
      {shown ? (
        <>
          <div className="canvas-version-bar">
            <span>Version {(versionIndex ?? 0) + 1} (left) against the canvas now (right)</span>
            <button onClick={() => void restore(shown)}>Restore this version</button>
            <button onClick={() => setVersionIndex(null)}>Back to editing</button>
          </div>
          <VersionDiff before={shown.content} after={draft} />
        </>
      ) : (
        <CodeEditor
          path={`canvas.${canvasExtension(language)}`}
          documentKey={`canvas:${record.id}`}
          value={draft}
          onChange={setDraft}
          onSave={() => void save()}
        />
      )}
    </div>
  );
}
