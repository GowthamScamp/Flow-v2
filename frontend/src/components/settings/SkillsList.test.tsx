import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../../api/client";
import { SkillsList } from "./SkillsList";

vi.mock("../../api/client", () => ({ backend: { skills: vi.fn() } }));

const FOLDER = "C:\\Users\\ana\\AppData\\Roaming\\code-chat\\skills";

function desktop(openFolder: FlowDesktopBridge["openFolder"]) {
  window.flowDesktop = { openFolder } as unknown as FlowDesktopBridge;
}

describe("Settings → Apps & connectors → Skills", () => {
  beforeEach(() => {
    vi.mocked(backend.skills).mockReset();
  });
  afterEach(() => {
    delete window.flowDesktop;
  });

  it("lists each skill, and says why one is not used", async () => {
    vi.mocked(backend.skills).mockResolvedValue({
      folder: FOLDER,
      skills: [{ name: "letters", description: "Write a letter." }],
      problems: [{ name: "broken", message: "Its SKILL.md has no description." }],
    });
    render(<SkillsList />);

    expect(await screen.findByText("letters")).toBeInTheDocument();
    expect(screen.getByText("Write a letter.")).toBeInTheDocument();
    expect(screen.getByText("broken · Not used")).toBeInTheDocument();
    expect(screen.getByText("Its SKILL.md has no description.")).toBeInTheDocument();
    expect(screen.getByText(/New tasks use these/)).toBeInTheDocument();
    expect(screen.getByText(`Skills folder: ${FOLDER}`)).toBeInTheDocument();
  });

  it("has no folder button in a browser, and finds a skill added meanwhile", async () => {
    vi.mocked(backend.skills)
      .mockResolvedValueOnce({ folder: FOLDER, skills: [], problems: [] })
      .mockResolvedValueOnce({
        folder: FOLDER,
        skills: [{ name: "letters", description: "Write a letter." }],
        problems: [],
      });
    render(<SkillsList />);

    expect(await screen.findByText("No skills yet")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open skills folder" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Look again" }));
    expect(await screen.findByText("letters")).toBeInTheDocument();
  });

  it("opens the skills folder in the desktop app, and says when it cannot", async () => {
    const openFolder = vi.fn().mockResolvedValueOnce(true).mockResolvedValueOnce(false);
    desktop(openFolder);
    vi.mocked(backend.skills).mockResolvedValue({ folder: FOLDER, skills: [], problems: [] });
    render(<SkillsList />);

    const button = await screen.findByRole("button", { name: "Open skills folder" });
    fireEvent.click(button);
    await waitFor(() => expect(openFolder).toHaveBeenCalledWith("skills"));
    expect(screen.queryByText(/could not be opened/)).toBeNull();
    fireEvent.click(button);
    expect(await screen.findByText("The skills folder could not be opened.")).toBeInTheDocument();
  });

  it("offers a retry when the list cannot be loaded", async () => {
    vi.mocked(backend.skills)
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce({ folder: FOLDER, skills: [], problems: [] });
    render(<SkillsList />);

    expect(await screen.findByText("offline")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText("No skills yet")).toBeInTheDocument();
  });
});
