import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, Plus, RefreshCw, RotateCw, Trash2 } from "lucide-react";
import { toBase64 } from "../api/base64";
import { backend } from "../api/client";
import type { LibraryDocument } from "../api/types";
import { useApp } from "../store/app";
import { useConfirm } from "./ConfirmDialog";

/**
 * The chat document library.
 *
 * Attachments used to be pasted into the prompt and cut off at twelve thousand
 * characters, so a long document could not be asked about and nothing survived
 * the turn. A document added here is chunked, indexed, and retrievable by the
 * model from any later conversation.
 *
 * The first document is slow in a way nothing else in the app is: indexing
 * downloads a ~130 MB embedding model. That is stated up front rather than
 * presented as an unexplained wait, because a silent multi-minute hang on a
 * local-first app reads as a hang, not as progress.
 */

const MAX_UPLOAD_BYTES = 20 * 1024 * 1024;

function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

export function LibraryPanel({
  onOpenSettings,
}: {
  onOpenSettings?: (section: string) => void;
} = {}) {
  // Semantic memory is off on a fresh install, and every add then failed with
  // a 409 telling the user to go and switch it on -- after they had already
  // picked a file. Say so before they try, with the way there.
  const memoryEnabled = useApp((state) => state.bootstrap?.settings.memory.enabled ?? true);
  const [documents, setDocuments] = useState<LibraryDocument[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  // The document a chosen file should replace, rather than be added beside.
  // One file input serves both, so this has to be cleared the moment the pick
  // resolves or the next ordinary add would silently overwrite a document.
  const [reindexing, setReindexing] = useState<LibraryDocument | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const confirm = useConfirm();

  const refresh = useCallback(async () => {
    try {
      setDocuments(await backend.documents());
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function add(files: File[]) {
    // Whichever way this pick resolves, the input stops being aimed at a
    // document. Clearing it in a `finally` would be too late: an early return
    // below would leave the next ordinary add pointed at the same row.
    const target = reindexing;
    setReindexing(null);
    const chosen = target ? files.slice(0, 1) : files;
    if (!chosen.length || busy) return;
    setBusy(true);
    const added: string[] = [];
    const problems: string[] = [];
    for (const [index, file] of chosen.entries()) {
      if (file.size > MAX_UPLOAD_BYTES) {
        problems.push(`${file.name} is ${formatBytes(file.size)}; the limit is 20 MB.`);
        continue;
      }
      const place = chosen.length > 1 ? ` (${index + 1} of ${chosen.length})` : "";
      const first = index === 0 && !target && !(documents && documents.length > 0);
      setStatus(
        target
          ? `Reindexing ${target.title}…`
          : first
            ? `Indexing ${file.name}${place}. The first document also downloads the embedding ` +
              `model (~130 MB), so this one takes longer than the rest.`
            : `Indexing ${file.name}${place}…`,
      );
      try {
        const content_base64 = toBase64(new Uint8Array(await file.arrayBuffer()));
        const media = file.type ? { media_type: file.type } : {};
        if (target) await backend.reindexDocument(target.id, { content_base64, ...media });
        else await backend.addDocument({ filename: file.name, content_base64, ...media });
        added.push(file.name);
      } catch (cause) {
        const reason = cause instanceof Error ? cause.message : String(cause);
        problems.push(chosen.length > 1 ? `${file.name}: ${reason}` : reason);
      }
    }
    const done = !added.length
      ? ""
      : target
        ? `${target.title} was reindexed from ${added[0]}.`
        : added.length === 1
          ? `${added[0]} is indexed and searchable.`
          : `${added.length} documents are indexed and searchable.`;
    setStatus([done, ...problems].filter(Boolean).join(" "));
    setBusy(false);
    // Refresh on failure too: a document whose indexing failed is kept, with
    // its reason and a retry button, and that row is what the user acts on.
    await refresh();
  }

  async function remove(document: LibraryDocument) {
    if (
      !(await confirm({
        title: `Remove ${document.title} from the library?`,
        body: "Its text and its index entries are deleted. This cannot be undone.",
        confirmLabel: "Remove document",
        tone: "danger",
      }))
    ) {
      return;
    }
    try {
      await backend.deleteDocument(document.id);
      setStatus(`${document.title} was removed.`);
      await refresh();
    } catch (cause) {
      setStatus(cause instanceof Error ? cause.message : String(cause));
    }
  }

  if (documents === null && error === null) {
    return (
      <div className="library-loading">
        <Loader2 className="spin" size={16} aria-hidden /> Loading the library…
      </div>
    );
  }

  return (
    <div className="library-panel">
      {/* The side panel's section heading, like "Model and tools" above it. */}
      <div className="library-header">
        <h3>Document library</h3>
        <button
          type="button"
          className="library-refresh"
          onClick={() => void refresh()}
          aria-label="Refresh the library"
        >
          <RefreshCw size={13} aria-hidden />
        </button>
      </div>

      {error && <p className="library-error">{error}</p>}

      {!memoryEnabled && (
        <div className="library-disabled" role="status">
          <p>
            The library needs semantic memory, which is switched off. Once it is on, documents you
            add are searchable from any task.
          </p>
          {onOpenSettings && (
            <button type="button" onClick={() => onOpenSettings("memory")}>
              Turn on semantic memory
            </button>
          )}
        </div>
      )}

      <div className="library-actions">
        <input
          ref={fileRef}
          type="file"
          className="sr-only"
          tabIndex={-1}
          multiple={!reindexing}
          aria-label="Add documents to the library"
          onChange={(event) => {
            void add(Array.from(event.target.files ?? []));
            event.target.value = "";
          }}
        />
        <button
          type="button"
          disabled={busy || !memoryEnabled}
          onClick={() => fileRef.current?.click()}
        >
          {busy ? (
            <>
              <Loader2 className="spin" size={13} aria-hidden /> Indexing…
            </>
          ) : (
            <>
              <Plus size={13} aria-hidden /> Add documents
            </>
          )}
        </button>
        <span className="library-actions-hint">
          Text, Markdown, source code and PDF, up to 20&nbsp;MB.
        </span>
      </div>

      {/* A file dialog can be dismissed without ever firing `change`, so the
          pending target needs to be both visible and cancellable — otherwise
          an abandoned retry would quietly redirect the next ordinary add. */}
      {reindexing && (
        <p className="library-reindex">
          Choose the file to reindex <strong>{reindexing.title}</strong>. Only its extracted text is
          stored, so the file has to be supplied again.
          <button type="button" onClick={() => setReindexing(null)} aria-label="Cancel the reindex">
            Cancel
          </button>
        </p>
      )}

      {status && (
        <p className="library-status" role="status">
          {status}
        </p>
      )}

      {documents !== null && documents.length === 0 ? (
        <p className="library-empty">
          Nothing here yet. A document you add can be searched by the assistant in any task, instead
          of being pasted into one prompt and forgotten.
        </p>
      ) : (
        <ul className="library-list">
          {(documents ?? []).map((document) => (
            <li key={document.id} className={document.status === "failed" ? "failed" : undefined}>
              <div className="library-item-main">
                <strong>{document.title}</strong>
                <small>
                  {document.status === "ready"
                    ? `${document.chunk_count} passage${document.chunk_count === 1 ? "" : "s"} · ${formatBytes(document.byte_size)}`
                    : document.status === "failed"
                      ? (document.error ?? "Indexing failed.")
                      : "Indexing…"}
                </small>
              </div>
              <button
                type="button"
                disabled={busy || !memoryEnabled}
                title="Reindex from the file"
                onClick={() => {
                  // The uploaded bytes are not kept, only the extracted text,
                  // so re-indexing has to be given the file again.
                  setReindexing(document);
                  fileRef.current?.click();
                }}
                aria-label={`Reindex ${document.title}`}
              >
                <RotateCw size={13} aria-hidden />
              </button>
              <button
                type="button"
                title="Remove from the library"
                onClick={() => void remove(document)}
                aria-label={`Remove ${document.title}`}
              >
                <Trash2 size={13} aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
