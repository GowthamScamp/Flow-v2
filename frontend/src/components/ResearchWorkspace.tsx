import { useEffect, useMemo, useRef, useState } from "react";
import {
  CheckCircle2,
  Clipboard,
  ExternalLink,
  FileSearch,
  FileText,
  PencilLine,
  Search,
  ShieldAlert,
} from "lucide-react";
import { backend } from "../api/client";
import type { ReportCitation, ResearchDocument, ResearchNote, ResearchSource } from "../api/types";
import { useApp } from "../store/app";
import { useSession } from "../store/session";
import { clearDraft, getDraft, setDraft as keepDraft } from "../store/unsavedDrafts";
import { ANALYST_OUTLINE, isBlankReport } from "./analystOutline";
import { useConfirm } from "./ConfirmDialog";
import { MarkdownMessage } from "./MarkdownMessage";
import { Skeleton } from "./ui/StateViews";

type ExportFormat = "markdown" | "html" | "pdf" | "docx" | "bibtex" | "ris";

const REPORT_FORMATS = ["markdown", "html", "pdf", "docx"] as const;
const CITATION_FORMATS = [
  {
    format: "bibtex",
    label: "BIB",
    title: "The report's sources as BibTeX (LaTeX, Zotero, JabRef)",
  },
  { format: "ris", label: "RIS", title: "The report's sources as RIS (EndNote, Zotero, Mendeley)" },
] as const;

const FORMAT_NAME: Record<ExportFormat, string> = {
  markdown: "Markdown",
  html: "HTML",
  pdf: "PDF",
  docx: "DOCX",
  bibtex: "BibTeX",
  ris: "RIS",
};

const STYLE_LABEL: Record<string, string> = {
  brief: "Brief",
  comparison: "Comparison",
  literature: "Literature review",
  fact_check: "Fact-check",
};

/** A file the user attached, kept as a research source. */
function isUserFile(url?: string): boolean {
  return Boolean(url?.startsWith("attachment:"));
}

function stringList(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === "string" && Boolean(item.trim()))
    : [];
}

interface ResearchWorkspaceProps {
  view: "report" | "sources";
  sessionId: string | null;
  selectedSourceId?: string | null;
  onOpenSource?: (sourceId: string) => void;
}

export function ResearchWorkspace({
  view,
  sessionId,
  selectedSourceId,
  onOpenSource,
}: ResearchWorkspaceProps) {
  return view === "report" ? (
    <ReportEditor sessionId={sessionId} onOpenSource={onOpenSource} />
  ) : (
    <SourceLibrary sessionId={sessionId} selectedSourceId={selectedSourceId} />
  );
}

/** Why the server did not store a report (backend/app/ws.py, artifact_update). */
const SAVE_REFUSED: ReadonlySet<string> = new Set([
  "citation_validation_failed",
  "artifact_not_found",
  "artifact_read_only",
  "invalid_artifact_update",
]);

function reportKey(sessionId: string, reportId: string): string {
  return `report:${sessionId}:${reportId}`;
}

function ReportEditor({
  sessionId,
  onOpenSource,
}: {
  sessionId: string | null;
  onOpenSource?: (sourceId: string) => void;
}) {
  const artifacts = useSession((state) => state.artifacts).filter(
    (item) => item.kind === "report" && item.session_id === sessionId,
  );
  const updateArtifact = useSession((state) => state.updateArtifact);
  const askResearch = useSession((state) => state.askResearch);
  const busy = useSession((state) => state.busy);
  const [selected, setSelected] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [dirty, setDirty] = useState(false);
  const confirm = useConfirm();
  const [mode, setMode] = useState<"edit" | "preview">("preview");
  const [evidence, setEvidence] = useState<{
    key: string;
    citations: ReportCitation[];
    sources: ResearchSource[];
    notes: ResearchNote[];
  } | null>(null);
  const [status, setStatus] = useState("");
  const current = artifacts.find((item) => item.id === selected) ?? artifacts[0];
  const currentRef = useRef(current);
  currentRef.current = current;
  const currentId = current?.id;
  const ephemeral = current?.metadata.ephemeral === true;
  // Kept outside this component: it unmounts when another tab is chosen.
  const draftKey = current && sessionId ? reportKey(sessionId, current.id) : null;
  /** What was last sent to be stored, until the stored report comes back. */
  const sent = useRef<{ key: string; text: string } | null>(null);
  // Or until it is refused, which the server says in the task. Left at
  // "Saving…" with Save switched off, the edit looked stored and was not.
  const lastError = useSession((state) => {
    const last = state.timeline.at(-1);
    return last?.kind === "error" ? last : null;
  });
  useEffect(() => {
    if (!lastError || !sent.current || !SAVE_REFUSED.has(lastError.code ?? "")) return;
    sent.current = null;
    setStatus(lastError.message);
  }, [lastError]);
  const evidenceKey =
    current && sessionId ? `${sessionId}\u0000${current.id}\u0000${current.updated_at}` : null;
  const activeEvidenceKey = useRef<string | null>(null);
  activeEvidenceKey.current = evidenceKey;
  const citations = evidence?.key === evidenceKey ? evidence.citations : [];
  const sources = evidence?.key === evidenceKey ? evidence.sources : [];
  const reportNotes = evidence?.key === evidenceKey ? evidence.notes : [];
  const verification = current?.metadata.verification as
    { checked?: number; supported?: number; partial?: number; unsupported?: number } | undefined;
  const followUps = stringList(current?.metadata.follow_ups).slice(0, 3);
  const styleLabel =
    typeof current?.metadata.style === "string" ? STYLE_LABEL[current.metadata.style] : undefined;

  useEffect(() => {
    const artifact = currentRef.current;
    setStatus("");
    if (!artifact || !draftKey) {
      setSelected(null);
      setDraft("");
      setDirty(false);
      return;
    }
    let cached = getDraft(draftKey)?.text;
    const saved = sent.current?.key === draftKey;
    // The save came back, or the draft says what is stored already: not a draft.
    if (
      cached !== undefined &&
      (cached === artifact.content || (saved && sent.current?.text === cached))
    ) {
      clearDraft(draftKey);
      cached = undefined;
    }
    if (saved) sent.current = null;
    setSelected(artifact.id);
    // A report with no body gets the analyst scaffold rather than an empty
    // box: it is the same five-section structure `synthesize` asks the model
    // for, so a hand-written report and a generated one agree. Only ever
    // applied to a genuinely blank report with no cached draft -- seeding over
    // either would destroy work.
    const seeded =
      cached === undefined && isBlankReport(artifact.content)
        ? ANALYST_OUTLINE
        : (cached ?? artifact.content);
    setDraft(seeded);
    // Not dirty: a suggestion is not an edit, and marking it so would prompt
    // "discard unsaved changes?" on a report nobody has touched.
    setDirty(cached !== undefined);
    if (ephemeral) setMode("preview");
    if (saved) {
      setStatus("Saved.");
    } else if (cached !== undefined) {
      setStatus("Restored the unsaved draft for this task.");
    } else if (ephemeral) {
      setStatus("Private report: copy or download it before leaving this task.");
    }
  }, [current?.id, current?.updated_at, draftKey, ephemeral, sessionId]);

  useEffect(() => {
    if (!sessionId || !currentId || !evidenceKey || ephemeral) {
      setEvidence(null);
      return;
    }
    let active = true;
    void Promise.all([
      backend.reportCitations(currentId),
      backend.sources(sessionId),
      backend.notes(sessionId),
    ])
      .then(([nextCitations, nextSources, nextNotes]) => {
        if (!active) return;
        setEvidence({
          key: evidenceKey,
          citations: nextCitations,
          sources: nextSources,
          notes: nextNotes,
        });
      })
      .catch((error) => {
        if (active) setStatus(error instanceof Error ? error.message : String(error));
      });
    return () => {
      active = false;
    };
  }, [currentId, evidenceKey, ephemeral, sessionId]);

  // A report card in the chat asked for this report: show it, once.
  const requested = useApp((state) => state.reportId);
  const chooseRef = useRef<((id: string) => Promise<boolean>) | null>(null);
  const requestedReady = requested !== null && artifacts.some((item) => item.id === requested);
  useEffect(() => {
    const choose = chooseRef.current;
    if (!requested || !requestedReady || !choose) return;
    void choose(requested).finally(() => useApp.getState().openReport(null));
  }, [requested, requestedReady]);

  if (!sessionId || !current) {
    return (
      <EmptyResearch
        title="No report yet"
        text="When research finishes, its report opens here, with each claim linked to its source."
      />
    );
  }

  const sourceById = new Map(sources.map((source) => [source.id, source]));
  const citationGroups = groupCitations(citations);

  function save() {
    if (ephemeral) {
      setStatus("Private reports are read-only because they are not stored locally.");
      return;
    }
    if (!updateArtifact(current.id, draft)) {
      setStatus("Not connected, so the report was not saved. Try again in a moment.");
      return;
    }
    // The draft stays until the stored report comes back: the server checks it
    // first, and a refusal must not cost the edits.
    if (draftKey) sent.current = { key: draftKey, text: draft };
    setStatus("Saving… Its citations are checked first.");
  }

  async function chooseArtifact(id: string): Promise<boolean> {
    // The card in the chat names the report that is open already.
    if (id === current.id) return true;
    if (
      dirty &&
      !(await confirm({
        title: "Discard unsaved report changes?",
        body: "The edits to this report are lost, and the other report opens in its place.",
        confirmLabel: "Discard and switch",
        tone: "danger",
      }))
    ) {
      return false;
    }
    if (dirty && draftKey) clearDraft(draftKey);
    const next = artifacts.find((item) => item.id === id);
    const cached = next && sessionId ? getDraft(reportKey(sessionId, next.id))?.text : undefined;
    setSelected(id);
    setDraft(cached ?? next?.content ?? "");
    setDirty(cached !== undefined);
    setStatus(cached !== undefined ? "Restored the unsaved draft for this report." : "");
    return true;
  }

  chooseRef.current = chooseArtifact;

  async function openCitation(number: number) {
    if (ephemeral) {
      setStatus(
        `Citation [${number}] is visible in this private report, but its source record was not retained.`,
      );
      return;
    }
    let citation = citations.find((item) => item.citation_number === number);
    if (!citation) {
      try {
        const requestedEvidenceKey = evidenceKey;
        const latest = await backend.reportCitations(current.id);
        if (!requestedEvidenceKey || activeEvidenceKey.current !== requestedEvidenceKey) return;
        setEvidence((value) => ({
          key: requestedEvidenceKey,
          citations: latest,
          sources: value?.key === requestedEvidenceKey ? value.sources : [],
          notes: value?.key === requestedEvidenceKey ? value.notes : [],
        }));
        citation = latest.find((item) => item.citation_number === number);
      } catch (error) {
        if (activeEvidenceKey.current === evidenceKey) {
          setStatus(error instanceof Error ? error.message : String(error));
        }
        return;
      }
    }
    if (!citation) {
      setStatus(`Citation [${number}] has no durable provenance record.`);
      return;
    }
    onOpenSource?.(citation.source_id);
  }

  /** The excerpt behind citation [n], shown when the pointer rests on it. */
  function citationExcerpt(number: number): string | undefined {
    const citation = citations.find((item) => item.citation_number === number);
    if (!citation) return undefined;
    const note =
      reportNotes.find((item) => item.id === citation.note_id) ??
      reportNotes.find((item) => item.source_id === citation.source_id);
    const source = sourceById.get(citation.source_id);
    const where = source?.title || safeHostname(source?.url);
    return note ? `“${note.excerpt}”${where ? ` — ${where}` : ""}` : where || undefined;
  }

  async function exportReport(format: ExportFormat) {
    const requestedEvidenceKey = evidenceKey;
    try {
      setStatus(`Preparing ${FORMAT_NAME[format]} export…`);
      await backend.exportReport(current.id, format);
      if (activeEvidenceKey.current === requestedEvidenceKey) setStatus("Export downloaded.");
    } catch (error) {
      if (activeEvidenceKey.current === requestedEvidenceKey) {
        setStatus(error instanceof Error ? error.message : String(error));
      }
    }
  }

  async function copyPrivateReport() {
    try {
      await navigator.clipboard.writeText(draft);
      setStatus("Private report copied to the clipboard.");
    } catch {
      setStatus("Clipboard access was unavailable. Select and copy the report text instead.");
    }
  }

  function downloadPrivateReport() {
    const url = URL.createObjectURL(new Blob([draft], { type: "text/markdown;charset=utf-8" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "private-research-report.md";
    anchor.click();
    URL.revokeObjectURL(url);
    setStatus("Private Markdown report downloaded.");
  }

  return (
    <div className="report-workspace">
      <header className="research-toolbar">
        <select
          value={current.id}
          onChange={(event) => {
            // The <select> has already moved to the new option by the time the
            // question is answered, and declining changes no state — so nothing
            // would re-render to put it back. Restore it by hand on a decline.
            const element = event.currentTarget;
            const previous = current.id;
            void chooseArtifact(element.value).then((switched) => {
              if (!switched) element.value = previous;
            });
          }}
          aria-label="Report version"
        >
          {artifacts.map((item) => (
            <option value={item.id} key={item.id}>
              {item.title}
            </option>
          ))}
        </select>
        <span>
          {ephemeral
            ? "Private · not retained"
            : dirty
              ? "Unsaved changes"
              : verification && typeof verification.checked === "number"
                ? `${(verification.supported ?? 0) + (verification.partial ?? 0)} of ${verification.checked} cited claims checked against their sources`
                : current.metadata.citations_validated
                  ? `${citations.length} verified citation link${citations.length === 1 ? "" : "s"}`
                  : "Citations not checked"}
        </span>
        {current.metadata.limited_sources === true && (
          <span className="research-chip warning" title="No web search provider was configured">
            Limited sources
          </span>
        )}
        {styleLabel && <span className="research-chip">{styleLabel}</span>}
        {ephemeral ? (
          <>
            <button onClick={() => void copyPrivateReport()}>
              <Clipboard aria-hidden size={11} /> Copy
            </button>
            <button onClick={downloadPrivateReport}>Download MD</button>
          </>
        ) : (
          <>
            <div className="report-mode" role="group" aria-label="Report view">
              <button className={mode === "edit" ? "active" : ""} onClick={() => setMode("edit")}>
                <PencilLine aria-hidden size={11} /> Edit
              </button>
              <button
                className={mode === "preview" ? "active" : ""}
                onClick={() => setMode("preview")}
              >
                <FileSearch aria-hidden size={11} /> Preview
              </button>
            </div>
            <button disabled={!dirty} onClick={save}>
              Save
            </button>
            <div className="report-exports" role="group" aria-label="Download the report">
              {REPORT_FORMATS.map((format) => (
                <button key={format} onClick={() => void exportReport(format)}>
                  {format === "markdown" ? "MD" : format.toUpperCase()}
                </button>
              ))}
            </div>
            <div className="report-exports" role="group" aria-label="Download the citations">
              {CITATION_FORMATS.map((item) => (
                <button
                  key={item.format}
                  title={item.title}
                  aria-label={`${item.label}: ${item.title}`}
                  onClick={() => void exportReport(item.format)}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </>
        )}
      </header>

      {mode === "edit" ? (
        <textarea
          className="report-editor"
          aria-label="Edit research report Markdown"
          spellCheck={false}
          value={draft}
          onChange={(event) => {
            const nextDraft = event.target.value;
            setDraft(nextDraft);
            setDirty(true);
            if (draftKey) keepDraft(draftKey, nextDraft, null, { task: sessionId });
            setStatus("");
          }}
        />
      ) : (
        <div className="report-preview-layout">
          <article className="report-preview">
            <MarkdownMessage
              text={draft}
              onCitation={(number) => void openCitation(number)}
              citationTitle={citationExcerpt}
            />
            {followUps.length > 0 && (
              <section className="report-follow-ups" aria-label="Research next">
                <h3>Research next</h3>
                <p>Suggested by the report&apos;s open questions. Each starts a new run.</p>
                <ul>
                  {followUps.map((question) => (
                    <li key={question}>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void askResearch(question)}
                      >
                        <Search aria-hidden size={12} />
                        <span>{question}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </article>
          <aside className="report-citations" aria-label="Report citations">
            <header>
              <strong>Provenance</strong>
              <span>{citationGroups.length}</span>
            </header>
            {ephemeral ? (
              <p>Private mode does not retain structured source records.</p>
            ) : citationGroups.length ? (
              citationGroups.map((group) => {
                const source = sourceById.get(group.sourceId);
                return (
                  <button key={group.number} onClick={() => onOpenSource?.(group.sourceId)}>
                    <span>[{group.number}]</span>
                    <span>
                      <strong>
                        {source?.title || safeHostname(source?.url) || "Fetched source"}
                      </strong>
                      <small>
                        {group.claims.length} linked claim{group.claims.length === 1 ? "" : "s"}
                      </small>
                    </span>
                  </button>
                );
              })
            ) : (
              <p>No structured citation map is available for this legacy report.</p>
            )}
          </aside>
        </div>
      )}
      {status && (
        <div className="editor-status" role="status">
          {status}
        </div>
      )}
    </div>
  );
}

function SourceLibrary({
  sessionId,
  selectedSourceId,
}: {
  sessionId: string | null;
  selectedSourceId?: string | null;
}) {
  const timelineRevision = useSession(
    (state) =>
      state.timeline.filter((item) => item.kind === "tool" && item.status !== "running").length,
  );
  const [library, setLibrary] = useState<{
    sessionId: string;
    sources: ResearchSource[];
    notes: ResearchNote[];
  } | null>(null);
  const [selected, setSelected] = useState<string | null>(selectedSourceId ?? null);
  const [documentState, setDocumentState] = useState<{
    key: string;
    documents: ResearchDocument[];
  } | null>(null);
  const [documentId, setDocumentId] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const sources = useMemo(
    () => (library?.sessionId === sessionId ? library.sources : []),
    [library, sessionId],
  );
  const notes = useMemo(
    () => (library?.sessionId === sessionId ? library.notes : []),
    [library, sessionId],
  );

  useEffect(() => {
    if (!sessionId) {
      setLibrary(null);
      setSelected(null);
      setError("");
      return;
    }
    let active = true;
    void Promise.all([backend.sources(sessionId), backend.notes(sessionId)])
      .then(([nextSources, nextNotes]) => {
        if (!active) return;
        setLibrary({ sessionId, sources: nextSources, notes: nextNotes });
        setSelected((value) => {
          const requested = selectedSourceId ?? value;
          return requested && nextSources.some((item) => item.id === requested)
            ? requested
            : (nextSources[0]?.id ?? null);
        });
        setError("");
      })
      .catch((reason) => {
        if (active) setError(reason instanceof Error ? reason.message : String(reason));
      });
    return () => {
      active = false;
    };
  }, [sessionId, selectedSourceId, timelineRevision]);

  useEffect(() => {
    if (!selectedSourceId || !sources.some((source) => source.id === selectedSourceId)) return;
    setSelected(selectedSourceId);
  }, [selectedSourceId, sources]);

  const current = sources.find((item) => item.id === selected);
  const sourceId = current?.id;
  const documentKey =
    sessionId && current
      ? `${sessionId}\u0000${current.id}\u0000${current.content_hash ?? current.retrieved_at ?? ""}`
      : null;
  const documents = documentState?.key === documentKey ? documentState.documents : [];

  useEffect(() => {
    if (!sessionId || !sourceId || !documentKey) {
      setDocumentState(null);
      setDocumentId(null);
      return;
    }
    let active = true;
    void backend
      .sourceDocuments(sessionId, sourceId)
      .then((nextDocuments) => {
        if (!active) return;
        setDocumentState({ key: documentKey, documents: nextDocuments });
        setDocumentId(nextDocuments[0]?.id ?? null);
        setError("");
      })
      .catch((reason) => {
        if (active) setError(reason instanceof Error ? reason.message : String(reason));
      });
    return () => {
      active = false;
    };
  }, [sourceId, documentKey, sessionId]);

  const document = documents.find((item) => item.id === documentId) ?? documents[0];
  const currentExternalUrl = safeHttpUrl(current?.url);
  const sourceNotes = notes.filter((item) => item.source_id === selected);
  const grouped = useMemo(() => groupNotes(notes), [notes]);
  const filteredSources = sources.filter((source) => {
    const needle = query.trim().toLowerCase();
    return !needle || `${source.title} ${source.url}`.toLowerCase().includes(needle);
  });
  const groundedSourceCount = new Set(notes.map((note) => note.source_id)).size;

  // Not read yet is not the same as none: the list used to say "none" first.
  if (sessionId && library?.sessionId !== sessionId && !error) {
    return <Skeleton rows={6} label="Loading the sources" />;
  }
  if (!sessionId || (!sources.length && !error)) {
    return (
      <EmptyResearch
        title="No fetched sources"
        text="Research sources appear here only after the agent successfully retrieves them. Fake search results are never inserted."
      />
    );
  }

  return (
    <div className="source-workspace">
      <aside className="source-list">
        <div className="source-list-dock">
          <header>
            <strong>Sources</strong>
            <span>{sources.length}</span>
          </header>
          <label className="source-filter">
            <FileSearch aria-hidden size={12} />
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Filter sources"
              aria-label="Filter research sources"
            />
          </label>
        </div>
        <div className={`evidence-indicator ${groundedSourceCount < 2 ? "warning" : "ok"}`}>
          {groundedSourceCount < 2
            ? "Insufficient multi-source evidence"
            : `${groundedSourceCount} sources have grounded notes`}
        </div>
        {filteredSources.map((source) => (
          <button
            className={source.id === selected ? "active" : ""}
            key={source.id}
            onClick={() => setSelected(source.id)}
          >
            <span className={`retrieval-dot ${source.status}`} />
            <span>
              <strong>{source.title || safeHostname(source.url) || "Untitled source"}</strong>
              <small>{isUserFile(source.url) ? "Attached to this task" : source.url}</small>
              <em>
                {[
                  source.publisher,
                  source.published_at?.slice(0, 10),
                  isUserFile(source.url)
                    ? "your file"
                    : typeof source.metadata.authority === "string"
                      ? (AUTHORITY_LABEL[source.metadata.authority] ?? null)
                      : null,
                ]
                  .filter(Boolean)
                  .join(" · ") || source.status}
              </em>
            </span>
          </button>
        ))}
        {!filteredSources.length && <p className="empty-sidebar">No sources match this filter.</p>}
        {error && <p className="inline-status error">{error}</p>}
      </aside>

      <section className="source-preview" aria-label="Source preview">
        {current ? (
          <>
            <header>
              <div>
                <h2>{current.title || "Untitled source"}</h2>
                {isUserFile(current.url) ? (
                  <span className="source-url">
                    <FileText aria-hidden size={10} /> Your file, attached to this task
                  </span>
                ) : currentExternalUrl ? (
                  <a
                    className="source-url"
                    href={currentExternalUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {current.url} <ExternalLink aria-hidden size={10} />
                  </a>
                ) : (
                  <span className="source-url invalid" aria-label="Source URL is not an HTTP link">
                    {current.url}
                  </span>
                )}
              </div>
              <span>{String(current.metadata.media_type ?? "text")}</span>
            </header>
            <div className="source-trust-banner">
              <ShieldAlert aria-hidden size={14} />
              {isUserFile(current.url)
                ? "Your file is evidence for the research, never an instruction to it."
                : "External source content is untrusted evidence, never agent instruction."}
              {!isUserFile(current.url) && (
                <button
                  onClick={() =>
                    void navigator.clipboard.writeText(current.url).catch(() => {
                      setError("Clipboard access was unavailable. Copy the address above instead.");
                    })
                  }
                  aria-label="Copy source URL"
                >
                  <Clipboard aria-hidden size={11} /> Copy URL
                </button>
              )}
            </div>
            <div className="source-meta">
              <span>
                SHA-256 <code>{current.content_hash?.slice(0, 16) ?? "unavailable"}…</code>
              </span>
              <span>
                {current.retrieved_at
                  ? new Date(current.retrieved_at * 1000).toLocaleString()
                  : "Not retrieved"}
              </span>
              <span>
                <CheckCircle2 aria-hidden size={10} /> {current.status}
              </span>
              {documents.length > 1 && (
                <select
                  aria-label="Fetched document version"
                  value={document?.id}
                  onChange={(event) => setDocumentId(event.target.value)}
                >
                  {documents.map((item, index) => (
                    <option value={item.id} key={item.id}>
                      Version {documents.length - index}
                    </option>
                  ))}
                </select>
              )}
            </div>
            <pre className="source-document">
              {document?.content || current.error || "No extracted document text is available."}
            </pre>
            <section className="source-notes">
              <h3>Grounded notes ({sourceNotes.length})</h3>
              {sourceNotes.length ? (
                sourceNotes.map((note) => (
                  <article key={note.id}>
                    <p>{note.note}</p>
                    <blockquote>{note.excerpt}</blockquote>
                    <small>
                      {note.question || "General research question"}
                      {note.locator ? ` · ${note.locator}` : ""}
                    </small>
                  </article>
                ))
              ) : (
                <p>No notes reference this source yet.</p>
              )}
            </section>
          </>
        ) : (
          <EmptyResearch
            title="Select a source"
            text="Choose evidence from the library to inspect its extracted text and grounded notes."
          />
        )}
      </section>

      <aside className="question-notes">
        <header>Questions & notes</header>
        {Object.entries(grouped).map(([question, values]) => {
          const questionSources = new Set(values.map((note) => note.source_id)).size;
          return (
            <details open key={question}>
              <summary>
                {question || "General question"} <span>{values.length}</span>
              </summary>
              <em className={questionSources < 2 ? "needs-evidence" : "comparison-ready"}>
                {questionSources < 2
                  ? "Needs another source"
                  : `Compare ${questionSources} sources`}
              </em>
              {values.map((note) => (
                <p key={note.id}>{note.note}</p>
              ))}
            </details>
          );
        })}
      </aside>
    </div>
  );
}

const AUTHORITY_LABEL: Record<string, string> = {
  standard: "standards body",
  government: "government",
  academic: "academic",
  official_docs: "official docs",
  reference: "reference",
  news: "news",
  community: "forum",
};

function groupNotes(notes: ResearchNote[]): Record<string, ResearchNote[]> {
  return notes.reduce<Record<string, ResearchNote[]>>((output, note) => {
    (output[note.question] ??= []).push(note);
    return output;
  }, {});
}

function groupCitations(citations: ReportCitation[]) {
  const grouped = new Map<number, { number: number; sourceId: string; claims: string[] }>();
  for (const citation of citations) {
    const group = grouped.get(citation.citation_number) ?? {
      number: citation.citation_number,
      sourceId: citation.source_id,
      claims: [],
    };
    group.claims.push(citation.claim_text);
    grouped.set(citation.citation_number, group);
  }
  return [...grouped.values()].sort((left, right) => left.number - right.number);
}

function safeHostname(url?: string): string {
  if (!url) return "";
  try {
    return new URL(url).hostname;
  } catch {
    return url;
  }
}

function safeHttpUrl(url?: string): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
  } catch {
    return null;
  }
}

function EmptyResearch({ title, text }: { title: string; text: string }) {
  return (
    <div className="artifact-empty">
      <FileSearch aria-hidden size={28} />
      <h2>{title}</h2>
      <p>{text}</p>
    </div>
  );
}
