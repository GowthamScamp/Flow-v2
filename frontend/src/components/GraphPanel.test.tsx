import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { GraphStatus } from "../api/types";
import { GraphPanel } from "./GraphPanel";

vi.mock("../api/client", () => ({
  backend: { graphStatus: vi.fn(), buildGraph: vi.fn(), queryGraph: vi.fn() },
}));

const base: GraphStatus = {
  available: true,
  binary: "C:/tools/graphify.exe",
  enabled: true,
  built: false,
  building: false,
  node_count: null,
  edge_count: null,
  built_at: null,
  graph_bytes: null,
  last_error: null,
};

describe("GraphPanel", () => {
  beforeEach(() => {
    vi.mocked(backend.graphStatus).mockReset();
    vi.mocked(backend.buildGraph).mockReset();
    vi.mocked(backend.queryGraph).mockReset();
  });

  it("guides installation when the graphify CLI is missing", async () => {
    vi.mocked(backend.graphStatus).mockResolvedValue({ ...base, available: false, binary: null });
    render(<GraphPanel workspaceId="ws-1" />);

    expect(await screen.findByText(/graphify CLI was not found/)).toBeInTheDocument();
    expect(screen.getByText(/pip install graphifyy/)).toBeInTheDocument();
  });

  it("offers a build when nothing is indexed yet", async () => {
    vi.mocked(backend.graphStatus).mockResolvedValue(base);
    render(<GraphPanel workspaceId="ws-1" />);

    expect(await screen.findByRole("button", { name: /Build graph/ })).toBeInTheDocument();
    expect(screen.getByText("Not built")).toBeInTheDocument();
    // No graph yet, so the query box stays hidden rather than failing on use.
    expect(screen.queryByLabelText("Graph query")).not.toBeInTheDocument();
  });

  it("shows stats and the query box once the graph is built", async () => {
    vi.mocked(backend.graphStatus).mockResolvedValue({
      ...base,
      built: true,
      node_count: 412,
      edge_count: 987,
      graph_bytes: 2_500_000,
    });
    render(<GraphPanel workspaceId="ws-1" />);

    expect(await screen.findByText("Ready")).toBeInTheDocument();
    expect(screen.getByText("412")).toBeInTheDocument();
    expect(screen.getByText("987")).toBeInTheDocument();
    expect(screen.getByText("2.4 MB")).toBeInTheDocument();
    expect(screen.getByLabelText("Graph query")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Rebuild graph/ })).toBeInTheDocument();
  });

  it("reports a build error from the last run", async () => {
    vi.mocked(backend.graphStatus).mockResolvedValue({
      ...base,
      last_error: "graphify exited with status 3",
    });
    render(<GraphPanel workspaceId="ws-1" />);

    await waitFor(() =>
      expect(screen.getByText(/graphify exited with status 3/)).toBeInTheDocument()
    );
  });

  it("never embeds the interactive graph.html page", async () => {
    vi.mocked(backend.graphStatus).mockResolvedValue({ ...base, built: true });
    const { container } = render(<GraphPanel workspaceId="ws-1" />);

    await screen.findByText("Ready");
    expect(container.querySelector("iframe")).toBeNull();
  });
});
