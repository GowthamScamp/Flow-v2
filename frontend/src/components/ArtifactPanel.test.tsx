import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ArtifactPanel } from "./ArtifactPanel";
import { ConfirmProvider } from "./ConfirmDialog";
import { useApp } from "../store/app";
import { useSession } from "../store/session";
import { useWorkspaceFiles } from "../store/workspaceFiles";

vi.mock("../api/client", () => ({
  backend: {
    sessions: vi.fn(async () => []),
    artifacts: vi.fn(async () => []),
    workspaceTree: vi.fn(async () => ({ entries: [] })),
    git: vi.fn(async () => ({ available: false, branch: null, status: [], error: null })),
    instructions: vi.fn(async () => ({ instructions: [] })),
    sources: vi.fn(async () => []),
    documents: vi.fn(async () => []),
  },
}));

// The map asks for a file by calling back; the drawing itself is not under test.
vi.mock("./GraphPanel", () => ({
  GraphPanel: ({ onOpenFile }: { onOpenFile?: (path: string, line: number | null) => void }) => (
    <button onClick={() => onOpenFile?.("src/deep.ts", 42)}>Open from the map</button>
  ),
}));

const workspace = {
  id: "w1",
  name: "sample-repo",
  path: "C:/repos/sample-repo",
  permission_mode: "supervised",
  execution_profile: "local",
} as never;

const checkpoint = {
  id: "c1",
  kind: "file_checkpoint",
  title: "src/app.ts",
  metadata: { path: "src/app.ts", diff: "--- a\n+++ b\n" },
} as never;

function tabNames(list = "Task details") {
  return within(screen.getByRole("tablist", { name: list }))
    .getAllByRole("tab")
    .map((node) => node.textContent?.replace(/\d+$/, "").trim());
}

describe("ArtifactPanel", () => {
  beforeEach(() => {
    localStorage.clear();
    useApp.setState({ artifactTab: "plan", artifactOpen: true });
    useSession.setState({
      mode: "work",
      hasSources: false,
      sessionId: null,
      timeline: [],
      artifacts: [],
      plan: [],
      adapters: null,
      capabilities: null,
    } as never);
  });

  // Steps, Outputs and In use are always there, in that order, so they are
  // where the eye expects them; the old panel grew and shrank a tab at a time.
  it("always offers Steps, Outputs and In use, and nothing else with no repository", () => {
    render(<ArtifactPanel workspace={undefined} mode="coding" />);
    expect(tabNames()).toEqual(["Steps", "Outputs", "In use"]);
  });

  it("adds Files and Graph once a Code session has a folder", () => {
    render(<ArtifactPanel workspace={workspace} mode="coding" />);
    expect(tabNames()).toEqual(["Steps", "Outputs", "In use", "Files", "Graph"]);
  });

  it("adds Changes once a checkpoint exists, with a count", () => {
    useSession.setState({ artifacts: [checkpoint] });
    render(<ArtifactPanel workspace={undefined} mode="coding" />);
    expect(tabNames()).toContain("Changes");
    expect(screen.getByText("1")).toBeInTheDocument();
  });

  it("puts research's report and sources under Outputs, and keeps them once it is off", () => {
    useSession.setState({ sessionId: "s1", mode: "work" });
    useApp.setState({ artifactTab: "report" });
    const { unmount } = render(<ArtifactPanel workspace={undefined} mode="work" />);
    expect(screen.queryByRole("tablist", { name: "Outputs" })).toBeNull();
    unmount();

    const panel = (mode: string) => (
      <ConfirmProvider>
        <ArtifactPanel workspace={undefined} mode={mode} />
      </ConfirmProvider>
    );
    useSession.setState({ mode: "research" });
    const { rerender } = render(panel("research"));
    expect(screen.getByRole("tab", { name: /Outputs/ })).toHaveAttribute("aria-selected", "true");
    expect(tabNames("Outputs")).toEqual(["Report", "Sources"]);

    // Its report is still in the task, and so are the sources it rests on.
    const report = {
      id: "p1",
      session_id: "s1",
      kind: "report",
      title: "Tides",
      content: "# Tides",
      metadata: { ephemeral: true },
    };
    act(() =>
      useSession.setState({ mode: "work", hasSources: true, artifacts: [report] as never }),
    );
    rerender(panel("work"));
    expect(tabNames("Outputs")).toEqual(["Report", "Sources"]);
  });

  it("says plainly when nothing has been made yet", () => {
    useApp.setState({ artifactTab: "canvas" });
    render(<ArtifactPanel workspace={undefined} mode="work" />);
    expect(screen.getByText("Nothing made yet")).toBeVisible();
  });

  it("lists the documents a Work task made under Outputs", () => {
    useApp.setState({ artifactTab: "canvas" });
    const wrote = {
      kind: "tool",
      id: "t1",
      toolCallId: "tc1",
      name: "office_write",
      args: { path: "plan.docx" },
      status: "ok",
      result: "Made C:\\Docs\\plan.docx (Word document, 9 bytes).",
    };
    useSession.setState({ timeline: [wrote] as never });
    render(<ArtifactPanel workspace={undefined} mode="work" />);

    const outputs = screen.getByRole("tabpanel", { name: /Outputs/ });
    expect(within(outputs).getByRole("heading", { name: "Documents" })).toBeVisible();
    expect(within(outputs).getByText("plan.docx")).toBeVisible();
    expect(screen.queryByText("Nothing made yet")).toBeNull();
  });

  it("does not read running output out over and over", () => {
    useSession.setState({
      busy: true,
      timeline: [ran({ status: "running", result: undefined, liveOutput: "line 1" })] as never,
    });
    render(<ArtifactPanel workspace={undefined} mode="coding" />);
    expect(screen.getByText("line 1").closest("[aria-live]")).toBeNull();
    act(() => useSession.setState({ busy: false }));
  });

  it("stops marking a step as in progress when the run has ended", () => {
    useSession.setState({
      busy: true,
      plan: [{ text: "Write it", status: "active" }] as never,
    });
    render(<ArtifactPanel workspace={undefined} mode="work" />);
    expect(screen.getByRole("img", { name: "In progress:" })).toHaveClass("active");

    act(() => useSession.setState({ busy: false }));
    expect(screen.queryByRole("img", { name: "In progress:" })).toBeNull();
    expect(screen.getByRole("img", { name: "Not finished:" })).not.toHaveClass("active");
  });

  const ran = (tool: Record<string, unknown>) => ({
    kind: "tool",
    id: "t1",
    toolCallId: "tc1",
    name: "read_file",
    args: { file_path: "a.ts" },
    status: "ok",
    result: "contents",
    ...tool,
  });

  it("lists what ran under the steps, in words, with its output folded", () => {
    useSession.setState({ timeline: [ran({})] as never });
    render(<ArtifactPanel workspace={undefined} mode="coding" />);
    const steps = screen.getByRole("tabpanel");
    expect(within(steps).getByText("What ran")).toBeVisible();
    const row = within(steps).getByRole("button", { name: "Read a.ts Done" });
    expect(row).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("contents")).toBeNull();

    fireEvent.click(row);

    expect(row).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("contents")).toBeVisible();
  });

  it("opens the output of a step that failed", () => {
    useSession.setState({
      timeline: [ran({ status: "error", result: "ERROR: no such file" })] as never,
    });
    render(<ArtifactPanel workspace={undefined} mode="coding" />);
    expect(screen.getByRole("button", { name: "Read a.ts Failed" })).toBeVisible();
    expect(screen.getByText("ERROR: no such file")).toBeVisible();
  });

  it("carries a file asked for on the map to the editor, which is not mounted yet", () => {
    useApp.setState({ artifactTab: "graph" });
    // Files stays unmounted here (its workspace call never answers), so the
    // request has to be waiting for it.
    const seen: unknown[] = [];
    const stop = useWorkspaceFiles.subscribe((state) => state.request && seen.push(state.request));
    render(
      <ConfirmProvider>
        <ArtifactPanel workspace={workspace} mode="coding" />
      </ConfirmProvider>,
    );

    fireEvent.click(screen.getByText("Open from the map"));
    stop();

    expect(useApp.getState().artifactTab).toBe("files");
    expect(seen[0]).toMatchObject({ workspaceId: "w1", path: "src/deep.ts", line: 42 });
  });

  it("starts the map over for another folder (B-327)", () => {
    // It asked the new folder for a file of the last one.
    useApp.setState({ artifactTab: "graph" });
    const panel = (id: string) => (
      <ConfirmProvider>
        <ArtifactPanel workspace={{ ...(workspace as object), id } as never} mode="coding" />
      </ConfirmProvider>
    );
    const { rerender } = render(panel("w1"));
    const first = screen.getByText("Open from the map");
    rerender(panel("w1"));
    expect(screen.getByText("Open from the map")).toBe(first);
    rerender(panel("w2"));
    expect(screen.getByText("Open from the map")).not.toBe(first);
  });

  it("gives a Work task its documents under In use, and no coding surfaces", async () => {
    useApp.setState({ artifactTab: "library" });
    useSession.setState({
      adapters: { llm: "ollama:m", search: "searxng", sandbox: "local", memory: "none" },
    } as never);
    render(
      <ConfirmProvider>
        <ArtifactPanel workspace={workspace} mode="work" />
      </ConfirmProvider>,
    );
    expect(tabNames()).toEqual(["Steps", "Outputs", "In use"]);
    expect(within(screen.getByRole("tabpanel")).getByText("Model and tools")).toBeVisible();
    expect(
      await within(screen.getByRole("tabpanel")).findByText(/Document library/i),
    ).toBeVisible();
  });

  it("says in plain words what is off, and lights nothing for it", () => {
    useApp.setState({ artifactTab: "library" });
    useSession.setState({
      adapters: { llm: "ollama:m", search: "none", sandbox: "no-exec", memory: "disabled" },
    } as never);
    render(
      <ConfirmProvider>
        <ArtifactPanel workspace={workspace} mode="coding" />
      </ConfirmProvider>,
    );
    const lit = (name: string) =>
      screen.getByText(name, { selector: "dt" }).parentElement?.querySelector(".run-dot.live");
    expect(screen.getAllByText("Off")).toHaveLength(2);
    expect(screen.getByText("Commands off")).toBeVisible();
    expect(lit("Model")).not.toBeNull();
    for (const name of ["Search", "Commands", "Memory"]) expect(lit(name)).toBeNull();
  });

  it("puts no heading over the model and tools before the task has connected", () => {
    useApp.setState({ artifactTab: "library" });
    useSession.setState({ adapters: null, capabilities: null } as never);
    render(
      <ConfirmProvider>
        <ArtifactPanel workspace={undefined} mode="work" />
      </ConfirmProvider>,
    );
    expect(screen.queryByText("Model and tools")).toBeNull();
  });

  it("does not count a stop the user asked for as a problem", () => {
    useSession.setState({
      timeline: [{ kind: "error", id: "e1", message: "Turn stopped.", code: "stopped" }] as never,
    });
    render(<ArtifactPanel workspace={undefined} mode="coding" />);
    expect(screen.getByRole("tab", { name: "Steps" })).toBeInTheDocument();
  });

  it("falls back to Steps when the selected tab loses its context", () => {
    useApp.setState({ artifactTab: "files" });
    render(<ArtifactPanel workspace={undefined} mode="coding" />);
    expect(useApp.getState().artifactTab).toBe("plan");
  });

  it("supports roving focus and automatic keyboard activation", () => {
    render(
      <ConfirmProvider>
        <ArtifactPanel workspace={workspace} mode="coding" onClose={vi.fn()} />
      </ConfirmProvider>,
    );
    const tabs = within(screen.getByRole("tablist", { name: "Task details" })).getAllByRole("tab");
    const close = screen.getByRole("button", { name: "Close the side panel" });

    expect(tabs[0]).toHaveAttribute("tabindex", "0");
    expect(tabs[1]).toHaveAttribute("tabindex", "-1");
    expect(screen.getByRole("tablist", { name: "Task details" })).not.toContainElement(close);
    expect(tabs[0]).toHaveAttribute("aria-controls", "artifact-panel-steps");
    expect(document.getElementById("artifact-panel-steps")).toHaveAttribute(
      "aria-labelledby",
      tabs[0].id,
    );
    tabs[0].focus();
    fireEvent.keyDown(tabs[0], { key: "ArrowRight" });

    expect(tabs[1]).toHaveFocus();
    expect(tabs[1]).toHaveAttribute("aria-selected", "true");
    expect(tabs[0]).toHaveAttribute("tabindex", "-1");
    expect(document.getElementById("artifact-panel-outputs")).toHaveAttribute(
      "aria-labelledby",
      tabs[1].id,
    );

    fireEvent.keyDown(tabs[1], { key: "End" });
    const last = within(screen.getByRole("tablist", { name: "Task details" })).getAllByRole("tab");
    expect(last[last.length - 1]).toHaveFocus();
    expect(last[last.length - 1]).toHaveAttribute("aria-selected", "true");
  });
});
