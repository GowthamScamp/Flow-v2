import { Download, FileText } from "lucide-react";
import { useState } from "react";
import { backend } from "../../api/client";
import type { ArtifactRecord } from "../../api/types";
import { useApp } from "../../store/app";
import { useSession, type TimelineItem } from "../../store/session";
import { basisLabel } from "./ResearchActivity";

const DOWNLOADS = [
  { format: "markdown", label: "MD" },
  { format: "docx", label: "DOCX" },
  { format: "pdf", label: "PDF" },
] as const;

/**
 * The research report an answer belongs to: the report its run stored, shown
 * under that run's last answer. Null for any other answer, and for a run that
 * wrote no report.
 */
export function reportForAnswer(
  timeline: readonly TimelineItem[],
  artifacts: readonly ArtifactRecord[],
  answerId: string,
): ArtifactRecord | null {
  const at = timeline.findIndex((item) => item.id === answerId);
  if (at < 0) return null;
  for (let index = at + 1; index < timeline.length; index += 1) {
    const item = timeline[index];
    if (item.kind === "user") break;
    // A later answer in the same turn carries the card instead.
    if (item.kind === "assistant") return null;
  }
  // Resumed in place, the answer is of another run than its question started.
  const answer = timeline[at];
  const runs = new Set(answer.kind === "assistant" && answer.runId ? [answer.runId] : []);
  for (let index = at - 1; index >= 0; index -= 1) {
    const item = timeline[index];
    if (item.kind === "user") {
      if (item.runId) runs.add(item.runId);
      break;
    }
  }
  return (
    artifacts.find((item) => item.kind === "report" && item.run_id && runs.has(item.run_id)) ?? null
  );
}

function reportSummary(report: ArtifactRecord): string {
  const count = Number(report.metadata.source_count ?? 0);
  const sources = `${count} source${count === 1 ? "" : "s"}`;
  const basis =
    report.metadata.limited_sources === true
      ? "Limited sources"
      : basisLabel(String(report.metadata.basis ?? ""));
  return `Research report · ${sources} · ${basis}`;
}

/**
 * The link to a finished report, at the end of its answer (the owner's
 * review, 2026-11-08): its title, what it rests on, Open, and downloads.
 */
export function ResearchReportCard({ answerId }: { answerId: string }) {
  const report = useSession((state) => reportForAnswer(state.timeline, state.artifacts, answerId));
  const openReport = useApp((state) => state.openReport);
  const [status, setStatus] = useState("");
  if (!report) return null;

  async function download(format: (typeof DOWNLOADS)[number]["format"], label: string) {
    if (!report) return;
    setStatus(`Preparing ${label}…`);
    try {
      await backend.exportReport(report.id, format);
      setStatus(`${label} downloaded.`);
    } catch (cause) {
      setStatus(cause instanceof Error ? cause.message : String(cause));
    }
  }

  return (
    <section className="report-card" aria-label="Research report">
      <FileText aria-hidden size={18} className="report-card-icon" />
      <div className="report-card-text">
        <strong className="report-card-title">{report.title || "Research report"}</strong>
        <span className="report-card-meta">{reportSummary(report)}</span>
      </div>
      <div className="report-card-actions">
        <button
          type="button"
          className="secondary-action report-card-open"
          onClick={() => openReport(report.id)}
        >
          Open
        </button>
        <div className="report-card-downloads" role="group" aria-label="Download the report">
          {DOWNLOADS.map((item) => (
            <button
              key={item.format}
              type="button"
              aria-label={`Download ${item.label}`}
              onClick={() => void download(item.format, item.label)}
            >
              <Download aria-hidden size={12} /> {item.label}
            </button>
          ))}
        </div>
      </div>
      <span className="report-card-status" role="status">
        {status}
      </span>
    </section>
  );
}
