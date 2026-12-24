import {
  act,
  configure,
  fireEvent,
  getConfig,
  render,
  renderHook,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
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
import { CallHierarchy } from "./CallHierarchy";
import { askPrompt, focusRatio } from "./CodeGraphMap";
import { useReducedMotion } from "./useReducedMotion";

vi.mock("../../api/client", () => ({
  backend: {
    git: vi.fn(),
    codeGraphStatus: vi.fn(),
    rebuildCodeGraph: vi.fn(),
    codeGraphView: vi.fn(),
    codeGraphNode: vi.fn(),
    codeGraphSearch: vi.fn(),
    codeGraphImpact: vi.fn(),
    codeGraphImpactOfFiles: vi.fn(),
    codeGraphEdge: vi.fn(),
    codeGraphInsights: vi.fn(),
    codeGraphOverview: vi.fn(),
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
  const list = await screen.findByRole("list", { name: /^(Files|Symbols) \(/ });
  fireEvent.click(within(list).getAllByRole("button")[0]);
  return screen.findByRole("region", { name: "Details for core.py" });
}

describe("the code map", { timeout: 30_000 }, () => {
  // The map, its layout and its previews load lazily. On a shared CI runner,
  // with coverage on and the whole suite transforming files at once, the
  // first render has taken over a second, the default wait (B-221).
  let defaultWait = 1_000;
  beforeAll(() => {
    defaultWait = getConfig().asyncUtilTimeout;
    configure({ asyncUtilTimeout: 10_000 });
  });
  afterAll(() => configure({ asyncUtilTimeout: defaultWait }));

  beforeEach(() => {
    // The key's open/closed choice is remembered between maps.
    window.localStorage.removeItem("flow:code-map-key");
    window.localStorage.removeItem("flow:code-map:ws-1");
    useCodeGraphLive.getState().reset();
    useSession.setState({ artifacts: [] });
    useComposer.getState().setDraft("");
    for (const mock of Object.values(backend)) vi.mocked(mock).mockReset();
    vi.mocked(backend.git).mockResolvedValue({
      available: false,
      branch: null,
      status: [],
      error: null,
    });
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
    await screen.findByRole("list", { name: /^(Files|Symbols) \(/ });

    fireEvent.click(screen.getByRole("button", { name: "Show the map over the whole window" }));
    const dialog = await screen.findByRole("dialog", { name: "Code map" });
    expect(dialog).toHaveClass("graph-panel-expanded");
    // With the room, the key opens by itself; the filters wait to be asked.
    expect(within(dialog).getByRole("button", { name: "Filters" })).toHaveAttribute(
      "aria-expanded",
      "false",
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

  // An open connection kept its old lines, so a click opened the wrong one.
  it("reads an open connection again when the code changes, without blanking it", async () => {
    render(<GraphPanel workspaceId="ws-1" />);
    const details = await openFirstNode();
    fireEvent.click(within(details).getByRole("button", { name: "How it connects to main.py" }));
    const explained = await screen.findByRole("region", { name: /How main.py → core.py connect/ });
    expect(await within(explained).findByText("app/main.py:7")).toBeInTheDocument();
    let answer!: (found: CodeGraphEdgeDetails) => void;
    vi.mocked(backend.codeGraphEdge).mockReturnValue(
      new Promise((resolve) => {
        answer = resolve;
      }),
    );

    act(() => useCodeGraphLive.getState().updated(["app/main.py"], 2));
    await waitFor(() => expect(backend.codeGraphEdge).toHaveBeenCalledTimes(2));
    expect(within(explained).getByText("app/main.py:7")).toBeInTheDocument();

    await act(async () =>
      answer({
        ...connection,
        occurrences: [{ path: "app/main.py", line: 21, kind: "calls", text: "return helper()" }],
      }),
    );
    expect(within(explained).getByText("app/main.py:21")).toBeInTheDocument();
    expect(within(explained).queryByText("app/main.py:7")).not.toBeInTheDocument();
  });

  it("reads the call tree again when the code changes, keeping its branches open", async () => {
    const onJump = vi.fn();
    const tree = (refreshKey: number) => (
      <CallHierarchy
        workspaceId="ws-1"
        root="sym:app/core.py#helper"
        refreshKey={refreshKey}
        onJump={onJump}
      />
    );
    const { rerender } = render(tree(0));
    fireEvent.click(await screen.findByRole("button", { name: "Expand main" }));
    expect(await screen.findByRole("button", { name: "run" })).toBeInTheDocument();
    vi.mocked(backend.codeGraphNode).mockImplementation(async (_ws, id) =>
      id === "sym:app/main.py#main"
        ? { ...mainDetails, callers: [ref("sym:app/web.py#serve", { edge: "calls" })] }
        : helperDetails,
    );

    rerender(tree(1));

    expect(await screen.findByRole("button", { name: "serve" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "run" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Collapse main" })).toBeInTheDocument();
  });

  it("counts again, and reads the overview again, after an edit", async () => {
    vi.mocked(backend.codeGraphOverview).mockResolvedValue({
      languages: { python: 3 },
      external_packages: ["requests"],
      areas: [],
      entry_points: [],
      hubs: [],
      cycles: 0,
    });
    vi.mocked(backend.codeGraphInsights).mockResolvedValue({
      entry_points: [],
      hubs: [],
      cycles: [],
      orphans: [],
      communities: [],
      hotspots: [],
    });
    render(<GraphPanel workspaceId="ws-1" />);
    fireEvent.click(await screen.findByRole("tab", { name: "Overview" }));
    await screen.findByText("requests");
    expect(screen.getByText("3 files · 5 symbols · 9 links")).toBeInTheDocument();
    vi.mocked(backend.codeGraphStatus).mockResolvedValue({ ...ready, files: 4, version: 2 });

    act(() => useCodeGraphLive.getState().updated(["app/new.py"], 2));

    expect(await screen.findByText("4 files · 5 symbols · 9 links")).toBeInTheDocument();
    await waitFor(() => expect(backend.codeGraphOverview).toHaveBeenCalledTimes(2));
  });

  it("holds still when Flow's own Reduce motion is on, not only the system's", async () => {
    const { result } = renderHook(() => useReducedMotion());
    expect(result.current).toBe(false);
    document.documentElement.classList.add("reduced-motion");
    try {
      await waitFor(() => expect(result.current).toBe(true));
    } finally {
      document.documentElement.classList.remove("reduced-motion");
    }
    await waitFor(() => expect(result.current).toBe(false));
  });

  it("shows a file's outline and a symbol's code and call hierarchy", async () => {
    render(<GraphPanel workspaceId="ws-1" />);
    const details = await openFirstNode();
    expect(within(details).getByRole("button", { name: /class Base/ })).toBeInTheDocument();
    expect(within(details).getByRole("button", { name: /method run/ })).toBeInTheDocument();
    expect(within(details).getByText("10 lines")).toBeInTheDocument();
    // Churn says how often a file changed, not what it does: it is gone.
    expect(within(details).queryByText(/commits/)).not.toBeInTheDocument();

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

  it("opens the folders level, with a key to the kinds of connection", async () => {
    render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /^(Files|Symbols) \(/ });

    // In the side panel the key starts folded away, leaving the map the room.
    expect(screen.queryByRole("list", { name: "Connection kinds" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Key" }));
    const kinds = screen.getByRole("list", { name: "Connection kinds" });
    // A key to read, not a set of switches.
    expect(within(kinds).getByText("Imports")).toBeInTheDocument();
    expect(within(kinds).queryByRole("button")).not.toBeInTheDocument();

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
      await screen.findByRole("list", { name: /^(Files|Symbols) \(/ });
      expect(container.querySelector(".cg-map")).toHaveClass("cg-map-narrow");

      fireEvent.click(screen.getByRole("button", { name: "Hide the list" }));
      expect(screen.queryByRole("list", { name: /^(Files|Symbols) \(/ })).not.toBeInTheDocument();
      const show = screen.getByRole("button", { name: "Show the list" });
      expect(show).toHaveAttribute("aria-expanded", "false");

      fireEvent.click(show);
      const list = await screen.findByRole("list", { name: /^(Files|Symbols) \(/ });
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
    await screen.findByRole("list", { name: /^(Files|Symbols) \(/ });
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
    await screen.findByRole("list", { name: /^(Files|Symbols) \(/ });
    fireEvent.click(screen.getByRole("button", { name: "Key" }));
    expect(screen.getByRole("button", { name: "Hide key" })).toBeInTheDocument();
    first.unmount();

    render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /^(Files|Symbols) \(/ });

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
    await screen.findByRole("list", { name: /^(Files|Symbols) \(/ });

    const changes = screen.getByRole("button", { name: /Changes \(1\)/ });
    fireEvent.click(changes);

    expect(
      await screen.findByText("1 changed file · 1 file depends on them · 1 test file"),
    ).toBeInTheDocument();
    expect(backend.codeGraphImpactOfFiles).toHaveBeenCalledWith("ws-1", ["app/core.py"]);
    expect(changes).toHaveAttribute("aria-pressed", "true");
  });

  it("hides tests until asked, and remembers the choice for the workspace", async () => {
    const first = render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /^Files \(/ });
    expect(vi.mocked(backend.codeGraphView).mock.calls[0]?.[1]?.hide).toContain("tests");

    fireEvent.click(screen.getByRole("button", { name: "Show them" }));

    await waitFor(() => {
      const last = vi.mocked(backend.codeGraphView).mock.lastCall;
      expect(last?.[1]?.hide).not.toContain("tests");
    });
    first.unmount();
    vi.mocked(backend.codeGraphView).mockClear();

    render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /^Files \(/ });
    expect(vi.mocked(backend.codeGraphView).mock.calls[0]?.[1]?.hide).not.toContain("tests");
  });

  it("opens where it was left, level included", async () => {
    const first = render(<GraphPanel workspaceId="ws-1" />);
    await screen.findByRole("list", { name: /^Files \(/ });
    fireEvent.click(screen.getByRole("button", { name: "Folders" }));
    await waitFor(() =>
      expect(vi.mocked(backend.codeGraphView).mock.lastCall?.[1]?.level).toBe("folders"),
    );
    first.unmount();
    vi.mocked(backend.codeGraphView).mockClear();

    render(<GraphPanel workspaceId="ws-1" />);

    await waitFor(() =>
      expect(vi.mocked(backend.codeGraphView).mock.calls[0]?.[1]?.level).toBe("folders"),
    );
  });

  it("says where each file lives, so three base.py can be told apart", async () => {
    render(<GraphPanel workspaceId="ws-1" />);
    const list = await screen.findByRole("list", { name: /^Files \(/ });
    expect(within(list).getAllByText(/^app · \d+ links?$/).length).toBeGreaterThan(0);
  });

  it("lists what a change reaches: tests to run, then dependents by folder", async () => {
    vi.mocked(backend.codeGraphImpact).mockResolvedValue({
      count: 4,
      files: ["app/main.py", "web/ui.py", "web/api.py", "tests/test_core.py"],
      file_count: 4,
      tests: ["tests/test_core.py"],
      nodes: [],
      changed: [],
    });
    render(<GraphPanel workspaceId="ws-1" onOpenFile={vi.fn()} />);
    const details = await openFirstNode();

    fireEvent.click(within(details).getByRole("button", { name: /Impact/ }));

    const panel = await screen.findByRole("region", { name: /^What changing .* reaches$/ });
    expect(within(panel).getByText("4 files can be affected.", { exact: false })).toBeVisible();
    expect(within(panel).getByRole("button", { name: "tests/test_core.py" })).toBeVisible();
    // Largest folder first; the test is listed once, under the tests.
    const folders = within(panel)
      .getAllByRole("button", { expanded: true })
      .map((item) => item.textContent);
    expect(folders).toEqual(["web2", "app1"]);

    // Opening one result keeps the way back to the rest of the list.
    fireEvent.click(within(panel).getByRole("button", { name: "web/ui.py" }));
    fireEvent.click(await screen.findByRole("button", { name: "Show the list" }));
    expect(await screen.findByRole("region", { name: /^What changing .* reaches$/ })).toBeVisible();
  });

  it("turns an impact into a question for the agent, unsent", async () => {
    vi.mocked(backend.codeGraphImpact).mockResolvedValue({
      count: 1,
      files: ["app/main.py"],
      file_count: 1,
      tests: ["tests/test_core.py"],
      nodes: [],
      changed: [],
    });
    render(<GraphPanel workspaceId="ws-1" />);
    const details = await openFirstNode();
    fireEvent.click(within(details).getByRole("button", { name: /Impact/ }));
    const panel = await screen.findByRole("region", { name: /^What changing .* reaches$/ });

    fireEvent.click(within(panel).getByRole("button", { name: /Ask in chat/ }));

    const draft = useComposer.getState().draft;
    expect(draft).toContain("I am about to change");
    expect(draft).toContain("tests/test_core.py");
  });

  it("includes uncommitted files in Changes, not only this conversation's", async () => {
    useSession.setState({ artifacts: [checkpoint("app/core.py")] });
    vi.mocked(backend.git).mockResolvedValue({
      available: true,
      branch: "main",
      status: [" M app/main.py", "?? notes/"],
      error: null,
    });
    vi.mocked(backend.codeGraphImpactOfFiles).mockResolvedValue({
      count: 0,
      files: [],
      file_count: 0,
      tests: [],
      nodes: [],
      changed: ["app/core.py", "app/main.py"],
    });
    render(<GraphPanel workspaceId="ws-1" />);

    fireEvent.click(await screen.findByRole("button", { name: "Changes (2)" }));

    await screen.findByRole("region", { name: "What your changes reach" });
    expect(backend.codeGraphImpactOfFiles).toHaveBeenCalledWith("ws-1", [
      "app/core.py",
      "app/main.py",
    ]);
  });

  it("goes back and forward through what was opened", async () => {
    vi.mocked(backend.codeGraphNode).mockImplementation(async (_ws, id) => ({
      ...coreDetails,
      id,
      qualname: null,
      label: id,
    }));
    render(<GraphPanel workspaceId="ws-1" />);
    const nodes = await screen.findByRole("list", { name: /^Files \(/ });
    fireEvent.click(within(nodes).getAllByRole("button")[0]);
    const opened = await screen.findByRole("region", { name: /^Details for file:/ });
    const firstName = opened.getAttribute("aria-label");
    // Nothing to go back to yet.
    expect(within(opened).queryByRole("button", { name: "Back" })).not.toBeInTheDocument();

    fireEvent.click(within(opened).getByRole("button", { name: "Close details" }));
    const again = await screen.findByRole("list", { name: /^Files \(/ });
    fireEvent.click(within(again).getAllByRole("button")[1]);
    const later = await screen.findByRole("region", { name: /^Details for file:/ });
    await waitFor(() => expect(later.getAttribute("aria-label")).not.toBe(firstName));
    const secondName = later.getAttribute("aria-label");

    fireEvent.click(within(later).getByRole("button", { name: "Back" }));
    await waitFor(() =>
      expect(screen.getByRole("region", { name: /^Details for file:/ })).toHaveAttribute(
        "aria-label",
        firstName,
      ),
    );

    fireEvent.click(screen.getByRole("button", { name: "Forward" }));
    await waitFor(() =>
      expect(screen.getByRole("region", { name: /^Details for file:/ })).toHaveAttribute(
        "aria-label",
        secondName,
      ),
    );

    // The same from the keyboard: Alt+Left and Alt+Right, as in a browser.
    const map = document.querySelector<HTMLElement>(".cg-map");
    expect(map).not.toBeNull();
    fireEvent.keyDown(map as HTMLElement, { key: "ArrowLeft", altKey: true });
    await waitFor(() =>
      expect(screen.getByRole("region", { name: /^Details for file:/ })).toHaveAttribute(
        "aria-label",
        firstName,
      ),
    );
    fireEvent.keyDown(map as HTMLElement, { key: "ArrowRight", altKey: true });
    await waitFor(() =>
      expect(screen.getByRole("region", { name: /^Details for file:/ })).toHaveAttribute(
        "aria-label",
        secondName,
      ),
    );
  });

  it("offers a question about an area, and a copy of a path", async () => {
    expect(askPrompt({ kind: "community", label: "app", path: null, line: null })).toContain(
      "the app area",
    );
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<GraphPanel workspaceId="ws-1" />);
    const details = await openFirstNode();

    fireEvent.click(within(details).getByRole("button", { name: "Copy path" }));

    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(1));
    expect(writeText.mock.calls[0]?.[0]).toContain("/");
  });

  it("shows a long list of tests a few at a time", async () => {
    const tests = [...Array(20).keys()].map((index) => `tests/test_${index}.py`);
    vi.mocked(backend.codeGraphImpact).mockResolvedValue({
      count: 20,
      files: tests,
      file_count: 20,
      tests,
      nodes: [],
      changed: [],
    });
    render(<GraphPanel workspaceId="ws-1" />);
    const details = await openFirstNode();
    fireEvent.click(within(details).getByRole("button", { name: /Impact/ }));
    const panel = await screen.findByRole("region", { name: /^What changing .* reaches$/ });

    expect(within(panel).queryByRole("button", { name: "tests/test_19.py" })).toBeNull();
    fireEvent.click(within(panel).getByRole("button", { name: "and 8 more" }));
    expect(within(panel).getByRole("button", { name: "tests/test_19.py" })).toBeVisible();
  });

  it("keeps only the controls that help read the code", async () => {
    render(<GraphPanel workspaceId="ws-1" />);
    const details = await openFirstNode();

    // Filters hide tests and external packages; nothing else is switchable.
    fireEvent.click(screen.getByRole("button", { name: "Filters" }));
    const filters = screen.getByRole("dialog", { name: "Filters" });
    expect(
      within(filters)
        .getAllByRole("checkbox")
        .map((box) => box.closest("label")?.textContent),
    ).toEqual(["Tests", "External packages"]);
    expect(within(filters).getByRole("checkbox", { name: "External packages" })).toBeChecked();
    expect(within(filters).getByRole("checkbox", { name: "Tests" })).toBeChecked();
    for (const removed of ["Layout", "Colour", "Size", "Hops"]) {
      expect(within(filters).queryByText(removed)).not.toBeInTheDocument();
    }
    expect(screen.queryByLabelText("Export the graph")).not.toBeInTheDocument();
    expect(
      within(details).queryByRole("button", { name: /Path from here/ }),
    ).not.toBeInTheDocument();
    expect(within(details).getByRole("button", { name: /Impact/ })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Insights" })).not.toBeInTheDocument();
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

describe("the overview and imports", () => {
  beforeEach(() => {
    useCodeGraphLive.getState().reset();
    useSession.setState({ artifacts: [] });
    window.localStorage.removeItem("flow:code-map:ws-1");
    for (const mock of Object.values(backend)) vi.mocked(mock).mockReset();
    vi.mocked(backend.git).mockResolvedValue({
      available: false,
      branch: null,
      status: [],
      error: null,
    });
    vi.mocked(backend.codeGraphStatus).mockResolvedValue(ready);
    vi.mocked(backend.codeGraphView).mockResolvedValue(filesView);
    vi.mocked(backend.codeGraphSearch).mockResolvedValue([]);
    vi.mocked(backend.codeGraphNode).mockResolvedValue(coreDetails);
  });

  it("ranks the most-used files in the overview and opens one on the map", async () => {
    vi.mocked(backend.codeGraphOverview).mockResolvedValue({
      languages: { python: 3 },
      external_packages: ["requests"],
      areas: [],
      entry_points: ["app/main.py"],
      hubs: [],
      cycles: 0,
    });
    vi.mocked(backend.codeGraphInsights).mockResolvedValue({
      entry_points: [],
      hubs: [ref("file:app/core.py", { degree: 7, rank: 0.4 })],
      cycles: [],
      orphans: [ref("sym:app/core.py#unused")],
      communities: [],
      hotspots: [{ path: "app/core.py", churn: 12, loc: 340, score: 1 }],
    });
    render(<GraphPanel workspaceId="ws-1" />);
    fireEvent.click(await screen.findByRole("tab", { name: "Overview" }));

    expect(await screen.findByText("7 links")).toBeInTheDocument();
    expect(screen.getByText("requests")).toBeInTheDocument();
    expect(screen.getByText(/python 3 files/)).toBeInTheDocument();
    // Hotspots and "unreferenced" symbols were noise for a first read.
    expect(screen.queryByText(/12 commits/)).not.toBeInTheDocument();
    expect(screen.queryByText("unused")).not.toBeInTheDocument();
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

describe("focusRatio", () => {
  it("zooms in to at most 0.4 and never carries a broken camera forward", () => {
    expect(focusRatio(1)).toBe(0.4);
    expect(focusRatio(0.1)).toBe(0.1);
    // Sigma's zero-duration animation once left NaN here; the jump to a
    // symbol then animated to NaN and the map stayed blank.
    expect(focusRatio(Number.NaN)).toBe(0.4);
    expect(focusRatio(0)).toBe(0.4);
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
