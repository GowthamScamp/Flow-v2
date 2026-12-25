import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useSession } from "../store/session";
import { PermissionPicker, TopBar } from "./TopBar";

/** The props every top bar needs; each test adds what it is about. */
function bar(extra: Partial<Parameters<typeof TopBar>[0]> = {}) {
  return (
    <TopBar
      workspaces={[]}
      workspace={undefined}
      branch={null}
      onSelectWorkspace={vi.fn()}
      onManageWorkspaces={vi.fn()}
      mode="work"
      paletteShortcut="Ctrl K"
      onOpenPalette={vi.fn()}
      onToggleSidebar={vi.fn()}
      showSidebarToggle={false}
      artifactOpen={false}
      onToggleArtifact={vi.fn()}
      {...extra}
    />
  );
}

const KAGGLE = { id: "p1", name: "kaggle" };

describe("TopBar: where you are inside a project (B-198)", () => {
  it("names the project, then the conversation", () => {
    render(
      bar({ project: KAGGLE, conversationTitle: "Explain black holes", onOpenProject: vi.fn() }),
    );

    const crumbs = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(crumbs).toHaveTextContent("kaggle/Explain black holes");
    expect(screen.getByText("Explain black holes")).toHaveAttribute("aria-current", "page");
  });

  it("opens the project from its name", () => {
    const onOpenProject = vi.fn();
    render(bar({ project: KAGGLE, conversationTitle: "hi", onOpenProject }));

    fireEvent.click(screen.getByRole("button", { name: "kaggle" }));

    expect(onOpenProject).toHaveBeenCalledWith("p1");
  });

  it("calls a task that has no title yet a new task", () => {
    render(bar({ project: KAGGLE, conversationTitle: null, onOpenProject: vi.fn() }));

    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toHaveTextContent(
      "kaggle/New task",
    );
  });

  it("ends at the project while its own page is open", () => {
    render(bar({ project: KAGGLE, projectPageOpen: true, onOpenProject: vi.fn() }));

    const crumbs = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(crumbs).toHaveTextContent(/^kaggle$/);
    expect(screen.queryByRole("button", { name: "kaggle" })).toBeNull();
    expect(crumbs.querySelector("[aria-current='page']")).toHaveTextContent("kaggle");
  });

  it("shows no breadcrumb outside a project, only the task's name", () => {
    render(bar({ conversationTitle: "Explain black holes" }));

    expect(screen.queryByRole("navigation", { name: "Breadcrumb" })).toBeNull();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Explain black holes");
  });
});

describe("TopBar: the task's name", () => {
  it("calls an untitled task a new task, and an untitled Code session a new session", () => {
    const { unmount } = render(bar({ conversationTitle: "" }));
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("New task");
    unmount();

    render(bar({ mode: "coding", conversationTitle: "" }));
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("New session");
  });

  it("leaves the page heading to the new-task screen's greeting", () => {
    render(bar({ conversationTitle: null }));
    expect(screen.queryByRole("heading")).toBeNull();
  });

  it("marks a task that researches, and badges no mode: the sidebar's switch says it", () => {
    const { container } = render(bar({ mode: "research", conversationTitle: "Ocean heat" }));

    expect(screen.getByLabelText("Research")).toBeInTheDocument();
    expect(container.querySelector(".mode-badge")).toBeNull();
  });
});

describe("PermissionPicker", () => {
  const picker = () => screen.getByRole("button", { name: /^How the agent may act: / });
  const offered = () =>
    screen
      .getAllByRole("menuitemradio")
      .map((item) => item.querySelector(".menu-item-label")?.textContent);

  it("offers the four ways to act, each with what it does", () => {
    const onChange = vi.fn();
    render(<PermissionPicker permission="supervised" onChange={onChange} />);
    expect(picker()).toHaveAccessibleName("How the agent may act: Edit");

    fireEvent.click(picker());

    expect(offered()).toEqual(["Ask", "Plan", "Edit", "Auto"]);
    expect(screen.getByRole("menuitemradio", { name: /^Edit/ })).toBeChecked();
    expect(screen.getByRole("menuitemradio", { name: /^Ask/ })).toHaveTextContent(
      "Reads and answers. Changes nothing.",
    );
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Auto/ }));
    expect(onChange).toHaveBeenCalledWith("auto_edit");
  });

  it("asks for no change when the mode it is in is chosen again", () => {
    const onChange = vi.fn();
    render(<PermissionPicker permission="supervised" onChange={onChange} />);
    fireEvent.click(picker());
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Edit/ }));
    expect(onChange).not.toHaveBeenCalled();
  });

  it("shows Full auto only to a session already using it, as one to be careful with", () => {
    render(<PermissionPicker permission="full" onChange={vi.fn()} />);
    fireEvent.click(picker());
    expect(offered()).toEqual(["Ask", "Plan", "Edit", "Auto", "Full auto"]);
    expect(screen.getByRole("menuitemradio", { name: /^Full auto/ })).toHaveClass("caution");
  });

  it("is read only while a run goes on, and says when it can change", () => {
    render(<PermissionPicker permission="supervised" onChange={vi.fn()} disabled />);

    expect(picker()).toBeDisabled();
    expect(picker()).toHaveAccessibleName("How the agent may act: Edit");
    expect(picker()).toHaveAttribute("title", expect.stringContaining("when this run ends"));
  });
});

describe("TopBar: what a button shows is in its name", () => {
  const workspace = { id: "w1", name: "demo", path: "C:\\demo" } as never;

  it("reads the folder and its branch out, and what the button does", () => {
    const { unmount } = render(bar({ mode: "coding", workspace, branch: null }));
    expect(
      screen.getByRole("button", { name: "demo, no git. Switch workspace" }),
    ).toBeInTheDocument();
    unmount();

    render(bar({ mode: "coding", workspace, branch: "main" }));
    expect(
      screen.getByRole("button", { name: "demo, main. Switch workspace" }),
    ).toBeInTheDocument();
  });

  it("can be asked for by the word on it", () => {
    const onOpenPalette = vi.fn();
    render(bar({ onOpenPalette }));

    fireEvent.click(screen.getByRole("button", { name: /^Search/ }));

    expect(onOpenPalette).toHaveBeenCalled();
  });

  it("opens the setting for where commands run from the reach badge", () => {
    useSession.setState({ adapters: { sandbox: "no-exec" } as never });
    const onManageCommands = vi.fn();
    const onManageWorkspaces = vi.fn();
    render(bar({ mode: "coding", onManageCommands, onManageWorkspaces }));

    fireEvent.click(screen.getByRole("button", { name: /^Commands off: / }));

    expect(onManageCommands).toHaveBeenCalled();
    expect(onManageWorkspaces).not.toHaveBeenCalled();
    act(() => useSession.setState({ adapters: null }));
  });
});
