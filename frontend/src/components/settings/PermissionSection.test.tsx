import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../../api/client";
import type { AppSettings, Bootstrap } from "../../api/types";
import { useSession } from "../../store/session";
import { ConfirmProvider } from "../ConfirmDialog";
import { PermissionSection } from "./PermissionSection";

vi.mock("../../api/client", () => ({
  backend: {
    updateWorkspace: vi.fn(),
    saveWorkspacePermissions: vi.fn(),
    session: vi.fn(),
    updateSession: vi.fn(),
  },
}));

const settings = {
  default_permission_mode: "supervised",
  permissions: {
    defaults: {
      filesystem_read: "allow",
      filesystem_write: "ask",
      browser_automation: "ask",
      mcp_servers: "ask",
      computer_use: "allow",
      local_models: "allow",
      terminal_access: "ask",
    },
    tool_overrides: { search_code: "deny" },
    command_allowlist: [],
  },
} as unknown as AppSettings;

const folder = {
  id: "w1",
  name: "Flow",
  path: "C:/flow",
  permission_mode: "supervised",
  execution_profile: "no_exec",
  trusted: false,
  permission_overrides: {},
};

const seen = vi.fn();
const refresh = vi.fn(async () => undefined);

function Harness() {
  const [draft, setDraft] = useState(settings);
  return (
    <ConfirmProvider>
      <PermissionSection
        bootstrap={{ settings, workspaces: [folder] } as unknown as Bootstrap}
        refresh={refresh}
        draft={draft}
        setDraft={(next) => {
          seen(next.permissions);
          setDraft(next);
        }}
      />
    </ConfirmProvider>
  );
}

const options = (field: HTMLElement) =>
  within(field)
    .getAllByRole("option")
    .map((option) => option.textContent);

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(backend.updateWorkspace).mockResolvedValue({} as never);
  vi.mocked(backend.saveWorkspacePermissions).mockResolvedValue({} as never);
  vi.mocked(backend.updateSession).mockResolvedValue({} as never);
  vi.mocked(backend.session).mockResolvedValue({
    permission: { session_tools: { office_write: "ask" } },
  } as never);
  useSession.setState({ sessionId: null, mode: "work", busy: false });
});

describe("PermissionSection", () => {
  it("saves as it is edited: there is no button to forget", () => {
    render(<Harness />);

    fireEvent.change(screen.getAllByLabelText("Create and change files")[0], {
      target: { value: "allow" },
    });

    expect(seen).toHaveBeenLastCalledWith(
      expect.objectContaining({
        defaults: expect.objectContaining({ filesystem_write: "allow" }),
      }),
    );
    expect(screen.queryByRole("button", { name: /Save/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/Save defaults/)).not.toBeInTheDocument();
  });

  it("lets a command with a space, and a second one, be typed in each list", () => {
    render(<Harness />);
    for (const label of [
      /Full auto command allowlist/,
      /Checks to run after the agent edits/,
      /Commands that run without asking/,
    ]) {
      const box = screen.getByLabelText<HTMLTextAreaElement>(label);
      for (const text of ["npm", "npm ", "npm test", "npm test\n", "npm test\npytest -q"]) {
        fireEvent.change(box, { target: { value: text } });
        expect(box.value).toBe(text);
      }
    }
    expect(seen).toHaveBeenLastCalledWith(
      expect.objectContaining({
        command_allowlist: ["npm test", "pytest -q"],
        verify_commands: { w1: ["npm test", "pytest -q"] },
        workspace_commands: { w1: ["npm test", "pytest -q"] },
      }),
    );
  });

  it("offers the kinds of action that are enforced, and only choices that do something", () => {
    render(<Harness />);

    expect(screen.queryByText(/unavailable/)).not.toBeInTheDocument();
    // These ask in their own way, so "Allow" would promise more than it does.
    for (const label of ["Use Flow's browser", "Use connected apps"]) {
      expect(options(screen.getByLabelText(label))).toEqual(["Ask", "Deny"]);
    }
    const computer = screen.getByLabelText<HTMLSelectElement>("Use the apps on this computer");
    expect(options(computer)).toEqual(["Ask", "Deny"]);
    expect(computer.value).toBe("ask");
    // Nothing reads this one.
    expect(screen.queryByLabelText("Use local models")).not.toBeInTheDocument();
    // The Shell: a general Deny closes it in every folder without its own rule
    // (backend/app/terminal.py), and each folder can decide for itself.
    const shells = screen.getAllByLabelText("Your own Shell in Code");
    expect(shells).toHaveLength(2);
    expect(options(shells[0])).toEqual(["Allow", "Deny"]);
    expect(options(shells[1])).toEqual(["Follow the mode", "Allow", "Deny"]);
  });

  it("shows a rule saved under a tool's old name, and moves it to the new one", () => {
    render(<Harness />);
    const search = screen.getAllByLabelText<HTMLSelectElement>("Search inside files")[0];
    expect(search.value).toBe("deny");
    expect(screen.getByText("Rules for single tools, everywhere · 1 set")).toBeInTheDocument();

    fireEvent.change(search, { target: { value: "ask" } });
    expect(seen).toHaveBeenLastCalledWith(
      expect.objectContaining({ tool_overrides: { grep: "ask" } }),
    );
    fireEvent.change(search, { target: { value: "" } });
    expect(seen).toHaveBeenLastCalledWith(expect.objectContaining({ tool_overrides: {} }));
  });

  it("names where commands run in words, and asks before this computer", async () => {
    render(<Harness />);
    const where = screen.getByLabelText<HTMLSelectElement>("Where commands run");
    expect(options(where)).toEqual(["Commands off", "In a Docker container", "On this computer"]);

    fireEvent.change(where, { target: { value: "trusted_host" } });
    const question = await screen.findByRole("alertdialog");
    fireEvent.click(within(question).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(where.value).toBe("no_exec"));
    expect(backend.updateWorkspace).not.toHaveBeenCalled();

    fireEvent.change(where, { target: { value: "trusted_host" } });
    fireEvent.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", {
        name: "Trust this folder",
      }),
    );
    await waitFor(() =>
      expect(backend.updateWorkspace).toHaveBeenCalledWith("w1", {
        execution_profile: "trusted_host",
        trusted: true,
      }),
    );
  });

  it("says in the folder's card when its change was not saved", async () => {
    vi.mocked(backend.updateWorkspace).mockRejectedValue(new Error("The folder is gone."));
    render(<Harness />);

    fireEvent.change(screen.getByLabelText("Permission mode"), { target: { value: "auto_edit" } });

    expect(await screen.findByText("Not saved: The folder is gone.")).toBeInTheDocument();
    expect(refresh).toHaveBeenCalled();
  });

  it("offers an open task the tools Work has, and puts a refused rule back", async () => {
    vi.mocked(backend.updateSession).mockRejectedValue(new Error("Try later."));
    useSession.setState({ sessionId: "s1", mode: "work" });
    render(<Harness />);
    const card = (await screen.findByText("The open task")).closest("article");
    if (!card) throw new Error("no card");
    const write = within(card).getByLabelText<HTMLSelectElement>("Write an Office file");
    await waitFor(() => expect(write.value).toBe("ask"));
    expect(within(card).queryByLabelText("Run a command")).not.toBeInTheDocument();

    fireEvent.change(write, { target: { value: "deny" } });

    expect(await within(card).findByText("Not saved: Try later.")).toBeInTheDocument();
    expect(write.value).toBe("ask");
  });
});
