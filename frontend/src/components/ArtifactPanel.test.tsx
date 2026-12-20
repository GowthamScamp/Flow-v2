import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ArtifactPanel } from "./ArtifactPanel";
import { ConfirmProvider } from "./ConfirmDialog";
import { useApp } from "../store/app";
import { useSession } from "../store/session";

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

  it("puts a research task's report and sources under Outputs", () => {
    useSession.setState({ sessionId: "s1" });
    useApp.setState({ artifactTab: "report" });
    const { unmount } = render(<ArtifactPanel workspace={undefined} mode="coding" />);
    expect(screen.queryByRole("tablist", { name: "Outputs" })).toBeNull();
    unmount();

    render(
      <ConfirmProvider>
        <ArtifactPanel workspace={undefined} mode="research" />
      </ConfirmProvider>,
    );
    expect(screen.getByRole("tab", { name: /Outputs/ })).toHaveAttribute("aria-selected", "true");
    expect(tabNames("Outputs")).toEqual(["Report", "Sources"]);
  });

  it("says plainly when nothing has been made yet", () => {
    useApp.setState({ artifactTab: "canvas" });
    render(<ArtifactPanel workspace={undefined} mode="work" />);
    expect(screen.getByText("Nothing made yet")).toBeVisible();
  });

  it("lists what ran under the steps once a tool has run", () => {
    useSession.setState({
      timeline: [
        {
          kind: "tool",
          id: "t1",
          toolCallId: "tc1",
          name: "read_file",
          args: { path: "a.ts" },
          status: "ok",
          result: "contents",
        },
      ] as never,
    });
    render(<ArtifactPanel workspace={undefined} mode="coding" />);
    const steps = screen.getByRole("tabpanel");
    expect(within(steps).getByText("What ran")).toBeVisible();
    expect(within(steps).getByText("read_file")).toBeVisible();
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
