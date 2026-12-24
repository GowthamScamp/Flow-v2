import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { ProjectSummary, SessionSummary } from "../api/types";
import { useProjects } from "../store/projects";
import { useSession } from "../store/session";
import { useToasts } from "../store/toasts";
import { ProjectView } from "./ProjectView";

const navigate = vi.fn();

vi.mock("../app/navigation", () => ({ useNavigate: () => navigate }));
vi.mock("./ConfirmDialog", () => ({ useConfirm: () => async () => true }));
vi.mock("../api/client", () => ({
  backend: {
    projects: vi.fn(),
    projectSessions: vi.fn(),
    projectAttachments: vi.fn(),
    updateSession: vi.fn(),
    updateProject: vi.fn(),
    deleteProject: vi.fn(),
    uploadAttachment: vi.fn(),
    deleteAttachment: vi.fn(),
  },
}));

const PROJECT: ProjectSummary = {
  id: "p1",
  name: "Black holes",
  instructions: "Cite primary sources.",
  created_at: 1,
  updated_at: 2,
  session_count: 2,
  origin_mode: "research",
};

function session(id: string, mode: SessionSummary["mode"], title: string): SessionSummary {
  return {
    id,
    mode,
    title,
    created_at: 1,
    updated_at: 2,
    message_count: 2,
    provider_profile_id: null,
    workspace_profile_id: null,
    requires_rebind: false,
    project_id: "p1",
  };
}

describe("ProjectView", () => {
  beforeEach(() => {
    navigate.mockReset();
    vi.mocked(backend.updateProject).mockReset();
    vi.mocked(backend.projects).mockResolvedValue([PROJECT]);
    vi.mocked(backend.projectSessions).mockResolvedValue([
      session("s1", "chat", "Event horizons"),
      session("s2", "research", "Kerr metric review"),
    ]);
    vi.mocked(backend.projectAttachments).mockResolvedValue([]);
    useProjects.setState({ projects: [PROJECT], error: "", revision: 0, draftProjectId: null });
  });

  it("shows where the project was made and its conversations of every mode", async () => {
    render(<ProjectView projectId="p1" mode="work" onClose={vi.fn()} />);

    expect(screen.getByRole("heading", { name: "Black holes" })).toBeInTheDocument();
    expect(screen.getByText(/made in/i)).toHaveTextContent("Made in work");
    const research = await screen.findByRole("button", { name: /^kerr metric review/i });

    fireEvent.click(research);
    // A 2.x research conversation opens as a Work task.
    expect(navigate).toHaveBeenCalledWith("/work/s2");
  });

  it("starts a new conversation in this project, in the mode on screen", async () => {
    // A conversation is open behind the project, as when it is opened from
    // the sidebar while reading one (B-197).
    useSession.setState({ sessionId: "open-before", mode: "work" });
    render(<ProjectView projectId="p1" mode="coding" onClose={vi.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: /new session in this project/i }));

    expect(navigate).toHaveBeenCalledWith("/coding/new?in=p1");
    // It leaves that conversation first, so the new route is not mistaken
    // for the conversation it had open.
    expect(useSession.getState().sessionId).toBeNull();
    expect(useSession.getState().mode).toBe("coding");
  });

  it("moves a conversation out of the project", async () => {
    vi.mocked(backend.updateSession).mockResolvedValue(session("s1", "chat", "Event horizons"));
    render(<ProjectView projectId="p1" mode="work" onClose={vi.fn()} />);

    fireEvent.click(
      await screen.findByRole("button", { name: "Move Event horizons out of this project" }),
    );

    await waitFor(() =>
      expect(backend.updateSession).toHaveBeenCalledWith("s1", { project_id: null }),
    );
  });

  it("keeps the keyboard's place when a row leaves the list", async () => {
    vi.mocked(backend.updateSession).mockResolvedValue(session("s1", "chat", "Event horizons"));
    render(<ProjectView projectId="p1" mode="work" onClose={vi.fn()} />);
    const first = await screen.findByRole("button", {
      name: "Move Event horizons out of this project",
    });
    vi.mocked(backend.projectSessions).mockResolvedValue([
      session("s2", "research", "Kerr metric review"),
    ]);
    first.focus();
    fireEvent.click(first);

    await waitFor(() => expect(first).not.toBeInTheDocument());
    const next = screen.getByRole("button", {
      name: "Move Kerr metric review out of this project",
    });
    await waitFor(() => expect(next).toHaveFocus());

    // The last one leaves no row to go to: the list itself takes the focus.
    vi.mocked(backend.projectSessions).mockResolvedValue([]);
    fireEvent.click(next);
    await waitFor(() => expect(next).not.toBeInTheDocument());
    await waitFor(() =>
      expect(screen.getByRole("region", { name: "Tasks and sessions" })).toHaveFocus(),
    );
  });

  it("goes back to the Rename button when the name field closes", async () => {
    render(<ProjectView projectId="p1" mode="work" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Rename the project" }));
    const field = screen.getByRole("textbox", { name: "Project name" });
    field.focus();
    fireEvent.keyDown(field, { key: "Escape" });

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Rename the project" })).toHaveFocus(),
    );
  });

  it("goes from a removed file to the next one, then to Add files", async () => {
    const file = (id: string, filename: string) =>
      ({ id, filename, media_type: "text/plain", kind: "text", byte_size: 4 }) as const;
    vi.mocked(backend.projectAttachments).mockResolvedValue([
      file("f1", "notes.txt"),
      file("f2", "plan.txt"),
    ]);
    render(<ProjectView projectId="p1" mode="work" onClose={vi.fn()} />);
    const first = await screen.findByRole("button", { name: "Remove notes.txt" });
    first.focus();
    fireEvent.click(first);
    const second = screen.getByRole("button", { name: "Remove plan.txt" });
    await waitFor(() => expect(second).toHaveFocus());

    fireEvent.click(second);
    await waitFor(() => expect(screen.getByRole("button", { name: "Add files" })).toHaveFocus());
  });

  it("deletes the project after asking, keeping its conversations", async () => {
    const onClose = vi.fn();
    vi.mocked(backend.deleteProject).mockResolvedValue(null);
    render(<ProjectView projectId="p1" mode="work" onClose={onClose} />);

    fireEvent.click(screen.getByRole("button", { name: /delete project/i }));

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(backend.deleteProject).toHaveBeenCalledWith("p1");
  });

  it("says so when the project is gone", () => {
    useProjects.setState({ projects: [] });
    render(<ProjectView projectId="p1" mode="work" onClose={vi.fn()} />);

    expect(screen.getByText("This project no longer exists")).toBeInTheDocument();
  });

  it("keeps instructions typed just before leaving by the keyboard", async () => {
    // Ctrl+1 takes the page away while the field still has focus: no blur, no save.
    vi.mocked(backend.updateProject).mockResolvedValue(PROJECT);
    const { unmount } = render(<ProjectView projectId="p1" mode="work" onClose={vi.fn()} />);
    fireEvent.change(screen.getByRole("textbox", { name: "Instructions" }), {
      target: { value: "Cite primary sources. Use SI units." },
    });
    expect(backend.updateProject).not.toHaveBeenCalled();

    unmount();

    expect(backend.updateProject).toHaveBeenCalledWith("p1", {
      instructions: "Cite primary sources. Use SI units.",
    });
  });

  it("adds the files it can when one is refused, and names the other", async () => {
    vi.mocked(backend.uploadAttachment)
      .mockRejectedValueOnce(new Error("Not a kind of file Flow reads."))
      .mockResolvedValueOnce({
        id: "f2",
        filename: "notes.txt",
        media_type: "text/plain",
        kind: "text",
        byte_size: 4,
      });
    useToasts.setState({ toasts: [] });
    render(<ProjectView projectId="p1" mode="work" onClose={vi.fn()} />);
    await screen.findByText("Event horizons");
    const file = (name: string) =>
      Object.assign(new File(["text"], name), { arrayBuffer: async () => new ArrayBuffer(4) });

    fireEvent.change(screen.getByLabelText("Add files to this project"), {
      target: { files: [file("setup.exe"), file("notes.txt")] },
    });

    expect(await screen.findByText("notes.txt")).toBeInTheDocument();
    expect(useToasts.getState().toasts[0]).toMatchObject({
      title: "Could not add a file",
      message: "setup.exe: Not a kind of file Flow reads.",
    });
  });
});
