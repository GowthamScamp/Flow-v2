import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { backend } from "../../api/client";
import type { ArtifactRecord } from "../../api/types";
import { useApp } from "../../store/app";
import { useSession, type TimelineItem } from "../../store/session";
import { reportForAnswer, ResearchReportCard } from "./ResearchReportCard";

function report(overrides: Partial<ArtifactRecord> = {}): ArtifactRecord {
  return {
    id: "rep-1",
    session_id: "s1",
    run_id: "run-1",
    kind: "report",
    title: "How the Kerr metric was found",
    content: "# How the Kerr metric was found\n",
    metadata: { source_count: 7, basis: "externally_verified", limited_sources: false },
    created_at: 1,
    updated_at: 1,
    ...overrides,
  };
}

const TIMELINE: TimelineItem[] = [
  { kind: "user", id: "u1", text: "Who found the Kerr metric?", runId: "run-1" },
  { kind: "assistant", id: "a1", text: "Roy Kerr, in 1963 [1].", streaming: false },
  { kind: "user", id: "u2", text: "And then?", runId: "run-2" },
  { kind: "assistant", id: "a2", text: "Later work.", streaming: false },
];

afterEach(() => {
  useSession.setState({ timeline: [], artifacts: [] });
  useApp.setState({ reportId: null });
  vi.restoreAllMocks();
});

test("the card belongs to the last answer of the run that stored the report", () => {
  const artifacts = [report()];
  expect(reportForAnswer(TIMELINE, artifacts, "a1")?.id).toBe("rep-1");
  expect(reportForAnswer(TIMELINE, artifacts, "a2")).toBeNull();
  const twoAnswers: TimelineItem[] = [
    ...TIMELINE.slice(0, 2),
    { kind: "assistant", id: "a1b", text: "More.", streaming: false },
  ];
  expect(reportForAnswer(twoAnswers, artifacts, "a1")).toBeNull();
  expect(reportForAnswer(twoAnswers, artifacts, "a1b")?.id).toBe("rep-1");
  // Another artifact kind from the same run is not a report.
  expect(reportForAnswer(TIMELINE, [report({ kind: "canvas" })], "a1")).toBeNull();
});

test("each answer keeps its own card, one resumed in place too", () => {
  // Resumed, the answer is another run's than the one its question started.
  const resumed: TimelineItem[] = [
    TIMELINE[0],
    { kind: "assistant", id: "a1", text: "Roy Kerr.", streaming: false, runId: "run-1b" },
    TIMELINE[2],
    { kind: "assistant", id: "a2", text: "Later work.", streaming: false, runId: "run-2" },
  ];
  const artifacts = [
    report({ id: "rep-2", run_id: "run-2" }),
    report({ id: "rep-1", run_id: "run-1b" }),
  ];
  expect(reportForAnswer(resumed, artifacts, "a1")?.id).toBe("rep-1");
  expect(reportForAnswer(resumed, artifacts, "a2")?.id).toBe("rep-2");
  expect(reportForAnswer(resumed, artifacts.slice(0, 1), "a1")).toBeNull();
});

test("shows the title, the sources and the basis, and opens the report", () => {
  useSession.setState({ timeline: TIMELINE, artifacts: [report()] });
  render(<ResearchReportCard answerId="a1" />);
  const card = screen.getByRole("region", { name: "Research report" });
  expect(card).toHaveTextContent("How the Kerr metric was found");
  expect(card).toHaveTextContent("Research report · 7 sources · Web-verified");
  fireEvent.click(screen.getByRole("button", { name: "Open" }));
  const app = useApp.getState();
  expect(app.reportId).toBe("rep-1");
  expect(app.artifactTab).toBe("report");
  expect(app.artifactOpen).toBe(true);
});

test("a run with limited sources says so", () => {
  useSession.setState({
    timeline: TIMELINE,
    artifacts: [report({ metadata: { source_count: 1, basis: "mixed", limited_sources: true } })],
  });
  render(<ResearchReportCard answerId="a1" />);
  expect(screen.getByRole("region", { name: "Research report" })).toHaveTextContent(
    "1 source · Limited sources",
  );
});

test("downloads the report as Markdown, Word or PDF", async () => {
  useSession.setState({ timeline: TIMELINE, artifacts: [report()] });
  const exportReport = vi.spyOn(backend, "exportReport").mockResolvedValue(undefined);
  render(<ResearchReportCard answerId="a1" />);
  fireEvent.click(screen.getByRole("button", { name: "Download DOCX" }));
  await waitFor(() => expect(exportReport).toHaveBeenCalledWith("rep-1", "docx"));
  expect(await screen.findByText("DOCX downloaded.")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Download PDF" }));
  await waitFor(() => expect(exportReport).toHaveBeenCalledWith("rep-1", "pdf"));
});

test("nothing for an answer with no report", () => {
  useSession.setState({ timeline: TIMELINE, artifacts: [] });
  const { container } = render(<ResearchReportCard answerId="a1" />);
  expect(container).toBeEmptyDOMElement();
});
