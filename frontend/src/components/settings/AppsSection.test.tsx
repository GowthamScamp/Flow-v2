import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../../api/client";
import type { AccessGrant, AppSettings, Blocklist } from "../../api/types";
import { AppsSection } from "./AppsSection";

vi.mock("../../api/client", () => ({
  backend: {
    accessGrants: vi.fn(),
    revokeAccessGrant: vi.fn(),
    accessBlocklist: vi.fn(),
  },
}));

function settings(apps: Partial<AppSettings["apps"]> = {}): AppSettings {
  return {
    apps: { computer_use: false, cloud_screenshots: false, browser: true, mcp: true, ...apps },
  } as unknown as AppSettings;
}

const NOTEPAD: AccessGrant = {
  id: "g1",
  kind: "app",
  target: "notepad.exe",
  level: "act",
  scope: "always",
  display_name: "Notepad",
};
const DOWNLOADS: AccessGrant = {
  id: "g2",
  kind: "folder",
  target: "C:\\Users\\me\\Downloads",
  level: "read",
  scope: "always",
  display_name: "",
};
const BLOCKLIST: Blocklist = {
  rules: [
    {
      kind: "password_managers",
      level: "refuse",
      reason: "They hold every password you have.",
      names: ["1Password", "Bitwarden"],
      packages: [],
    },
    {
      kind: "terminals",
      level: "ask",
      reason: "A terminal can run anything.",
      names: ["Windows Terminal"],
      packages: [],
    },
  ],
  always_refused: ["Flow itself"],
};

describe("Settings → Access → Apps", () => {
  beforeEach(() => {
    vi.mocked(backend.accessGrants).mockReset().mockResolvedValue([NOTEPAD, DOWNLOADS]);
    vi.mocked(backend.revokeAccessGrant).mockReset().mockResolvedValue(undefined);
    vi.mocked(backend.accessBlocklist).mockReset().mockResolvedValue(BLOCKLIST);
  });

  it("turns computer use and cloud screenshots on through the draft, saying what each does", () => {
    const setDraft = vi.fn();
    render(<AppsSection draft={settings()} setDraft={setDraft} view="apps" />);

    expect(screen.getByText(/Windows only; off until you turn it on/)).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Let Flow use the apps on this computer"));
    expect(setDraft).toHaveBeenLastCalledWith(
      expect.objectContaining({ apps: expect.objectContaining({ computer_use: true }) }),
    );
    fireEvent.click(screen.getByLabelText("Send screenshots to a cloud model"));
    expect(setDraft).toHaveBeenLastCalledWith(
      expect.objectContaining({ apps: expect.objectContaining({ cloud_screenshots: true }) }),
    );
  });

  it("lists kept grants with their level, and removes one", async () => {
    render(<AppsSection draft={settings()} setDraft={vi.fn()} view="apps" />);

    expect(screen.getByRole("status", { name: "Loading the kept grants" })).toBeInTheDocument();
    const notepad = await screen.findByText("Notepad");
    expect(notepad.parentElement).toHaveTextContent("App · Look and act");
    expect(screen.getByText("C:\\Users\\me\\Downloads").parentElement).toHaveTextContent(
      "Folder · Read",
    );

    vi.mocked(backend.accessGrants).mockResolvedValue([DOWNLOADS]);
    fireEvent.click(screen.getByRole("button", { name: "Remove Notepad" }));
    await waitFor(() => expect(backend.revokeAccessGrant).toHaveBeenCalledWith("g1"));
    expect(await screen.findByText(/Notepad: removed/)).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Remove Notepad" })).toBeNull(),
    );
  });

  it("says when nothing is kept, and offers a retry when the list fails", async () => {
    vi.mocked(backend.accessGrants).mockRejectedValueOnce(new Error("backend down"));
    render(<AppsSection draft={settings()} setDraft={vi.fn()} view="apps" />);

    expect(await screen.findByText("Could not load the kept grants")).toBeInTheDocument();
    vi.mocked(backend.accessGrants).mockResolvedValue([]);
    fireEvent.click(screen.getAllByRole("button", { name: "Retry" })[0]);
    expect(await screen.findByText("Nothing kept yet")).toBeInTheDocument();
  });

  it("shows the built-in blocklist, read-only, with each reason", async () => {
    render(<AppsSection draft={settings()} setDraft={vi.fn()} view="apps" />);

    expect(await screen.findByText("Password managers · Never")).toBeInTheDocument();
    expect(screen.getByText("They hold every password you have.")).toBeInTheDocument();
    expect(screen.getByText("1Password, Bitwarden")).toBeInTheDocument();
    expect(screen.getByText("Terminals · Asks every time")).toBeInTheDocument();
    expect(screen.getByText("Always refused: Flow itself.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Remove Password/ })).toBeNull();
  });
});

describe("Settings → Access → Browser", () => {
  it("switches Flow's browser, explaining it has none of your sign-ins", () => {
    const setDraft = vi.fn();
    render(<AppsSection draft={settings()} setDraft={setDraft} view="browser" />);

    expect(screen.getByText(/own Microsoft Edge profile/)).toHaveTextContent(
      "none of your sign-ins",
    );
    fireEvent.click(screen.getByLabelText("Let Flow use its own browser"));
    expect(setDraft).toHaveBeenCalledWith(
      expect.objectContaining({ apps: expect.objectContaining({ browser: false }) }),
    );
    expect(backend.accessGrants).not.toHaveBeenCalled();
  });
});
