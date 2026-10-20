import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../../api/client";
import type {
  ArtifactRecord,
  CodeGraphDetails,
  CodeGraphEdgeDetails,
  CodeGraphStatus,
  CodeGraphView,
} from "../../api/types";
import { useCodeGraphLive } from "../../store/codeGraphLive";
import { FOCUS_COMPOSER_EVENT, useComposer } from "../../store/composer";
import { useSession } from "../../store/session";
import { GraphPanel } from "../GraphPanel";
import { askPrompt } from "./CodeGraphMap";

vi.mock("../../api/client", () => ({
  backend: {
    codeGraphStatus: vi.fn(),
    rebuildCodeGraph: vi.fn(),
    codeGraphView: vi.fn(),
    codeGraphNode: vi.fn(),
    codeGraphSearch: vi.fn(),
    codeGraphImpact: vi.fn(),
    codeGraphImpactOfFiles: vi.fn(),
    codeGraphEdge: vi.fn(),
    codeGraphPath: vi.fn(),
    codeGraphInsights: vi.fn(),
    codeGraphOverview: vi.fn(),
    codeGraphExport: vi.fn(),
    codeGraphGraphml: vi.fn(),
    readFile: vi.fn(),
  },
  ApiError: class ApiError extends Error {
    status = 500;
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
    viewNode("file:app/core.py", { rank: 9, degree: 4, churn: 12 }),
    viewNode("file:tests/test_core.py", { test: true, directory: "tests", community: 1 }),
  ],
  edges: [
    { source: "file:app/main.py", target: "file:app/core.py", kind: "imports", weight: 1 },
    { source: "file:tests/test_core.py", target: "file:app/core.py", kind: "tests", weight: 1 },
  ],
  truncated: false,
};

const ref = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  kind: id.startsWith("file:") ? "file" : "function",
  label: id.split(/[/#]/).pop() ?? id,
  qualname: id.startsWith("sym:") ? (id.split("#").pop() ?? null) : null,
  path: id.startsWith("file:") ? id.slice(5) : (id.slice(4).split("#")[0] ?? null),
  line: id.startsWith("sym:") ? 3 : null,
  ...over,
});

const coreDetails: CodeGraphDetails = {
  ...ref("file:app/core.py"),
  attributes: {},
  callers: [],
  callees: [],
  imports: [],
  imported_by: [ref("file:app/main.py", { edge: "imports", names: ["Base", "helper"] })],
  extends: [],
  subclasses: [],
  tested_by: [],
  contains: [],
  outline: [
    {
      id: "sym:app/core.py#Base",
      label: "Base",
      kind: "class",
      line: 1,
      end_line: 4,
      signature: "class Base:",
      children: [
        {
          id: "sym:app/core.py#Base.run",
          label: "run",
          kind: "method",
          line: 3,
          end_line: 4,
          signature: "def run(self):",
          children: [],
        },
      ],
    },
  ],
  metrics: { loc: 10, churn: 12, fan_in: 2, fan_out: 0 },
};

const helperDetails: CodeGraphDetails = {
  ...ref("sym:app/core.py#helper"),
  attributes: { signature: "def helper():", end_line: 5 },
  callers: [ref("sym:app/main.py#main", { edge: "calls" })],
  callees: [],
  imports: [],
  imported_by: [ref("file:app/main.py", { edge: "imports", names: ["helper"] })],
  extends: [],
  subclasses: [],
  tested_by: [],
  contains: [],
  outline: [],
  metrics: { loc: 3, churn: 12, fan_in: 1, fan_out: 0 },
};

const mainDetails: CodeGraphDetails = {
  ...ref("sym:app/main.py#main"),
  attributes: {},
  callers: [ref("sym:app/cli.py#run", { edge: "calls" })],
  callees: [ref("sym:app/core.py#helper", { edge: "calls" })],
  imports: [],
  imported_by: [],
  extends: [],
  subclasses: [],
  tested_by: [],
  contains: [],
  outline: [],
  metrics: { loc: 4, churn: 0, fan_in: 1, fan_out: 1 },
};

const connection: CodeGraphEdgeDetails = {
  source: ref("file:app/main.py"),
  target: ref("file:app/core.py"),
  kinds: ["calls", "imports"],
  names: ["Base", "helper"],
  imports: [
    {
      source: "app/main.py",
      target: "app/core.py",
      kind: "imports",
      names: ["Base", "helper"],
      lines: [1],
    },
  ],
  pairs: [
    {
      source: ref("sym:app/main.py#main"),
      target: ref("sym:app/core.py#helper"),
      kind: "calls",
      lines: [7],
    },
  ],
  occurrences: [
    { path: "app/main.py", line: 1, kind: "imports", text: "from app.core import Base, helper" },
    { path: "app/main.py", line: 7, kind: "calls", text: "return helper()" },
  ],
  files: [],
  total: 2,
};

function checkpoint(path: string): ArtifactRecord {
  return {
    id: `cp:${path}`,
    session_id: "s1",
    run_id: "r1",
    kind: "file_checkpoint",
    title: path,
    content: "",
    metadata: { path },
    created_at: 1,
    updated_at: 1,
  };
}

async function openFirstNode() {
  const list = await screen.findByRole("list", { name: /Nodes/ });
  fireEvent.click(within(list).getAllByRole("button")[0]);
  return screen.findByRole("region", { name: "Details for core.py" });
}

describe("the code map", () => {
  beforeEach(() => {
    // The key's open/closed choice is remembered between maps.
    window.localStorage.removeItem("flow:code-map-key");
    useCodeGraphLive.getState().reset();
    useSession.setState({ artifacts: [] });
    useComposer.getState().setDraft("");
    for (const mock of Object.values(backend)) vi.mocked(mock).mockReset();
    vi.mocked(backend.codeGraphStatus).mockResolvedValue(ready);
    vi.mocked(backend.codeGraphView).mockResolvedValue(filesView);
    vi.mocked(backend.codeGraphNode).mockImplementation(async (_ws, id) =>
      id === "sym:app/core.py#helper"
        ? helperDetails
        : id === "sym:app/main.py#main"
          ? mainDetails
          : coreDetails,
    );
    vi.mocked(backend.codeGraphSearch).mockResolvedValue([]);
    vi.mocked(backend.codeGraphEdge).mockResolvedValue(connection);
    vi.mocked(backend.readFile).mockResolvedValue({
      path: "app/core.py",
      content: "class Base:\n    pass\n\ndef helper():\n    return 1\n",
      sha256: "x",
      language: "py",
    });
  });

  it("grows over the whole window and back, keeping focus inside", async () => {
    render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /Nodes/ });

    fireEvent.click(screen.getByRole("button", { name: "Show the map over the whole window" }));
    const dialog = await screen.findByRole("dialog", { name: "Code map" });
    expect(dialog).toHaveClass("graph-panel-expanded");
    // With the room, the display options and the key open by themselves.
    expect(within(dialog).getByRole("button", { name: "Display" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(within(dialog).getByRole("button", { name: "Hide key" })).toBeInTheDocument();
    expect(dialog).toContainElement(document.activeElement as HTMLElement);

    // Tab from the last control wraps to the first.
    const buttons = within(dialog).getAllByRole("button");
    const last = buttons[buttons.length - 1];
    last.focus();
    fireEvent.keyDown(last, { key: "Tab" });
    expect(dialog).toContainElement(document.activeElement as HTMLElement);
    expect(document.activeElement).not.toBe(last);

    // Escape in the search only clears it.
    const search = within(dialog).getByLabelText("Find in the code graph");
    fireEvent.change(search, { target: { value: "help" } });
    fireEvent.keyDown(search, { key: "Escape" });
    expect(search).toHaveValue("");
    expect(screen.getByRole("dialog", { name: "Code map" })).toBeInTheDocument();

    fireEvent.keyDown(search, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(useCodeGraphLive.getState().expanded).toBe(false);
  });

  it("explains a connection with the names imported and the lines", async () => {
    const onOpenFile = vi.fn();
    render(<GraphPanel workspaceId="ws-1" onOpenFile={onOpenFile} />);
    const details = await openFirstNode();
    act(() => useCodeGraphLive.getState().setExpanded(true));

    expect(within(details).getByText("Base, helper")).toBeInTheDocument();
    fireEvent.click(within(details).getByRole("button", { name: "How it connects to main.py" }));

    const explained = await screen.findByRole("region", { name: /How main.py → core.py connect/ });
    expect(backend.codeGraphEdge).toHaveBeenCalledWith(
      "ws-1",
      "file:app/main.py",
      "file:app/core.py",
    );
    expect(within(explained).getByText("from app.core import Base, helper")).toBeInTheDocument();
    expect(explained.querySelector(".cg-chip-calls")).toHaveTextContent("calls");

    fireEvent.click(within(explained).getByText("return helper()"));
    expect(onOpenFile).toHaveBeenCalledWith("app/main.py", 7);
    // Opening the editor leaves the full window, where the editor is not.
    expect(useCodeGraphLive.getState().expanded).toBe(false);
  });

  it("shows a file's outline and a symbol's code and call hierarchy", async () => {
    render(<GraphPanel workspaceId="ws-1" />);
    const details = await openFirstNode();
    expect(within(details).getByRole("button", { name: /class Base/ })).toBeInTheDocument();
    expect(within(details).getByRole("button", { name: /method run/ })).toBeInTheDocument();
    expect(within(details).getByText("10 lines")).toBeInTheDocument();
    expect(within(details).getByText("12 commits")).toBeInTheDocument();

    vi.mocked(backend.codeGraphView).mockResolvedValue({
      ...filesView,
      nodes: [
        ...filesView.nodes,
        viewNode("sym:app/core.py#helper", { kind: "function", line: 3 }),
      ],
    });
    act(() => useCodeGraphLive.getState().requestFocus("sym:app/core.py#helper"));

    const symbol = await screen.findByRole("region", { name: "Details for helper" });
    // The code of the symbol, highlighted, with where it comes from. The
    // preview (and its highlighter) loads on first use, which takes a moment --
    // over ten seconds when the whole suite is transforming files at once.
    expect(
      await within(symbol).findByText("app/core.py:3–5", {}, { timeout: 30_000 }),
    ).toBeInTheDocument();
    expect(backend.readFile).toHaveBeenCalledWith("ws-1", "app/core.py");

    fireEvent.click(within(symbol).getByRole("button", { name: "Call hierarchy" }));
    // In "Called by" and in the hierarchy's first level.
    await waitFor(() =>
      expect(within(symbol).getAllByRole("button", { name: "main" })).toHaveLength(2),
    );
    fireEvent.click(within(symbol).getByRole("button", { name: "Expand main" }));
    expect(await within(symbol).findByRole("button", { name: "run" })).toBeInTheDocument();
    expect(backend.codeGraphNode).toHaveBeenCalledWith("ws-1", "sym:app/main.py#main");
    // The preview's highlighter is a lazy chunk; the wait above allows it
    // thirty seconds, so the test as a whole must allow more than that.
  }, 45_000);

  it("opens the folders level and toggles kinds of connection", async () => {
    render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /Nodes/ });

    // In the side panel the key starts folded away, leaving the map the room.
    expect(screen.queryByRole("list", { name: "Connection kinds" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Key" }));
    const kinds = screen.getByRole("list", { name: "Connection kinds" });
    const imports = within(kinds).getByRole("button", { name: "Imports" });
    expect(imports).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(imports);
    expect(imports).toHaveAttribute("aria-pressed", "false");

    fireEvent.click(screen.getByRole("button", { name: "Folders" }));
    await waitFor(() =>
      expect(backend.codeGraphView).toHaveBeenLastCalledWith(
        "ws-1",
        expect.objectContaining({ level: "folders", focus: undefined }),
      ),
    );
  });

  it("puts the list under a narrow map and folds it away", async () => {
    // jsdom does no layout: report the side panel's width to the map.
    const original = globalThis.ResizeObserver;
    globalThis.ResizeObserver = class {
      constructor(private readonly callback: ResizeObserverCallback) {}
      observe(target: Element) {
        this.callback(
          [{ target, contentRect: { width: 480, height: 700 } } as ResizeObserverEntry],
          this as unknown as ResizeObserver,
        );
      }
      unobserve() {}
      disconnect() {}
    };
    try {
      const { container } = render(<GraphPanel workspaceId="ws-1" />);
      await screen.findByRole("list", { name: /Nodes/ });
      expect(container.querySelector(".cg-map")).toHaveClass("cg-map-narrow");

      fireEvent.click(screen.getByRole("button", { name: "Hide the list" }));
      expect(screen.queryByRole("list", { name: /Nodes/ })).not.toBeInTheDocument();
      const show = screen.getByRole("button", { name: "Show the list" });
      expect(show).toHaveAttribute("aria-expanded", "false");

      fireEvent.click(show);
      const list = await screen.findByRole("list", { name: /Nodes/ });
      // Selecting a node shows its details in the same place.
      fireEvent.click(within(list).getAllByRole("button")[0]);
      expect(await screen.findByRole("region", { name: "Details for core.py" })).toBeVisible();
      expect(screen.getByRole("button", { name: "Hide details" })).toBeInTheDocument();
    } finally {
      globalThis.ResizeObserver = original;
    }
  });

  it("explains how to read the map, and closes the help on Escape", async () => {
    render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /Nodes/ });
    const help = screen.getByRole("button", { name: "How to read and use the map" });

    fireEvent.click(help);
    expect(help).toHaveAttribute("aria-expanded", "true");
    const card = screen.getByText("Reading the map").closest(".cg-card") as HTMLElement;
    expect(card).toBeVisible();
    expect(card).toHaveTextContent("Click a line between two dots");

    fireEvent.keyDown(within(card).getByRole("button", { name: "Close the help" }), {
      key: "Escape",
    });
    expect(card).not.toBeVisible();
    expect(document.activeElement).toBe(help);
  });

  it("remembers whether the colour key was left open", async () => {
    const first = render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /Nodes/ });
    fireEvent.click(screen.getByRole("button", { name: "Key" }));
    expect(screen.getByRole("button", { name: "Hide key" })).toBeInTheDocument();
    first.unmount();

    render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /Nodes/ });

    expect(screen.getByRole("button", { name: "Hide key" })).toBeInTheDocument();
  });

  it("lights this conversation's changes and what depends on them", async () => {
    useSession.setState({ artifacts: [checkpoint("app/core.py"), checkpoint("app/core.py")] });
    vi.mocked(backend.codeGraphImpactOfFiles).mockResolvedValue({
      count: 3,
      files: ["app/main.py"],
      file_count: 1,
      tests: ["tests/test_core.py"],
      nodes: [],
      changed: ["app/core.py"],
    });
    render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /Nodes/ });

    const changes = screen.getByRole("button", { name: /Changes \(1\)/ });
    fireEvent.click(changes);

    expect(
      await screen.findByText(
        "1 changed file · 1 file depends on them · tests: tests/test_core.py",
      ),
    ).toBeInTheDocument();
    expect(backend.codeGraphImpactOfFiles).toHaveBeenCalledWith("ws-1", ["app/core.py"]);
    expect(changes).toHaveAttribute("aria-pressed", "true");
    const display = screen.getByRole("button", { name: "Display" });
    expect(display).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(display);
    expect(screen.getByRole("option", { name: "Changed here" })).toBeInTheDocument();
  });

  it("puts a question about a node in the composer, unsent", async () => {
    const focused = vi.fn();
    window.addEventListener(FOCUS_COMPOSER_EVENT, focused);
    render(<GraphPanel workspaceId="ws-1" />);
    const details = await openFirstNode();
    act(() => useCodeGraphLive.getState().setExpanded(true));

    fireEvent.click(within(details).getByRole("button", { name: /Ask in chat/ }));

    expect(useComposer.getState().draft).toMatch(/^Explain app\/core.py: what it is for/);
    expect(focused).toHaveBeenCalled();
    expect(useCodeGraphLive.getState().expanded).toBe(false);
    window.removeEventListener(FOCUS_COMPOSER_EVENT, focused);
  });
});

describe("insights and imports", () => {
  beforeEach(() => {
    useCodeGraphLive.getState().reset();
    useSession.setState({ artifacts: [] });
    for (const mock of Object.values(backend)) vi.mocked(mock).mockReset();
    vi.mocked(backend.codeGraphStatus).mockResolvedValue(ready);
    vi.mocked(backend.codeGraphView).mockResolvedValue(filesView);
    vi.mocked(backend.codeGraphSearch).mockResolvedValue([]);
    vi.mocked(backend.codeGraphNode).mockResolvedValue(coreDetails);
  });

  it("ranks hotspots in Insights and opens one on the map", async () => {
    vi.mocked(backend.codeGraphInsights).mockResolvedValue({
      entry_points: [],
      hubs: [],
      cycles: [],
      orphans: [],
      communities: [],
      hotspots: [{ path: "app/core.py", churn: 12, loc: 340, score: 1 }],
    });
    render(<GraphPanel workspaceId="ws-1" />);
    fireEvent.click(await screen.findByRole("tab", { name: "Insights" }));

    expect(await screen.findByText("12 commits · 340 lines")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "app/core.py" }));
    expect(screen.getByRole("tab", { name: "Map" })).toHaveAttribute("aria-selected", "true");
  });

  it("lists the workspace's own imports apart from external ones", async () => {
    vi.mocked(backend.codeGraphNode).mockResolvedValue({
      ...coreDetails,
      imports: [
        ref("file:app/util.py", { edge: "imports", names: ["slug"] }),
        {
          ...ref("pkg:typing", { edge: "imports", names: ["Any"] }),
          kind: "package",
          label: "typing",
          path: null,
        },
      ],
    });
    render(<GraphPanel workspaceId="ws-1" />);
    const details = await openFirstNode();

    const own = within(details)
      .getByRole("heading", { name: /^Imports/ })
      .closest("section");
    const external = within(details)
      .getByRole("heading", { name: /External imports/ })
      .closest("section");
    expect(own).toHaveTextContent("util.py");
    expect(own).not.toHaveTextContent("typing");
    expect(external).toHaveTextContent("typing");
  });
});

describe("askPrompt", () => {
  it("asks the right question for each kind of node", () => {
    expect(
      askPrompt({ kind: "function", label: "run", qualname: "App.run", path: "a.py", line: 4 }),
    ).toContain("`App.run` (a.py:4)");
    expect(askPrompt({ kind: "directory", label: "app", path: "app", line: null })).toContain(
      "overview of the app folder",
    );
    expect(askPrompt({ kind: "package", label: "react", path: null, line: null })).toContain(
      "use the react package",
    );
  });
});
