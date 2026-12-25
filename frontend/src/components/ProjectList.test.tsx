import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { ProjectSummary } from "../api/types";
import { useProjects } from "../store/projects";
import { ProjectList } from "./ProjectList";

vi.mock("../api/client", () => ({
  backend: { projects: vi.fn(), createProject: vi.fn() },
}));

function project(overrides: Partial<ProjectSummary>): ProjectSummary {
  return {
    id: "p1",
    name: "Black holes",
    instructions: "",
    created_at: 1,
    updated_at: 2,
    session_count: 3,
    origin_mode: "research",
    ...overrides,
  };
}

const PROJECTS = [
  project({}),
  project({ id: "p2", name: "Flow app", origin_mode: "coding", session_count: 0 }),
  project({ id: "p3", name: "Notes", origin_mode: "chat", instructions: "physics tutor" }),
];

describe("ProjectList", () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.mocked(backend.projects).mockResolvedValue(PROJECTS);
    vi.mocked(backend.createProject).mockReset();
    useProjects.setState({ projects: null, error: "", revision: 0, draftProjectId: null });
  });

  it("lists the same projects in any mode, each saying where it was made", async () => {
    render(<ProjectList query="" mode="work" activeProjectId="p1" onOpenProject={vi.fn()} />);

    // 2.x research and chat projects are both Work's now.
    const work = await screen.findByRole("button", {
      name: "Black holes · made in Work · 3 tasks and sessions",
    });
    expect(work).toHaveAttribute("aria-current", "page");
    expect(work).toHaveAttribute("title", "Black holes · made in Work · 3 tasks and sessions");
    const code = screen.getByRole("button", { name: /^flow app · made in code/i });
    expect(screen.getByRole("button", { name: /^notes · made in work/i })).toBeInTheDocument();

    // On screen the icon says it, by its shape and not by colour alone.
    expect(work.querySelector("svg")).toHaveClass("lucide-folder-closed");
    expect(code.querySelector("svg")).toHaveClass("lucide-folder-code");
  });

  it("keeps a row to an icon, a name and a count, and leaves out a count of none", async () => {
    render(<ProjectList query="" mode="work" activeProjectId={null} onOpenProject={vi.fn()} />);

    const row = await screen.findByRole("button", { name: /black holes/i });
    expect(row.querySelector(".mode-badge")).toBeNull();
    expect(row.querySelector(".project-row-count")).toHaveTextContent("3");
    expect(
      screen.getByRole("button", { name: /flow app/i }).querySelector(".project-row-count"),
    ).toBeNull();
  });

  it("counts the projects in the heading only while they are folded away", async () => {
    render(<ProjectList query="" mode="work" activeProjectId={null} onOpenProject={vi.fn()} />);
    await screen.findByRole("button", { name: /black holes/i });

    const heading = screen.getByRole("button", { name: /^projects/i });
    expect(heading).toHaveTextContent(/^Projects$/);
    fireEvent.click(heading);
    expect(heading).toHaveTextContent(/^Projects3$/);
  });

  it("keeps the projects whose name or instructions match the search", async () => {
    render(
      <ProjectList query="physics" mode="work" activeProjectId={null} onOpenProject={vi.fn()} />,
    );

    expect(await screen.findByRole("button", { name: /notes/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /black holes/i })).toBeNull();
  });

  it("makes a new project in the mode on screen and opens it", async () => {
    const onOpen = vi.fn();
    vi.mocked(backend.createProject).mockResolvedValue(
      project({ id: "p9", name: "Thesis", origin_mode: "chat" }),
    );
    render(<ProjectList query="" mode="work" activeProjectId={null} onOpenProject={onOpen} />);
    await screen.findByRole("button", { name: /black holes/i });

    fireEvent.click(screen.getByRole("button", { name: "New project" }));
    fireEvent.change(screen.getByRole("textbox", { name: "New project name" }), {
      target: { value: "Thesis" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));

    await waitFor(() => expect(onOpen).toHaveBeenCalledWith("p9"));
    expect(backend.createProject).toHaveBeenCalledWith({ name: "Thesis", origin_mode: "work" });
  });

  it("goes back to the + button when naming a project is given up", async () => {
    render(<ProjectList query="" mode="work" activeProjectId={null} onOpenProject={vi.fn()} />);
    const plus = screen.getByRole("button", { name: "New project" });

    fireEvent.click(plus);
    fireEvent.keyDown(screen.getByRole("textbox", { name: "New project name" }), {
      key: "Escape",
    });
    await waitFor(() => expect(plus).toHaveFocus());

    fireEvent.click(plus);
    const cancel = screen.getByRole("button", { name: "Cancel new project" });
    cancel.focus();
    fireEvent.click(cancel);
    await waitFor(() => expect(plus).toHaveFocus());
  });

  it("folds away, and remembers it, but still shows a search's matches", async () => {
    const { rerender } = render(
      <ProjectList query="" mode="work" activeProjectId={null} onOpenProject={vi.fn()} />,
    );
    await screen.findByRole("button", { name: /black holes/i });

    fireEvent.click(screen.getByRole("button", { name: /^projects/i }));
    expect(screen.queryByRole("button", { name: /black holes/i })).toBeNull();
    expect(window.localStorage.getItem("flow:sidebar-projects-collapsed")).toBe("1");

    rerender(
      <ProjectList query="black" mode="work" activeProjectId={null} onOpenProject={vi.fn()} />,
    );
    expect(screen.getByRole("button", { name: /black holes/i })).toBeInTheDocument();
  });
});
