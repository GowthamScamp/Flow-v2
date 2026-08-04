import {
  act,
  fireEvent,
  render as renderBare,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { ArtifactRecord, ResearchDocument, ResearchSource } from "../api/types";
import { useSession } from "../store/session";
import { ConfirmProvider } from "./ConfirmDialog";
import { ResearchWorkspace } from "./ResearchWorkspace";

// Switching artifacts with an unsaved draft asks before discarding it, and
// asking needs the provider that App mounts around the whole tree.
const render = (ui: Parameters<typeof renderBare>[0]) =>
  renderBare(ui, { wrapper: ConfirmProvider });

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
    render(
      <ResearchWorkspace
        view="report"
        sessionId="session-1"
        onOpenSource={onOpenSource}
      />
    );

    await screen.findAllByRole("button", {
      name: "Open citation 1",
    });
    await screen.findByText("Primary evidence");
    fireEvent.click(
      screen.getByRole("button", { name: "Open citation 1" })
    );

    await waitFor(() =>
      expect(onOpenSource).toHaveBeenCalledWith("source-1")
    );
    expect(screen.getByText("1 linked claim")).toBeInTheDocument();
  });

  it("keeps unsaved report drafts scoped to their conversation", async () => {
    const updateArtifact = vi.fn((_artifactId: string, _content: string) => true);
    useSession.setState({ updateArtifact });
    const { rerender } = render(
      <ResearchWorkspace view="report" sessionId="session-1" />
    );

    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("Edit research report Markdown"), {
      target: { value: "Draft belonging only to session one" },
    });

    act(() => useSession.setState({ artifacts: [report("report-2", "session-2", "Session two report")] }));
    rerender(<ResearchWorkspace view="report" sessionId="session-2" />);

    await waitFor(() =>
      expect(screen.getByLabelText("Edit research report Markdown")).toHaveValue("Session two report")
    );
    fireEvent.change(screen.getByLabelText("Edit research report Markdown"), {
      target: { value: "Edited session two report" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(updateArtifact).toHaveBeenCalledWith("report-2", "Edited session two report");

    act(() => useSession.setState({ artifacts: [report("report-1", "session-1", "Stored session one report")] }));
    rerender(<ResearchWorkspace view="report" sessionId="session-1" />);
    await waitFor(() =>
      expect(screen.getByLabelText("Edit research report Markdown")).toHaveValue(
        "Draft belonging only to session one"
      )
    );
  });

  it("ignores a stale source-library response after the session changes", async () => {
    const oldSources = deferred<ResearchSource[]>();
    vi.mocked(backend.sources).mockImplementation((sessionId) =>
      sessionId === "session-1"
        ? oldSources.promise
        : Promise.resolve([source("source-2", "session-2", "Current evidence")])
    );
    vi.mocked(backend.notes).mockResolvedValue([]);

    const { rerender } = render(
      <ResearchWorkspace view="sources" sessionId="session-1" />
    );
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
        : Promise.resolve([document("document-2", "source-2", "Current document text")])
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
  url = `https://example.com/${id}`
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
