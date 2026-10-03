import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../../api/client";
import type { GraphMap, GraphMapNode } from "../../api/types";
import { GraphView } from "./GraphView";

/**
 * The canvas is `aria-hidden` and jsdom has no 2D context, so none of these
 * assertions look at pixels. They drive the node list beside the canvas, which
 * is the map's real interface for anyone not using a pointer and carries every
 * action a click offers — if it works, the map is operable without sight or a
 * mouse, which is the property worth testing.
 *
 * `Worker` is absent in jsdom, so the component takes its synchronous layout
 * path here. That is deliberate coverage of the fallback, not an accident.
 */

vi.mock("../../api/client", () => ({
  backend: { graphMap: vi.fn() },
}));

function node(overrides: Partial<GraphMapNode> & { id: string }): GraphMapNode {
  return {
    label: overrides.id,
    kind: "node",
    file: null,
    line: null,
    group: null,
    degree: 0,
    size: 1,
    ...overrides,
  };
}

function map(overrides: Partial<GraphMap> = {}): GraphMap {
  return {
    mode: "overview",
    nodes: [
      node({ id: "group:app/llm", label: "app/llm", kind: "group", group: "app/llm", size: 12 }),
      node({ id: "group:app/db", label: "app/db", kind: "group", group: "app/db", size: 4 }),
    ],
    edges: [{ source: "group:app/llm", target: "group:app/db", relation: "connects", weight: 7 }],
    total_nodes: 16,
    total_edges: 40,
    truncated: false,
    focus: null,
    grouped_by: "directory",
    ...overrides,
  };
}

describe("GraphView", () => {
  beforeEach(() => {
    vi.mocked(backend.graphMap).mockReset();
  });

  it("lists every drawn node so the map is usable without the canvas", async () => {
    vi.mocked(backend.graphMap).mockResolvedValue(map());
    render(<GraphView workspaceId="ws-1" />);

    expect(await screen.findByRole("button", { name: /app\/llm/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /app\/db/ })).toBeInTheDocument();
  });

  it("says how much of the repository the overview stands for", async () => {
    vi.mocked(backend.graphMap).mockResolvedValue(map());
    render(<GraphView workspaceId="ws-1" />);

    expect(await screen.findByText("16 nodes in 2 folders")).toBeInTheDocument();
  });

  it("names communities rather than folders when the build clustered", async () => {
    vi.mocked(backend.graphMap).mockResolvedValue(map({ grouped_by: "community" }));
    render(<GraphView workspaceId="ws-1" />);

    expect(await screen.findByText("16 nodes in 2 communities")).toBeInTheDocument();
  });

  it("tells the user when it is only showing part of the graph", async () => {
    // Silently drawing a capped subset would be the worst outcome here: the map
    // would look complete and quietly omit most of the repository.
    vi.mocked(backend.graphMap).mockResolvedValue(map({ truncated: true }));
    render(<GraphView workspaceId="ws-1" />);

    expect(await screen.findByRole("status")).toHaveTextContent(/Showing part of the graph/);
  });

  it("asks for the whole repository first, not a neighbourhood", async () => {
    vi.mocked(backend.graphMap).mockResolvedValue(map());
    render(<GraphView workspaceId="ws-1" />);

    await screen.findByRole("button", { name: /app\/llm/ });
    expect(backend.graphMap).toHaveBeenCalledWith("ws-1", {});
  });

  it("drills into a group by its group key, not as a node focus", async () => {
    // This test used to assert `{ focus: "app/llm" }` — and passed, because the
    // backend here is a mock. The real one resolves `focus` against node labels,
    // no node is called "app/llm" or "Community 0", and so drilling into any
    // group failed on every real graph. A group is its own request.
    vi.mocked(backend.graphMap).mockResolvedValue(map());
    render(<GraphView workspaceId="ws-1" />);

    fireEvent.dblClick(await screen.findByRole("button", { name: /app\/llm/ }));

    await waitFor(() =>
      expect(backend.graphMap).toHaveBeenCalledWith("ws-1", { group: "app/llm" }),
    );
  });

  it("sends a community's opaque key and shows its name", async () => {
    // graphify can give two communities the same name, so the key and the
    // label are different strings. The request carries the key; the reader
    // only ever sees the name.
    vi.mocked(backend.graphMap)
      .mockResolvedValueOnce(
        map({
          grouped_by: "community",
          nodes: [
            node({
              id: "group:community:7",
              label: "runtime.py",
              kind: "group",
              group: "community:7",
              size: 73,
            }),
          ],
          edges: [],
        }),
      )
      .mockResolvedValue(
        map({
          mode: "group",
          focus: "runtime.py",
          nodes: [
            node({ id: "n1", label: "GraphifyRuntime", file: "app/graph/runtime.py", line: 40 }),
          ],
          edges: [],
        }),
      );
    render(<GraphView workspaceId="ws-1" />);

    fireEvent.dblClick(await screen.findByRole("button", { name: /runtime\.py/ }));

    await waitFor(() =>
      expect(backend.graphMap).toHaveBeenLastCalledWith("ws-1", { group: "community:7" }),
    );
    expect(await screen.findByText(/In runtime\.py/)).toBeInTheDocument();
    expect(screen.queryByText(/community:7/)).not.toBeInTheDocument();
  });

  it("still drills into a real node as a focus, by id", async () => {
    vi.mocked(backend.graphMap)
      .mockResolvedValueOnce(
        map({
          mode: "group",
          focus: "runtime.py",
          nodes: [
            node({ id: "n1", label: "GraphifyRuntime", file: "app/graph/runtime.py", line: 40 }),
          ],
          edges: [],
        }),
      )
      .mockResolvedValue(map({ mode: "focus", focus: "GraphifyRuntime", edges: [] }));
    render(<GraphView workspaceId="ws-1" />);

    fireEvent.dblClick(await screen.findByRole("button", { name: /GraphifyRuntime/ }));

    await waitFor(() =>
      expect(backend.graphMap).toHaveBeenLastCalledWith("ws-1", {
        focus: "n1",
        depth: 2,
      }),
    );
  });

  it("offers a way back out of a drill-down", async () => {
    vi.mocked(backend.graphMap).mockResolvedValue(map());
    render(<GraphView workspaceId="ws-1" />);

    expect(screen.queryByRole("button", { name: /Back/ })).not.toBeInTheDocument();
    fireEvent.dblClick(await screen.findByRole("button", { name: /app\/llm/ }));

    const back = await screen.findByRole("button", { name: /Back to the previous view/ });
    fireEvent.click(back);

    await waitFor(() => expect(backend.graphMap).toHaveBeenLastCalledWith("ws-1", {}));
  });

  it("keeps the way back visible when a drill-down fails", async () => {
    // Stranding the user on an error with no way back to a view that worked
    // would make one bad node a dead end for the whole panel.
    vi.mocked(backend.graphMap)
      .mockResolvedValueOnce(map())
      .mockRejectedValueOnce(new Error("no node named 'app/llm' is in this graph"));
    render(<GraphView workspaceId="ws-1" />);

    fireEvent.dblClick(await screen.findByRole("button", { name: /app\/llm/ }));

    expect(await screen.findByText(/no node named/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Back/ })).toBeInTheDocument();
  });

  it("opens the file a selected node lives in", async () => {
    const onOpenFile = vi.fn();
    vi.mocked(backend.graphMap).mockResolvedValue(
      map({
        mode: "focus",
        focus: "build_loop",
        nodes: [node({ id: "n1", label: "build_loop", file: "app/agent/factory.py", line: 48 })],
        edges: [],
      }),
    );
    render(<GraphView workspaceId="ws-1" onOpenFile={onOpenFile} />);

    fireEvent.click(await screen.findByRole("button", { name: /build_loop/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Open file" }));

    expect(onOpenFile).toHaveBeenCalledWith("app/agent/factory.py", 48);
  });

  it("offers no file action for a node with no source file", async () => {
    vi.mocked(backend.graphMap).mockResolvedValue(map());
    render(<GraphView workspaceId="ws-1" onOpenFile={vi.fn()} />);

    fireEvent.click(await screen.findByRole("button", { name: /app\/llm/ }));

    expect(screen.queryByRole("button", { name: "Open file" })).not.toBeInTheDocument();
  });

  it("does not offer to explain a group, which graphify cannot resolve", async () => {
    vi.mocked(backend.graphMap).mockResolvedValue(map());
    render(<GraphView workspaceId="ws-1" onExplain={vi.fn()} />);

    fireEvent.click(await screen.findByRole("button", { name: /app\/llm/ }));

    expect(screen.queryByRole("button", { name: "Explain" })).not.toBeInTheDocument();
  });

  it("explains a real node by its unique id", async () => {
    // Labels are not unique: in this repository's own graph 410 of 1,879
    // nodes share one, including 44 methods all labelled `.__init__()`, and
    // `graphify explain ".__init__()"` answers "Ambiguous: matches 37 nodes"
    // instead of explaining anything. The id is exact.
    const onExplain = vi.fn();
    vi.mocked(backend.graphMap).mockResolvedValue(
      map({
        mode: "focus",
        focus: "parse",
        nodes: [node({ id: "n1", label: "parse" })],
        edges: [],
      }),
    );
    render(<GraphView workspaceId="ws-1" onExplain={onExplain} />);

    fireEvent.click(await screen.findByRole("button", { name: /parse/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Explain" }));

    expect(onExplain).toHaveBeenCalledWith("n1");
  });

  it("drills into and explains the node that was clicked when labels collide", async () => {
    const onExplain = vi.fn();
    const twins = [
      node({
        id: "app_agent_loop_init",
        label: ".__init__()",
        file: "app/agent/loop.py",
        line: 54,
      }),
      node({ id: "app_audit_init", label: ".__init__()", file: "app/audit.py", line: 12 }),
    ];
    vi.mocked(backend.graphMap).mockResolvedValue(
      map({ mode: "group", focus: "ChatMessage", nodes: twins, edges: [] }),
    );
    render(<GraphView workspaceId="ws-1" onExplain={onExplain} />);

    const second = (await screen.findAllByRole("button", { name: /__init__/ }))[1];
    fireEvent.click(second);
    fireEvent.click(await screen.findByRole("button", { name: "Explain" }));
    expect(onExplain).toHaveBeenCalledWith("app_audit_init");

    fireEvent.dblClick(second);
    await waitFor(() =>
      expect(backend.graphMap).toHaveBeenLastCalledWith("ws-1", {
        focus: "app_audit_init",
        depth: 2,
      }),
    );
  });

  it("reports a backend failure instead of drawing an empty map", async () => {
    vi.mocked(backend.graphMap).mockRejectedValue(new Error("no code graph is built"));
    render(<GraphView workspaceId="ws-1" />);

    expect(await screen.findByText(/no code graph is built/)).toBeInTheDocument();
  });

  it("says so when the graph has nothing to draw", async () => {
    vi.mocked(backend.graphMap).mockResolvedValue(
      map({ nodes: [], edges: [], total_nodes: 0, total_edges: 0 }),
    );
    render(<GraphView workspaceId="ws-1" />);

    expect(await screen.findByText(/nothing to draw/)).toBeInTheDocument();
  });

  it("survives a canvas with no 2D context, as in a headless renderer", async () => {
    // jsdom returns null from getContext. The component must still render its
    // controls rather than throwing on a null context.
    vi.mocked(backend.graphMap).mockResolvedValue(map());
    render(<GraphView workspaceId="ws-1" />);

    expect(await screen.findByRole("button", { name: "Fit the whole map" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Zoom in" })).toBeInTheDocument();
  });
});
