import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { LibraryDocument } from "../api/types";
import { useApp } from "../store/app";
import { ConfirmProvider } from "./ConfirmDialog";
import { LibraryPanel } from "./LibraryPanel";

vi.mock("../api/client", () => ({
  backend: {
    documents: vi.fn(),
    addDocument: vi.fn(),
    reindexDocument: vi.fn(),
    deleteDocument: vi.fn(),
  },
}));

function document(over: Partial<LibraryDocument> = {}): LibraryDocument {
  return {
    id: "d1",
    title: "Handbook.pdf",
    source: "upload",
    media_type: "application/pdf",
    byte_size: 2048,
    status: "ready",
    error: null,
    chunk_count: 12,
    created_at: 1,
    updated_at: 1,
    ...over,
  };
}

function show() {
  return render(
    <ConfirmProvider>
      <LibraryPanel />
    </ConfirmProvider>,
  );
}

/** A File whose bytes are readable in jsdom, which has no real File reader. */
function file(name: string, bytes: number[], type = "text/plain") {
  const value = new File([new Uint8Array(bytes)], name, { type });
  Object.defineProperty(value, "arrayBuffer", {
    value: async () => new Uint8Array(bytes).buffer,
  });
  return value;
}

describe("LibraryPanel", () => {
  beforeEach(() => {
    vi.mocked(backend.documents).mockReset().mockResolvedValue([]);
    vi.mocked(backend.addDocument).mockReset().mockResolvedValue(document());
    vi.mocked(backend.deleteDocument)
      .mockReset()
      .mockResolvedValue(undefined as never);
  });

  it("says semantic memory is off before a file is picked, with the way to turn it on", async () => {
    // Off is the fresh-install default; every add then failed with a 409 only
    // after the user had already chosen a file.
    useApp.setState({
      bootstrap: { settings: { memory: { enabled: false } } } as never,
    });
    const onOpenSettings = vi.fn();
    render(
      <ConfirmProvider>
        <LibraryPanel onOpenSettings={onOpenSettings} />
      </ConfirmProvider>,
    );

    expect(await screen.findByText(/needs semantic memory/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /add documents/i })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: /turn on semantic memory/i }));
    expect(onOpenSettings).toHaveBeenCalledWith("memory");
    useApp.setState({ bootstrap: null });
  });

  it("explains what the library is for when it is empty", async () => {
    show();

    expect(await screen.findByText(/Nothing here yet/)).toBeInTheDocument();
  });

  it("shows how much of a document is retrievable", async () => {
    vi.mocked(backend.documents).mockResolvedValue([document({ chunk_count: 12 })]);
    show();

    expect(await screen.findByText(/12 passages/)).toBeInTheDocument();
  });

  it("says why a document failed rather than just failing", async () => {
    vi.mocked(backend.documents).mockResolvedValue([
      document({ status: "failed", error: "the embedding model download failed" }),
    ]);
    show();

    expect(await screen.findByText(/embedding model download failed/)).toBeInTheDocument();
  });

  it("warns that the first document downloads a model", async () => {
    // A silent multi-minute wait in a local-first app reads as a hang. The
    // one genuinely slow step is stated before it starts.
    vi.mocked(backend.addDocument).mockImplementation(() => new Promise(() => {}));
    const { container } = show();
    await screen.findByText(/Nothing here yet/);

    const input = container.querySelector('input[type="file"]')!;
    fireEvent.change(input, { target: { files: [file("notes.md", [104, 105])] } });

    expect(await screen.findByRole("status")).toHaveTextContent(/downloads the embedding model/);
  });

  it("does not repeat the model warning once the library has something in it", async () => {
    vi.mocked(backend.documents).mockResolvedValue([document()]);
    vi.mocked(backend.addDocument).mockImplementation(() => new Promise(() => {}));
    const { container } = show();
    await screen.findByText(/12 passages/);

    fireEvent.change(container.querySelector('input[type="file"]')!, {
      target: { files: [file("notes.md", [104, 105])] },
    });

    expect(await screen.findByRole("status")).not.toHaveTextContent(/embedding model/);
  });

  it("uploads the file's bytes, base64 encoded", async () => {
    const { container } = show();
    await screen.findByText(/Nothing here yet/);

    fireEvent.change(container.querySelector('input[type="file"]')!, {
      target: { files: [file("notes.md", [104, 101, 108, 108, 111])] },
    });

    await waitFor(() =>
      expect(backend.addDocument).toHaveBeenCalledWith(
        expect.objectContaining({ filename: "notes.md", content_base64: btoa("hello") }),
      ),
    );
  });

  // One pick took one file, so a folder of papers was a dialog per paper; the
  // others chosen with it were dropped without a word.
  it("adds every file chosen, and says which ones could not be", async () => {
    vi.mocked(backend.addDocument).mockImplementation(async ({ filename }) => {
      if (filename === "bad.bin") throw new Error("not text");
      return document({ title: filename });
    });
    const { container } = show();
    await screen.findByText(/Nothing here yet/);

    fireEvent.change(container.querySelector('input[type="file"]')!, {
      target: { files: [file("a.md", [104]), file("bad.bin", [0]), file("b.md", [105])] },
    });

    await waitFor(() => expect(backend.addDocument).toHaveBeenCalledTimes(3));
    expect(await screen.findByText(/2 documents are indexed/)).toHaveTextContent(
      "2 documents are indexed and searchable. bad.bin: not text",
    );
  });

  it("refuses an oversized file in the browser rather than at the server", async () => {
    const { container } = show();
    await screen.findByText(/Nothing here yet/);
    const huge = file("big.txt", [1]);
    Object.defineProperty(huge, "size", { value: 21 * 1024 * 1024 });

    fireEvent.change(container.querySelector('input[type="file"]')!, {
      target: { files: [huge] },
    });

    expect(await screen.findByRole("status")).toHaveTextContent(/the limit is 20 MB/);
    expect(backend.addDocument).not.toHaveBeenCalled();
  });

  it("reports an upload failure instead of appearing to succeed", async () => {
    vi.mocked(backend.addDocument).mockRejectedValue(
      new Error("The document library needs semantic memory"),
    );
    const { container } = show();
    await screen.findByText(/Nothing here yet/);

    fireEvent.change(container.querySelector('input[type="file"]')!, {
      target: { files: [file("notes.md", [104])] },
    });

    expect(await screen.findByRole("status")).toHaveTextContent(/needs semantic memory/);
  });

  it("confirms before deleting, because indexing is not cheap to redo", async () => {
    vi.mocked(backend.documents).mockResolvedValue([document()]);
    show();

    fireEvent.click(await screen.findByRole("button", { name: /Remove Handbook.pdf/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Remove document" }));

    await waitFor(() => expect(backend.deleteDocument).toHaveBeenCalledWith("d1"));
  });

  it("keeps the document when the deletion is declined", async () => {
    vi.mocked(backend.documents).mockResolvedValue([document()]);
    show();

    fireEvent.click(await screen.findByRole("button", { name: /Remove Handbook.pdf/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));

    await waitFor(() => expect(backend.deleteDocument).not.toHaveBeenCalled());
  });

  it("surfaces a listing failure rather than showing an empty library", async () => {
    // An empty state and a broken backend look identical otherwise, and one of
    // them means the user's documents are still there.
    vi.mocked(backend.documents).mockRejectedValue(new Error("backend unavailable"));
    show();

    expect(await screen.findByText(/backend unavailable/)).toBeInTheDocument();
    expect(screen.queryByText(/Nothing here yet/)).not.toBeInTheDocument();
  });
});

/**
 * A document whose first index failed had no recovery but delete-and-re-add,
 * and the overwhelmingly common cause is the one-off embedding model download
 * — a transient failure presented as a permanent one.
 */
describe("LibraryPanel reindexing", () => {
  beforeEach(() => {
    vi.mocked(backend.documents).mockReset().mockResolvedValue([]);
    vi.mocked(backend.addDocument).mockReset().mockResolvedValue(document());
    vi.mocked(backend.reindexDocument).mockReset().mockResolvedValue(document());
    vi.mocked(backend.deleteDocument)
      .mockReset()
      .mockResolvedValue(undefined as never);
  });

  it("offers a retry on a document whose indexing failed", async () => {
    vi.mocked(backend.documents).mockResolvedValue([
      document({ status: "failed", error: "the embedding model download failed" }),
    ]);
    show();

    expect(await screen.findByRole("button", { name: /Reindex Handbook.pdf/ })).toBeInTheDocument();
  });

  it("offers a reindex on a document that succeeded, for when the file changes", async () => {
    vi.mocked(backend.documents).mockResolvedValue([document()]);
    show();

    expect(await screen.findByRole("button", { name: /Reindex Handbook.pdf/ })).toBeInTheDocument();
  });

  it("reindexes the chosen document rather than adding a second copy", async () => {
    vi.mocked(backend.documents).mockResolvedValue([document({ id: "d7" })]);
    const { container } = show();

    fireEvent.click(await screen.findByRole("button", { name: /Reindex Handbook.pdf/ }));
    fireEvent.change(container.querySelector('input[type="file"]')!, {
      target: { files: [file("Handbook.pdf", [104, 105])] },
    });

    await waitFor(() =>
      expect(backend.reindexDocument).toHaveBeenCalledWith(
        "d7",
        expect.objectContaining({ content_base64: btoa("hi") }),
      ),
    );
    expect(backend.addDocument).not.toHaveBeenCalled();
  });

  it("adds a new document again once a retry is finished", async () => {
    // The retry and the add share one file input. Leaving it aimed at the
    // document would silently overwrite it the next time anything was added.
    vi.mocked(backend.documents).mockResolvedValue([document({ id: "d7" })]);
    const { container } = show();

    fireEvent.click(await screen.findByRole("button", { name: /Reindex Handbook.pdf/ }));
    // Queried only now: until the listing resolves the panel is the loading
    // state and has no file input at all.
    const input = container.querySelector('input[type="file"]')!;
    fireEvent.change(input, { target: { files: [file("Handbook.pdf", [104, 105])] } });
    await waitFor(() => expect(backend.reindexDocument).toHaveBeenCalled());

    fireEvent.change(input, { target: { files: [file("other.md", [104, 105])] } });

    await waitFor(() => expect(backend.addDocument).toHaveBeenCalled());
    expect(backend.reindexDocument).toHaveBeenCalledTimes(1);
  });

  it("re-reads the list so the row stops describing the old file", async () => {
    // Without this the row keeps its old passage count and size after a
    // successful reindex, which is the one thing that tells the user the
    // retry did anything at all.
    vi.mocked(backend.documents)
      .mockResolvedValueOnce([document({ id: "d7", chunk_count: 12 })])
      .mockResolvedValue([document({ id: "d7", chunk_count: 3 })]);
    const { container } = show();
    await screen.findByText(/12 passages/);

    fireEvent.click(screen.getByRole("button", { name: /Reindex Handbook.pdf/ }));
    fireEvent.change(container.querySelector('input[type="file"]')!, {
      target: { files: [file("Handbook.pdf", [104, 105])] },
    });

    expect(await screen.findByText(/3 passages/)).toBeInTheDocument();
  });

  it("reports a failed retry instead of leaving the row as it was", async () => {
    vi.mocked(backend.documents).mockResolvedValue([document({ id: "d7" })]);
    vi.mocked(backend.reindexDocument).mockRejectedValue(
      new Error("the embedding model download failed"),
    );
    const { container } = show();

    fireEvent.click(await screen.findByRole("button", { name: /Reindex Handbook.pdf/ }));
    fireEvent.change(container.querySelector('input[type="file"]')!, {
      target: { files: [file("Handbook.pdf", [104, 105])] },
    });

    expect(await screen.findByRole("status")).toHaveTextContent(/model download failed/);
  });

  it("shows the failed row an unsuccessful upload leaves behind", async () => {
    // The backend keeps a document whose indexing failed, with the reason, so
    // it can be retried. The panel only refreshed on success, so that row --
    // the one thing the user could act on -- stayed hidden until they found
    // the refresh button.
    vi.mocked(backend.documents)
      .mockResolvedValueOnce([])
      .mockResolvedValue([
        document({
          id: "d9",
          title: "Paper.pdf",
          status: "failed",
          error: "Qdrant is not running",
        }),
      ]);
    vi.mocked(backend.addDocument).mockRejectedValue(new Error("Qdrant is not running"));
    const { container } = show();
    await screen.findByText(/Nothing here yet/);

    fireEvent.change(container.querySelector('input[type="file"]')!, {
      target: { files: [file("Paper.pdf", [104, 105])] },
    });

    expect(await screen.findByText("Paper.pdf")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Reindex Paper.pdf/ })).toBeInTheDocument();
  });

  it("can be cancelled without touching the document", async () => {
    vi.mocked(backend.documents).mockResolvedValue([document({ id: "d7" })]);
    show();

    fireEvent.click(await screen.findByRole("button", { name: /Reindex Handbook.pdf/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Cancel the reindex/ }));

    expect(screen.queryByText(/Choose the file to reindex/)).not.toBeInTheDocument();
    expect(backend.reindexDocument).not.toHaveBeenCalled();
  });
});
