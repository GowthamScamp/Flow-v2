import { act, fireEvent, render as renderBare, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { ArtifactRecord, ResearchDocument, ResearchSource } from "../api/types";
import { useApp } from "../store/app";
import { flushDrafts, reloadDrafts } from "../store/unsavedDrafts";
import { useSession } from "../store/session";
import { ConfirmProvider } from "./ConfirmDialog";
import { ResearchWorkspace } from "./ResearchWorkspace";

// Switching artifacts with an unsaved draft asks before discarding it, and
// asking needs the provider that App mounts around the whole tree.
const render = (ui: Parameters<typeof renderBare>[0]) =>
  renderBare(ui, { wrapper: ConfirmProvider });

// Drafts outlive the component, so each test starts without any.
beforeEach(() => {
  localStorage.clear();
  reloadDrafts();
});

describe("ResearchWorkspace", () => {
  beforeEach(() => {
    useSession.setState({
      artifacts: [
        {
          id: "report-1",
          session_id: "session-1",
          run_id: "run-1",
          kind: "report",
          title: "Verified findings",
          content: "# Findings\n\nA grounded claim [1].",
          metadata: {
            grounded: true,
            citations_validated: true,
            citation_numbers: [1],
          },
          created_at: 1,
          updated_at: 1,
        },
      ],
    });
    vi.spyOn(backend, "reportCitations").mockResolvedValue([
      {
        id: "citation-1",
        artifact_id: "report-1",
        source_id: "source-1",
        note_id: "note-1",
        citation_number: 1,
        locator: "[1]",
        claim_text: "A grounded claim.",
      },
    ]);
    vi.spyOn(backend, "sources").mockResolvedValue([
      source("source-1", "session-1", "Primary evidence"),
    ]);
    vi.spyOn(backend, "notes").mockResolvedValue([]);
    vi.spyOn(backend, "sourceDocuments").mockResolvedValue([]);
  });

  it("navigates a rendered citation to its durable source record", async () => {
    const onOpenSource = vi.fn();
    render(<ResearchWorkspace view="report" sessionId="session-1" onOpenSource={onOpenSource} />);

    await screen.findAllByRole("button", {
      name: "Open citation 1",
    });
    await screen.findByText("Primary evidence");
    fireEvent.click(screen.getByRole("button", { name: "Open citation 1" }));

    await waitFor(() => expect(onOpenSource).toHaveBeenCalledWith("source-1"));
    expect(screen.getByText("1 linked claim")).toBeInTheDocument();
  });

  it("keeps unsaved report drafts scoped to their conversation", async () => {
    const updateArtifact = vi.fn(() => true);
    useSession.setState({ updateArtifact });
    const { rerender } = render(<ResearchWorkspace view="report" sessionId="session-1" />);

    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("Edit research report Markdown"), {
      target: { value: "Draft belonging only to session one" },
    });

    act(() =>
      useSession.setState({ artifacts: [report("report-2", "session-2", "Session two report")] }),
    );
    rerender(<ResearchWorkspace view="report" sessionId="session-2" />);

    await waitFor(() =>
      expect(screen.getByLabelText("Edit research report Markdown")).toHaveValue(
        "Session two report",
      ),
    );
    fireEvent.change(screen.getByLabelText("Edit research report Markdown"), {
      target: { value: "Edited session two report" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(updateArtifact).toHaveBeenCalledWith("report-2", "Edited session two report");

    act(() =>
      useSession.setState({
        artifacts: [report("report-1", "session-1", "Stored session one report")],
      }),
    );
    rerender(<ResearchWorkspace view="report" sessionId="session-1" />);
    await waitFor(() =>
      expect(screen.getByLabelText("Edit research report Markdown")).toHaveValue(
        "Draft belonging only to session one",
      ),
    );
  });

  it("keeps an unsaved report edit when its tab closes, until it is stored", async () => {
    const updateArtifact = vi.fn(() => true);
    useSession.setState({ updateArtifact });
    const first = render(<ResearchWorkspace view="report" sessionId="session-1" />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("Edit research report Markdown"), {
      target: { value: "My wording" },
    });
    first.unmount();
    // As after a restart: only what was stored is left.
    flushDrafts();
    reloadDrafts();

    render(<ResearchWorkspace view="report" sessionId="session-1" />);
    expect(screen.getByRole("status")).toHaveTextContent("Restored the unsaved draft");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(updateArtifact).toHaveBeenCalledWith("report-1", "My wording");
    // Sent, not yet stored: a refusal must not cost the edit.
    flushDrafts();
    expect(Object.keys(localStorage)).toContain("flow:unsaved:report:session-1:report-1");

    act(() =>
      useSession.setState({
        artifacts: [{ ...report("report-1", "session-1", "My wording"), updated_at: 9 }],
      }),
    );
    expect(screen.getByRole("status")).toHaveTextContent("Saved.");
    flushDrafts();
    expect(Object.keys(localStorage)).not.toContain("flow:unsaved:report:session-1:report-1");
  });

  it("keeps an unsaved edit when the chat's card opens the same report (B-336)", async () => {
    // It asked whether to discard the edit, for "the other report" to open.
    render(<ResearchWorkspace view="report" sessionId="session-1" />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("Edit research report Markdown"), {
      target: { value: "My wording" },
    });
    act(() => useApp.getState().openReport("report-1"));
    await waitFor(() => expect(useApp.getState().reportId).toBeNull());
    expect(screen.queryByText("Discard unsaved report changes?")).toBeNull();
    expect(screen.getByLabelText("Edit research report Markdown")).toHaveValue("My wording");
  });

  it("says why a save was refused, and lets it be sent again", () => {
    const updateArtifact = vi.fn(() => true);
    useSession.setState({ updateArtifact, timeline: [] });
    render(<ResearchWorkspace view="report" sessionId="session-1" />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("Edit research report Markdown"), {
      target: { value: "Without its citations" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    const refusal = {
      kind: "error" as const,
      id: "e1",
      code: "citation_validation_failed",
      message: "Not saved: keep at least one citation, such as [1].",
    };
    act(() => useSession.setState({ timeline: [refusal] }));

    // It said "Saving…" for good, with Save switched off.
    expect(screen.getByRole("status")).toHaveTextContent("Not saved: keep at least one citation");
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(updateArtifact).toHaveBeenCalledTimes(2);
  });

  it("keeps an ephemeral private report read-only and avoids durable APIs", async () => {
    const privateReport = report(
      "private-report",
      "session-1",
      "# Private findings\n\nTransient claim [1].",
    );
    privateReport.metadata = {
      grounded: true,
      citations_validated: true,
      ephemeral: true,
    };
    useSession.setState({ artifacts: [privateReport] });
    vi.mocked(backend.reportCitations).mockClear();
    vi.mocked(backend.sources).mockClear();
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });

    render(<ResearchWorkspace view="report" sessionId="session-1" />);

    expect(await screen.findByText("Private · not retained")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "HTML" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download MD" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(privateReport.content));
    expect(backend.reportCitations).not.toHaveBeenCalled();
    expect(backend.sources).not.toHaveBeenCalled();
  });

  it("does not say there are no sources before it has looked", async () => {
    const answer = deferred<ResearchSource[]>();
    vi.mocked(backend.sources).mockReturnValue(answer.promise);
    render(<ResearchWorkspace view="sources" sessionId="session-1" />);
    expect(screen.getByRole("status", { name: "Loading the sources" })).toBeInTheDocument();
    expect(screen.queryByText("No fetched sources")).toBeNull();
    await act(async () => answer.resolve([]));
    expect(screen.getByText("No fetched sources")).toBeInTheDocument();
  });

  it("ignores a stale source-library response after the session changes", async () => {
    const oldSources = deferred<ResearchSource[]>();
    vi.mocked(backend.sources).mockImplementation((sessionId) =>
      sessionId === "session-1"
        ? oldSources.promise
        : Promise.resolve([source("source-2", "session-2", "Current evidence")]),
    );
    vi.mocked(backend.notes).mockResolvedValue([]);

    const { rerender } = render(<ResearchWorkspace view="sources" sessionId="session-1" />);
    rerender(<ResearchWorkspace view="sources" sessionId="session-2" />);

    await screen.findAllByText("Current evidence");
    await act(async () => {
      oldSources.resolve([source("source-old", "session-1", "Stale evidence")]);
      await oldSources.promise;
    });

    expect(screen.queryByText("Stale evidence")).not.toBeInTheDocument();
    expect(screen.getAllByText("Current evidence").length).toBeGreaterThan(0);
  });

  it("ignores stale document text after another source is selected", async () => {
    const oldDocuments = deferred<ResearchDocument[]>();
    vi.mocked(backend.sources).mockResolvedValue([
      source("source-1", "session-1", "First source"),
      source("source-2", "session-1", "Second source"),
    ]);
    vi.mocked(backend.sourceDocuments).mockImplementation((_sessionId, sourceId) =>
      sourceId === "source-1"
        ? oldDocuments.promise
        : Promise.resolve([document("document-2", "source-2", "Current document text")]),
    );

    render(<ResearchWorkspace view="sources" sessionId="session-1" />);
    fireEvent.click(await screen.findByRole("button", { name: /Second source/ }));
    await screen.findByText("Current document text");

    await act(async () => {
      oldDocuments.resolve([document("document-1", "source-1", "Stale document text")]);
      await oldDocuments.promise;
    });
    expect(screen.queryByText("Stale document text")).not.toBeInTheDocument();
    expect(screen.getByText("Current document text")).toBeInTheDocument();
  });

  it("renders non-HTTP source URLs as inert text", async () => {
    vi.mocked(backend.sources).mockResolvedValue([
      source("source-unsafe", "session-1", "Unsafe legacy source", "javascript:alert(1)"),
    ]);

    render(<ResearchWorkspace view="sources" sessionId="session-1" />);

    const inertUrl = await screen.findByLabelText("Source URL is not an HTTP link");
    expect(inertUrl.tagName).toBe("SPAN");
    expect(inertUrl).toHaveTextContent("javascript:alert(1)");
    expect(screen.queryByRole("link", { name: /javascript:alert/ })).not.toBeInTheDocument();
  });

  it("downloads the report's sources for a reference manager", async () => {
    const exportReport = vi.spyOn(backend, "exportReport").mockResolvedValue(undefined);
    render(<ResearchWorkspace view="report" sessionId="session-1" />);

    const citations = screen.getByRole("group", { name: "Download the citations" });
    fireEvent.click(screen.getByRole("button", { name: /^BIB: .*BibTeX/ }));
    await screen.findByText("Export downloaded.");
    expect(exportReport).toHaveBeenCalledWith("report-1", "bibtex");
    fireEvent.click(screen.getByRole("button", { name: /^RIS: .*EndNote/ }));
    await waitFor(() => expect(exportReport).toHaveBeenCalledWith("report-1", "ris"));
    expect(citations).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Download the report" })).toBeInTheDocument();
  });

  it("ends the report with what to research next and shows its style", async () => {
    const sendPrompt = vi.fn().mockResolvedValue(true);
    useSession.setState({
      busy: false,
      sendPrompt,
      artifacts: [
        {
          ...report("report-3", "session-1", "# Verdict\n\nMostly true [1]."),
          metadata: {
            grounded: true,
            style: "fact_check",
            follow_ups: ["Which study first made the claim?", "", 7],
          },
        },
      ],
    });
    render(<ResearchWorkspace view="report" sessionId="session-1" />);

    expect(screen.getByText("Fact-check")).toBeInTheDocument();
    const next = screen.getByRole("region", { name: "Research next" });
    expect(next.querySelectorAll("li")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Which study first made the claim?" }));
    expect(sendPrompt).toHaveBeenCalledWith("Which study first made the claim?");

    act(() => useSession.setState({ busy: true }));
    expect(
      screen.getByRole("button", { name: "Which study first made the claim?" }),
    ).toBeDisabled();
  });

  it("shows the user's own file as their file, not as a broken link", async () => {
    vi.mocked(backend.sources).mockResolvedValue([
      {
        ...source("source-file", "session-1", "notes.txt", "attachment:abc"),
        metadata: { media_type: "text/plain", kind: "file", authority: "unknown" },
      },
    ]);
    render(<ResearchWorkspace view="sources" sessionId="session-1" />);

    expect(await screen.findByText("Your file, attached to this task")).toBeInTheDocument();
    expect(screen.getByText("Attached to this task")).toBeInTheDocument();
    expect(screen.getByText("your file")).toBeInTheDocument();
    expect(screen.queryByLabelText("Source URL is not an HTTP link")).toBeNull();
    expect(screen.queryByRole("button", { name: "Copy source URL" })).toBeNull();
  });
});

function report(id: string, sessionId: string, content: string): ArtifactRecord {
  return {
    id,
    session_id: sessionId,
    run_id: "run-1",
    kind: "report",
    title: `${sessionId} report`,
    content,
    metadata: { grounded: true, citations_validated: true },
    created_at: 1,
    updated_at: 1,
  };
}

function source(
  id: string,
  sessionId: string,
  title: string,
  url = `https://example.com/${id}`,
): ResearchSource {
  return {
    id,
    session_id: sessionId,
    run_id: "run-1",
    url,
    title,
    status: "fetched",
    metadata: { media_type: "text/html" },
    content_hash: `${id}-hash`,
    retrieved_at: 1,
    error: null,
  };
}

function document(id: string, sourceId: string, content: string): ResearchDocument {
  return {
    id,
    source_id: sourceId,
    media_type: "text/plain",
    content,
    content_hash: `${id}-hash`,
    created_at: 1,
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((next) => {
    resolve = next;
  });
  return { promise, resolve };
}

/**
 * A report that exists but has no body left the analyst with an empty box and
 * no indication of what a grounded report is supposed to contain — while the
 * `synthesize` tool was separately instructing the model to produce a specific
 * five-section structure. The two have to agree, so the editor seeds the same
 * scaffold rather than leaving a human to invent a different one.
 */
describe("ResearchWorkspace analyst scaffold", () => {
  function withReport(content: string): ArtifactRecord {
    return {
      id: "report-1",
      session_id: "session-1",
      run_id: "run-1",
      kind: "report",
      title: "Untitled report",
      content,
      metadata: {},
      created_at: 1,
      updated_at: 1,
    };
  }

  beforeEach(() => {
    vi.spyOn(backend, "reportCitations").mockResolvedValue([]);
    vi.spyOn(backend, "sources").mockResolvedValue([]);
    vi.spyOn(backend, "notes").mockResolvedValue([]);
    vi.spyOn(backend, "sourceDocuments").mockResolvedValue([]);
  });

  function show() {
    return render(<ResearchWorkspace view="report" sessionId="session-1" />);
  }

  it("seeds an empty report with the analyst outline", async () => {
    useSession.setState({ artifacts: [withReport("")] });
    show();

    fireEvent.click(await screen.findByRole("button", { name: /Edit/ }));

    const editor = screen.getByRole("textbox", {
      name: /Edit research report Markdown/,
    }) as HTMLTextAreaElement;
    expect(editor.value).toContain("## Key findings");
    expect(editor.value).toContain("## Gaps and next steps");
  });

  it("never overwrites a report that already has content", async () => {
    // The one failure that would actually destroy work.
    useSession.setState({ artifacts: [withReport("# Findings\n\nA real claim [1].")] });
    show();

    fireEvent.click(await screen.findByRole("button", { name: /Edit/ }));

    const editor = screen.getByRole("textbox", {
      name: /Edit research report Markdown/,
    }) as HTMLTextAreaElement;
    expect(editor.value).toBe("# Findings\n\nA real claim [1].");
    expect(editor.value).not.toContain("## Key findings");
  });

  it("treats a whitespace-only report as empty", async () => {
    useSession.setState({ artifacts: [withReport("   \n\n  ")] });
    show();

    fireEvent.click(await screen.findByRole("button", { name: /Edit/ }));

    expect(
      (
        screen.getByRole("textbox", {
          name: /Edit research report Markdown/,
        }) as HTMLTextAreaElement
      ).value,
    ).toContain("## Question");
  });

  it("does not mark a seeded report as unsaved work", async () => {
    // Seeding is a suggestion, not an edit. Marking it dirty would prompt
    // "discard unsaved changes?" on a report the user never touched.
    useSession.setState({ artifacts: [withReport("")] });
    show();

    fireEvent.click(await screen.findByRole("button", { name: /Edit/ }));

    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("keeps the analyst's own draft when the artifact is re-read", async () => {
    // The artifact's `updated_at` re-runs the load effect — a live run saving
    // the report while someone is typing into it. The cached draft wins, and
    // re-seeding the scaffold over it would throw the typing away.
    useSession.setState({ artifacts: [withReport("")] });
    show();
    fireEvent.click(await screen.findByRole("button", { name: /Edit/ }));
    fireEvent.change(screen.getByRole("textbox", { name: /Edit research report Markdown/ }), {
      target: { value: "my own draft" },
    });

    act(() => {
      useSession.setState({ artifacts: [{ ...withReport(""), updated_at: 2 }] });
    });

    expect(
      (
        screen.getByRole("textbox", {
          name: /Edit research report Markdown/,
        }) as HTMLTextAreaElement
      ).value,
    ).toBe("my own draft");
  });
});
