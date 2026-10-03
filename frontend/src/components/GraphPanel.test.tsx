import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { GraphStatus } from "../api/types";
import { GraphPanel } from "./GraphPanel";

vi.mock("../api/client", () => ({
  backend: {
    graphStatus: vi.fn(),
    buildGraph: vi.fn(),
    queryGraph: vi.fn(),
    // The Map tab mounts as soon as a graph exists, so these are part of this
    // panel's surface now even though the assertions below drive the tabs.
    graphMap: vi.fn(),
    graphOverview: vi.fn(),
  },
}));

const emptyMap = {
  mode: "overview" as const,
  nodes: [],
  edges: [],
  total_nodes: 0,
  total_edges: 0,
  truncated: false,
  focus: null,
  grouped_by: "directory" as const,
};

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
    vi.mocked(backend.graphMap).mockReset().mockResolvedValue(emptyMap);
    vi.mocked(backend.graphOverview).mockReset().mockResolvedValue({ report: null, wiki: null });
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
    expect(screen.getByRole("button", { name: /Rebuild graph/ })).toBeInTheDocument();

    // The Map opens first -- drawing the graph is the point of the panel. The
    // query box is still mounted (so its output survives tab switches) but
    // hidden, which `toBeVisible` distinguishes and `toBeInTheDocument` would
    // not.
    expect(screen.getByRole("tab", { name: "Map" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByLabelText("Graph query")).not.toBeVisible();

    fireEvent.click(screen.getByRole("tab", { name: "Query" }));
    expect(screen.getByLabelText("Graph query")).toBeVisible();
  });

  it("keeps query output when the user looks at the map and comes back", async () => {
    vi.mocked(backend.graphStatus).mockResolvedValue({ ...base, built: true });
    vi.mocked(backend.queryGraph).mockResolvedValue({ output: "app.main is central" });
    render(<GraphPanel workspaceId="ws-1" />);

    await screen.findByText("Ready");
    fireEvent.click(screen.getByRole("tab", { name: "Query" }));
    fireEvent.change(screen.getByLabelText("Graph query"), {
      target: { value: "where is auth?" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByText("app.main is central")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "Map" }));
    fireEvent.click(screen.getByRole("tab", { name: "Query" }));

    expect(screen.getByText("app.main is central")).toBeVisible();
  });

  it("runs god-nodes with no query text, since it takes none", async () => {
    // The orientation action has no argument. Requiring one -- as the original
    // validation did for every non-path action -- would make it unrunnable.
    vi.mocked(backend.graphStatus).mockResolvedValue({ ...base, built: true });
    vi.mocked(backend.queryGraph).mockResolvedValue({ output: "1. app.main (42 edges)" });
    render(<GraphPanel workspaceId="ws-1" />);

    await screen.findByText("Ready");
    fireEvent.click(screen.getByRole("tab", { name: "Query" }));
    fireEvent.change(screen.getByLabelText("Graph action"), {
      target: { value: "god-nodes" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run" }));

    await waitFor(() =>
      expect(backend.queryGraph).toHaveBeenCalledWith("ws-1", { action: "god-nodes", top: 20 }),
    );
    expect(screen.queryByLabelText("Graph query")).not.toBeInTheDocument();
  });

  it("offers no views at all until a graph exists", async () => {
    vi.mocked(backend.graphStatus).mockResolvedValue(base);
    render(<GraphPanel workspaceId="ws-1" />);

    await screen.findByRole("button", { name: /Build graph/ });
    expect(screen.queryByRole("tab", { name: "Map" })).not.toBeInTheDocument();
  });

  it("reports a build error from the last run", async () => {
    vi.mocked(backend.graphStatus).mockResolvedValue({
      ...base,
      last_error: "graphify exited with status 3",
    });
    render(<GraphPanel workspaceId="ws-1" />);

    await waitFor(() =>
      expect(screen.getByText(/graphify exited with status 3/)).toBeInTheDocument(),
    );
  });

  it("never embeds the interactive graph.html page", async () => {
    vi.mocked(backend.graphStatus).mockResolvedValue({ ...base, built: true });
    const { container } = render(<GraphPanel workspaceId="ws-1" />);

    await screen.findByText("Ready");
    expect(container.querySelector("iframe")).toBeNull();
  });
});
