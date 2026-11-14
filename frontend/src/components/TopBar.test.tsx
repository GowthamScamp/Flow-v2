import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { TopBar } from "./TopBar";

/** The props every top bar needs; each test adds what it is about. */
function bar(extra: Partial<Parameters<typeof TopBar>[0]> = {}) {
  return (
    <TopBar
      workspaces={[]}
      workspace={undefined}
      branch={null}
      onSelectWorkspace={vi.fn()}
      onManageWorkspaces={vi.fn()}
      mode="chat"
      permission="supervised"
      paletteShortcut="Ctrl K"
      onOpenPalette={vi.fn()}
      onToggleSidebar={vi.fn()}
      showSidebarToggle={false}
      artifactOpen={false}
      onToggleArtifact={vi.fn()}
      onBack={vi.fn()}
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

  it("calls a conversation that has no title yet a new conversation", () => {
    render(bar({ project: KAGGLE, conversationTitle: null, onOpenProject: vi.fn() }));

    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toHaveTextContent(
      "kaggle/New conversation",
    );
  });

  it("ends at the project while its own page is open", () => {
    render(bar({ project: KAGGLE, projectPageOpen: true, onOpenProject: vi.fn() }));

    const crumbs = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(crumbs).toHaveTextContent(/^kaggle$/);
    expect(screen.queryByRole("button", { name: "kaggle" })).toBeNull();
    expect(crumbs.querySelector("[aria-current='page']")).toHaveTextContent("kaggle");
  });

  it("shows nothing outside a project", () => {
    render(bar({ conversationTitle: "Explain black holes" }));

    expect(screen.queryByRole("navigation", { name: "Breadcrumb" })).toBeNull();
  });
});
