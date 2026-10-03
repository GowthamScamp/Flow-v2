import { fireEvent, render, screen } from "@testing-library/react";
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

function tabNames() {
  return screen.getAllByRole("tab").map((node) => node.textContent?.replace(/\d+$/, "").trim());
}

describe("ArtifactPanel", () => {
  beforeEach(() => {
    localStorage.clear();
    useApp.setState({ artifactTab: "plan", artifactOpen: true });
    useSession.setState({ sessionId: null, timeline: [], artifacts: [], plan: [] });
  });

  // The old shell showed five surface tabs, four inspector tabs, and four bottom
  // tabs regardless of whether any of them had content.
  it("shows only Plan when the run has produced nothing", () => {
    render(<ArtifactPanel workspace={undefined} mode="coding" />);
    expect(tabNames()).toEqual(["Plan"]);
  });

  it("adds Files once a workspace is selected", () => {
    render(<ArtifactPanel workspace={workspace} mode="coding" />);
    expect(tabNames()).toContain("Files");
  });

  it("adds Changes once a checkpoint exists, with a count", () => {
    useSession.setState({ artifacts: [checkpoint] });
    render(<ArtifactPanel workspace={undefined} mode="coding" />);
    expect(tabNames()).toContain("Changes");
    expect(screen.getByText("1")).toBeInTheDocument();
  });

  it("offers research surfaces only in a research conversation", () => {
    useSession.setState({ sessionId: "s1" });
    const { unmount } = render(<ArtifactPanel workspace={undefined} mode="coding" />);
    expect(tabNames()).not.toContain("Sources");
    unmount();

    render(<ArtifactPanel workspace={undefined} mode="research" />);
    expect(tabNames()).toEqual(expect.arrayContaining(["Sources", "Report"]));
  });

  it("adds Trace once a tool has run", () => {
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
    expect(tabNames()).toContain("Trace");
  });

  it("gives a chat conversation its library, not coding surfaces", () => {
    // Chat used to render no artifact panel at all, so the library tab it was
    // given here could never be reached.
    render(
      <ConfirmProvider>
        <ArtifactPanel workspace={workspace} mode="chat" />
      </ConfirmProvider>,
    );
    expect(tabNames()).toEqual(["Library"]);
  });

  it("does not count a stop the user asked for as a problem", () => {
    useSession.setState({
      timeline: [{ kind: "error", id: "e1", message: "Turn stopped.", code: "stopped" }] as never,
    });
    render(<ArtifactPanel workspace={undefined} mode="coding" />);
    expect(tabNames()).toEqual(["Plan"]);
  });

  it("falls back to an available tab when the selected one loses its context", () => {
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
    const tabs = screen.getAllByRole("tab");
    const close = screen.getByRole("button", { name: "Close artifact panel" });

    expect(tabs[0]).toHaveAttribute("tabindex", "0");
    expect(tabs[1]).toHaveAttribute("tabindex", "-1");
    expect(screen.getByRole("tablist", { name: "Artifact views" })).not.toContainElement(close);
    expect(tabs[0]).toHaveAttribute("aria-controls", "artifact-panel-plan");
    expect(document.getElementById("artifact-panel-plan")).toHaveAttribute(
      "aria-labelledby",
      tabs[0].id,
    );
    tabs[0].focus();
    fireEvent.keyDown(tabs[0], { key: "ArrowRight" });

    expect(tabs[1]).toHaveFocus();
    expect(tabs[1]).toHaveAttribute("aria-selected", "true");
    expect(tabs[0]).toHaveAttribute("tabindex", "-1");
    expect(document.getElementById("artifact-panel-files")).toHaveAttribute(
      "aria-labelledby",
      tabs[1].id,
    );

    fireEvent.keyDown(tabs[1], { key: "End" });
    expect(tabs[tabs.length - 1]).toHaveFocus();
    expect(tabs[tabs.length - 1]).toHaveAttribute("aria-selected", "true");
  });
});
