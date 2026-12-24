import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CommandPalette } from "./CommandPalette";
import { backend } from "../api/client";
import type { SearchResult } from "../api/types";
import { SETTINGS_SECTIONS } from "./settingsSections";

vi.mock("../api/client", () => ({
  backend: { sessions: vi.fn(async () => []), searchConversations: vi.fn(async () => []) },
}));

const PLACEHOLDER = "Search tasks, folders, and commands…";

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
    vi.mocked(backend.searchConversations).mockResolvedValue([]);
  });

  /** One search result, as the server gives it. */
  function hit(id: string, title: string, mode = "work"): SearchResult {
    return {
      session_id: id,
      title,
      mode,
      updated_at: 1,
      pinned: false,
      message_seq: null,
      snippet: [{ text: title, match: false }],
    };
  }

  function type(value: string) {
    fireEvent.change(screen.getByPlaceholderText(PLACEHOLDER), { target: { value } });
  }

  it("finds any past task by what was said in it, not only the recent ones", async () => {
    vi.mocked(backend.searchConversations).mockResolvedValue([hit("old", "Quarterly survey")]);
    const onNavigate = vi.fn();
    render(<CommandPalette {...baseProps} onOpenChange={vi.fn()} onNavigate={onNavigate} />);

    // The word is in a message: neither the title nor the badge has it.
    type("heron");
    fireEvent.click(await screen.findByText("Quarterly survey"));

    expect(backend.searchConversations).toHaveBeenCalledWith("heron");
    expect(onNavigate).toHaveBeenCalledWith("/work/old");
  });

  it("shows the answer to what is typed now, not a slower earlier one", async () => {
    let answerFirst: (hits: SearchResult[]) => void = () => undefined;
    vi.mocked(backend.searchConversations)
      .mockImplementationOnce(() => new Promise((resolve) => (answerFirst = resolve)))
      .mockResolvedValueOnce([hit("b", "Second answer")]);
    render(<CommandPalette {...baseProps} onOpenChange={vi.fn()} />);

    type("he");
    await waitFor(() => expect(backend.searchConversations).toHaveBeenCalledTimes(1));
    type("heron");
    await screen.findByText("Second answer");
    await act(async () => answerFirst([hit("a", "First answer")]));

    expect(screen.queryByText("First answer")).not.toBeInTheDocument();
    expect(screen.getByText("Second answer")).toBeInTheDocument();
  });

  it("does not search the history for a single letter", async () => {
    render(<CommandPalette {...baseProps} onOpenChange={vi.fn()} />);
    type("h");
    await new Promise((resolve) => setTimeout(resolve, 260));
    expect(backend.searchConversations).not.toHaveBeenCalled();
  });

  it("lists a task whose model is gone, which can still be read", async () => {
    vi.mocked(backend.sessions).mockResolvedValue([
      { id: "s1", title: "Old plan", mode: "work", message_count: 2, requires_rebind: true },
    ] as never);
    render(<CommandPalette {...baseProps} onOpenChange={vi.fn()} />);
    expect(await screen.findByText("Old plan")).toBeInTheDocument();
  });

  it("offers only the side panel's own views, and the terminal only where there is one", () => {
    render(
      <CommandPalette
        {...baseProps}
        onOpenChange={vi.fn()}
        panels={["plan", "output", "library"]}
        onToggleRuntime={undefined}
      />,
    );

    expect(screen.getByText("Show the steps")).toBeInTheDocument();
    expect(screen.queryByText("Browse project files")).not.toBeInTheDocument();
    expect(screen.queryByText("Open the research report")).not.toBeInTheDocument();
    expect(screen.queryByText("Toggle terminal and problems")).not.toBeInTheDocument();
  });

  it("reaches every section of Settings", () => {
    render(<CommandPalette {...baseProps} onOpenChange={vi.fn()} />);
    for (const section of SETTINGS_SECTIONS) {
      if (section.id === "audit") continue;
      expect(screen.getByText(`Settings: ${section.label}`)).toBeInTheDocument();
    }
    expect(screen.getByText("Open audit log")).toBeInTheDocument();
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

    fireEvent.change(screen.getByPlaceholderText(PLACEHOLDER), {
      target: { value: "new research" },
    });
    fireEvent.click(screen.getByText("New research task"));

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
    fireEvent.change(screen.getByPlaceholderText(PLACEHOLDER), {
      target: { value: "dependencies" },
    });
    fireEvent.click(screen.getByText("Open the code map (full window)"));
    expect(onOpenCodeMap).toHaveBeenCalled();
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("offers no code map without a coding workspace", () => {
    render(<CommandPalette {...baseProps} onOpenChange={vi.fn()} />);
    expect(screen.queryByText("Open the code map (full window)")).not.toBeInTheDocument();
  });
});
