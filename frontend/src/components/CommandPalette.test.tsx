import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CommandPalette } from "./CommandPalette";
import { backend } from "../api/client";

vi.mock("../api/client", () => ({
  backend: { sessions: vi.fn(async () => []) },
}));

const baseProps = {
  open: true as const,
  shortcuts: {},
  workspaces: [],
  selectedWorkspaceId: null,
  onSelectWorkspace: vi.fn(),
  onNavigate: vi.fn(),
  onArtifactTab: vi.fn(),
  onStartConversation: vi.fn(),
  onToggleSidebar: vi.fn(),
  onToggleArtifact: vi.fn(),
  onToggleRuntime: vi.fn(),
};

describe("CommandPalette", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(backend.sessions).mockResolvedValue([]);
  });

  it("filters commands and runs the selected action", () => {
    const onStartConversation = vi.fn();
    const onOpenChange = vi.fn();
    render(
      <CommandPalette
        {...baseProps}
        onOpenChange={onOpenChange}
        onStartConversation={onStartConversation}
      />,
    );

    fireEvent.change(
      screen.getByPlaceholderText("Search conversations, workspaces, and commands…"),
      { target: { value: "new research" } },
    );
    fireEvent.click(screen.getByText("New research conversation"));

    expect(onStartConversation).toHaveBeenCalledWith("research");
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("renders the configured shortcut rather than a hardcoded one", () => {
    render(
      <CommandPalette
        {...baseProps}
        onOpenChange={vi.fn()}
        shortcuts={{ new_session: "Mod+Shift+O" }}
      />,
    );

    expect(screen.getByText("Ctrl Shift O")).toBeInTheDocument();
  });

  it("offers past conversations for switching", async () => {
    vi.mocked(backend.sessions).mockResolvedValue([
      {
        id: "s1",
        title: "Fix auth redirect",
        mode: "coding",
        message_count: 12,
        updated_at: 1,
        requires_rebind: false,
      },
    ] as never);

    render(<CommandPalette {...baseProps} onOpenChange={vi.fn()} />);

    await waitFor(() => expect(screen.getByText("Fix auth redirect")).toBeInTheDocument());
  });

  it("lists workspaces so a folder can be switched without opening settings", () => {
    const onSelectWorkspace = vi.fn();
    render(
      <CommandPalette
        {...baseProps}
        onOpenChange={vi.fn()}
        onSelectWorkspace={onSelectWorkspace}
        workspaces={[{ id: "w1", name: "sample-repo", path: "C:/repos/sample-repo" }] as never}
        selectedWorkspaceId="w2"
      />,
    );

    fireEvent.click(screen.getByText("sample-repo"));
    expect(onSelectWorkspace).toHaveBeenCalledWith("w1");
  });

  it("opens the code map over the whole window from a coding conversation", () => {
    const onOpenCodeMap = vi.fn();
    const onOpenChange = vi.fn();
    render(
      <CommandPalette {...baseProps} onOpenChange={onOpenChange} onOpenCodeMap={onOpenCodeMap} />,
    );
    fireEvent.change(
      screen.getByPlaceholderText("Search conversations, workspaces, and commands…"),
      { target: { value: "dependencies" } },
    );
    fireEvent.click(screen.getByText("Open the code map (full window)"));
    expect(onOpenCodeMap).toHaveBeenCalled();
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("offers no code map without a coding workspace", () => {
    render(<CommandPalette {...baseProps} onOpenChange={vi.fn()} />);
    expect(screen.queryByText("Open the code map (full window)")).not.toBeInTheDocument();
  });
});
