import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type {
  CodeGraphDetails,
  CodeGraphInsights,
  CodeGraphStatus,
  CodeGraphView,
} from "../api/types";
import { useCodeGraphLive } from "../store/codeGraphLive";
import { GraphPanel } from "./GraphPanel";

vi.mock("../api/client", () => ({
  backend: {
    git: vi.fn(),
    codeGraphStatus: vi.fn(),
    rebuildCodeGraph: vi.fn(),
    codeGraphView: vi.fn(),
    codeGraphNode: vi.fn(),
    codeGraphSearch: vi.fn(),
    codeGraphImpact: vi.fn(),
    codeGraphInsights: vi.fn(),
    codeGraphOverview: vi.fn(),
  },
}));

const ready: CodeGraphStatus = {
  state: "ready",
  progress: { phase: "ready", done: 1, total: 1 },
  error: null,
  files: 3,
  symbols: 5,
  packages: 1,
  edges: 9,
  loc: 120,
  version: 1,
  built_at: 1_760_000_000,
};

function viewNode(id: string, over: Partial<CodeGraphView["nodes"][number]> = {}) {
  return {
    id,
    label: id.split(/[/#:]/).pop() ?? id,
    kind: "file",
    path: id.startsWith("file:") ? id.slice(5) : null,
    line: null,
    language: "python",
    directory: "app",
    community: 0,
    degree: 2,
    rank: 1,
    loc: 10,
    churn: 0,
    test: false,
    ...over,
  };
}

const filesView: CodeGraphView = {
  level: "files",
  nodes: [
    viewNode("file:app/main.py", { rank: 5 }),
    viewNode("file:app/core.py", { rank: 9, degree: 4 }),
    viewNode("file:tests/test_core.py", { test: true, directory: "tests", community: 1 }),
  ],
  edges: [
    { source: "file:app/main.py", target: "file:app/core.py", kind: "imports", weight: 1 },
    { source: "file:tests/test_core.py", target: "file:app/core.py", kind: "tests", weight: 1 },
  ],
  truncated: false,
};

const coreDetails: CodeGraphDetails = {
  id: "file:app/core.py",
  kind: "file",
  label: "core.py",
  qualname: null,
  path: "app/core.py",
  line: null,
  attributes: {},
  callers: [],
  callees: [],
  imports: [],
  imported_by: [
    {
      id: "file:app/main.py",
      kind: "file",
      label: "main.py",
      qualname: null,
      path: "app/main.py",
      line: null,
    },
  ],
  extends: [],
  subclasses: [],
  tested_by: [
    {
      id: "file:tests/test_core.py",
      kind: "file",
      label: "test_core.py",
      qualname: null,
      path: "tests/test_core.py",
      line: null,
    },
  ],
  contains: [],
  outline: [],
  metrics: { loc: 10, churn: 0, fan_in: 2, fan_out: 0 },
};

const insights: CodeGraphInsights = {
  entry_points: ["app/main.py"],
  hubs: [
    {
      id: "file:app/core.py",
      kind: "file",
      label: "core.py",
      qualname: null,
      path: "app/core.py",
      line: null,
      degree: 4,
    },
  ],
  cycles: [["app/a.py", "app/b.py"]],
  orphans: [],
  communities: [{ id: "community:0", name: "app", size: 2, sample: ["app/core.py"] }],
  hotspots: [],
};

describe("GraphPanel", () => {
  beforeEach(() => {
    useCodeGraphLive.getState().reset();
    window.localStorage.clear();
    for (const mock of Object.values(backend)) vi.mocked(mock).mockReset();
    vi.mocked(backend.git).mockResolvedValue({
      available: false,
      branch: null,
      status: [],
      error: null,
    });
    vi.mocked(backend.codeGraphView).mockResolvedValue(filesView);
    vi.mocked(backend.codeGraphNode).mockResolvedValue(coreDetails);
    vi.mocked(backend.codeGraphSearch).mockResolvedValue([]);
    vi.mocked(backend.codeGraphInsights).mockResolvedValue(insights);
    vi.mocked(backend.codeGraphOverview).mockResolvedValue({
      languages: { python: 2 },
      external_packages: [],
      areas: [],
      entry_points: ["app/main.py"],
      hubs: [],
      cycles: 1,
    });
  });

  it("shows build progress and says the index stays local", async () => {
    vi.mocked(backend.codeGraphStatus).mockResolvedValue({
      ...ready,
      state: "building",
      progress: { phase: "parsing", done: 40, total: 200 },
      files: null,
    });
    render(<GraphPanel workspaceId="ws-1" />);

    expect(await screen.findByText(/Nothing leaves this machine/)).toBeInTheDocument();
    expect(screen.getByLabelText("Parsed 40 of 200 files")).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Map" })).not.toBeInTheDocument();
  });

  it("reports a failed build", async () => {
    vi.mocked(backend.codeGraphStatus).mockResolvedValue({
      ...ready,
      state: "error",
      error: "disk full",
    });
    render(<GraphPanel workspaceId="ws-1" />);

    expect(await screen.findByText(/The last build failed: disk full/)).toBeInTheDocument();
  });

  it("draws the map's nodes and opens details on selection", async () => {
    vi.mocked(backend.codeGraphStatus).mockResolvedValue(ready);
    render(<GraphPanel workspaceId="ws-1" />);

    expect(await screen.findByText("3 files · 5 symbols · 9 links")).toBeInTheDocument();
    const list = await screen.findByRole("list", { name: /Files \(3\)/ }, { timeout: 10_000 });
    // Most important first.
    const buttons = within(list).getAllByRole("button");
    expect(buttons[0]).toHaveTextContent("core.py");

    fireEvent.click(buttons[0]);
    const details = await screen.findByRole("region", { name: "Details for core.py" });
    expect(within(details).getByText("main.py")).toBeInTheDocument();
    expect(within(details).getByText("test_core.py")).toBeInTheDocument();
    expect(backend.codeGraphNode).toHaveBeenCalledWith("ws-1", "file:app/core.py");
  });

  it("shows tests on request; they start hidden", async () => {
    vi.mocked(backend.codeGraphStatus).mockResolvedValue(ready);
    render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /^(Files|Symbols) \(/ });

    fireEvent.click(screen.getByLabelText("Tests"));

    await waitFor(() =>
      expect(backend.codeGraphView).toHaveBeenLastCalledWith(
        "ws-1",
        expect.objectContaining({ hide: ["vendored", "generated", "external"] }),
      ),
    );
  });

  it("explores a file's symbols and walks back with the breadcrumb", async () => {
    vi.mocked(backend.codeGraphStatus).mockResolvedValue(ready);
    render(<GraphPanel workspaceId="ws-1" />);
    const list = await screen.findByRole("list", { name: /^(Files|Symbols) \(/ });
    fireEvent.click(within(list).getAllByRole("button")[0]);
    fireEvent.click(await screen.findByRole("button", { name: /Explore/ }));

    await waitFor(() =>
      expect(backend.codeGraphView).toHaveBeenLastCalledWith(
        "ws-1",
        expect.objectContaining({ level: "symbols", focus: "file:app/core.py" }),
      ),
    );
    fireEvent.click(
      within(screen.getByRole("navigation", { name: "Map level" })).getByText("Files"),
    );
    await waitFor(() =>
      expect(backend.codeGraphView).toHaveBeenLastCalledWith(
        "ws-1",
        expect.objectContaining({ level: "files", focus: undefined }),
      ),
    );
  });

  it("counts what depends on a node", async () => {
    vi.mocked(backend.codeGraphStatus).mockResolvedValue(ready);
    vi.mocked(backend.codeGraphImpact).mockResolvedValue({
      count: 4,
      files: ["app/main.py"],
      file_count: 1,
      tests: ["tests/test_core.py"],
      nodes: [],
      changed: [],
    });
    render(<GraphPanel workspaceId="ws-1" />);
    const list = await screen.findByRole("list", { name: /^(Files|Symbols) \(/ });
    fireEvent.click(within(list).getAllByRole("button")[0]);
    fireEvent.click(await screen.findByRole("button", { name: /Impact/ }));

    expect(await screen.findByText("4 dependents across 1 file · 1 test file")).toBeInTheDocument();
  });

  it("jumps to a search result outside the current view", async () => {
    vi.mocked(backend.codeGraphStatus).mockResolvedValue(ready);
    vi.mocked(backend.codeGraphSearch).mockResolvedValue([
      {
        id: "sym:app/core.py#helper",
        kind: "function",
        label: "helper",
        qualname: "helper",
        path: "app/core.py",
        line: 3,
      },
    ]);
    render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /^(Files|Symbols) \(/ });

    fireEvent.change(screen.getByLabelText("Find in the code graph"), {
      target: { value: "help" },
    });
    const option = await screen.findByRole("option", { name: /helper/ });
    fireEvent.mouseDown(option);

    await waitFor(() =>
      expect(backend.codeGraphView).toHaveBeenLastCalledWith(
        "ws-1",
        expect.objectContaining({ level: "symbols", focus: "sym:app/core.py#helper" }),
      ),
    );
  });

  it("shows an import cycle from the overview on the map", async () => {
    vi.mocked(backend.codeGraphStatus).mockResolvedValue(ready);
    render(<GraphPanel workspaceId="ws-1" />);
    fireEvent.click(await screen.findByRole("tab", { name: "Overview" }));

    expect(await screen.findByText("app/a.py ⇄ app/b.py")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show on map" }));

    expect(await screen.findByText("Import cycle across 2 files")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Map" })).toHaveAttribute("aria-selected", "true");
  });

  it("focuses a file when the workbench asks to show it in the graph", async () => {
    vi.mocked(backend.codeGraphStatus).mockResolvedValue(ready);
    render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /^(Files|Symbols) \(/ });

    act(() => useCodeGraphLive.getState().requestFocus("app/core.py"));

    await waitFor(() =>
      expect(backend.codeGraphView).toHaveBeenLastCalledWith(
        "ws-1",
        expect.objectContaining({ level: "symbols", focus: "file:app/core.py" }),
      ),
    );
    expect(useCodeGraphLive.getState().focus).toBeNull();
  });

  it("refreshes the map when the session reports changed files", async () => {
    vi.mocked(backend.codeGraphStatus).mockResolvedValue(ready);
    render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /^(Files|Symbols) \(/ });
    const calls = vi.mocked(backend.codeGraphView).mock.calls.length;

    act(() => useCodeGraphLive.getState().updated(["app/core.py"], 7));

    expect(await screen.findByText(/Updated just now: app\/core.py/)).toBeInTheDocument();
    await waitFor(
      () => expect(vi.mocked(backend.codeGraphView).mock.calls.length).toBeGreaterThan(calls),
      {
        timeout: 2_000,
      },
    );
  });

  // Every file the agent wrote covered the map with its loading sketch.
  it("keeps the map on screen while it refreshes, and if that fails", async () => {
    vi.mocked(backend.codeGraphStatus).mockResolvedValue(ready);
    render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /^Files \(/ });
    expect(screen.queryByText("Loading the map…")).toBeNull();
    let fail!: (error: Error) => void;
    vi.mocked(backend.codeGraphView).mockReturnValue(
      new Promise((_resolve, reject) => {
        fail = reject;
      }),
    );
    const calls = vi.mocked(backend.codeGraphView).mock.calls.length;

    act(() => useCodeGraphLive.getState().updated(["app/core.py"], 7));
    await waitFor(
      () => expect(vi.mocked(backend.codeGraphView).mock.calls.length).toBeGreaterThan(calls),
      { timeout: 3_000 },
    );
    expect(screen.queryByText("Loading the map…")).toBeNull();

    await act(async () => fail(new Error("graph is rebuilding")));
    expect(screen.queryByText("graph is rebuilding")).toBeNull();
    expect(screen.getByRole("list", { name: /^Files \(/ })).toBeInTheDocument();
  });

  it("never shows one node's details under another's name", async () => {
    vi.mocked(backend.codeGraphStatus).mockResolvedValue(ready);
    render(<GraphPanel workspaceId="ws-1" />);
    const list = await screen.findByRole("list", { name: /^Files \(/ });
    fireEvent.click(within(list).getAllByRole("button")[0]);
    const first = await screen.findByRole("region", { name: "Details for core.py" });
    // The next node's details never arrive.
    vi.mocked(backend.codeGraphNode).mockReturnValue(new Promise(() => undefined));

    fireEvent.click(await within(first).findByRole("button", { name: "main.py" }));

    const second = await screen.findByRole("region", { name: "Details for main.py" });
    expect(within(second).queryByText("test_core.py")).toBeNull();
  });

  it("rebuilds on request", async () => {
    vi.mocked(backend.codeGraphStatus).mockResolvedValue(ready);
    vi.mocked(backend.rebuildCodeGraph).mockResolvedValue({ ...ready, state: "building" });
    render(<GraphPanel workspaceId="ws-1" />);

    fireEvent.click(await screen.findByRole("button", { name: "Rebuild the code graph" }));

    expect(await screen.findByText(/Nothing leaves this machine/)).toBeInTheDocument();
    expect(backend.rebuildCodeGraph).toHaveBeenCalledWith("ws-1");
  });
});
