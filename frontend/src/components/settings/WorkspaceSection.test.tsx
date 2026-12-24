import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../../api/client";
import type { Bootstrap } from "../../api/types";
import { ConfirmProvider } from "../ConfirmDialog";
import { WorkspaceSection } from "./WorkspaceSection";

vi.mock("../../api/client", () => ({
  backend: { createWorkspace: vi.fn(), deleteWorkspace: vi.fn() },
}));

const folder = {
  id: "w1",
  name: "app",
  path: "C:\\work\\app",
  permission_mode: "auto_edit",
  execution_profile: "no_exec",
};

const onSelect = vi.fn(async () => undefined);

function show(workspaces: unknown[] = [folder]) {
  render(
    <ConfirmProvider>
      <WorkspaceSection
        bootstrap={
          { settings: { selected_workspace_id: "w1" }, workspaces } as unknown as Bootstrap
        }
        refresh={vi.fn(async () => undefined)}
        onSelect={onSelect}
        onRuntimeChange={vi.fn()}
      />
    </ConfirmProvider>,
  );
}

function pick(path: string | null) {
  Object.defineProperty(window, "flowDesktop", {
    configurable: true,
    value: { platform: "win32", selectWorkspace: vi.fn(async () => path) },
  });
}

describe("WorkspaceSection", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(backend.createWorkspace).mockResolvedValue({ id: "new" } as never);
  });
  afterEach(() => {
    Reflect.deleteProperty(window, "flowDesktop");
  });

  it("describes a folder in words, not stored values", () => {
    show();
    expect(screen.getByText("Auto · Commands off")).toBeInTheDocument();
    expect(screen.queryByText(/no_exec|auto_edit/)).not.toBeInTheDocument();
  });

  it("goes to a folder that is already there instead of failing to add it twice", async () => {
    pick("c:/work/app/");
    show();
    fireEvent.click(screen.getByRole("button", { name: /Add a folder/ }));

    await waitFor(() => expect(onSelect).toHaveBeenCalledWith("w1"));
    expect(backend.createWorkspace).not.toHaveBeenCalled();
    expect(await screen.findByText(/was already here/)).toBeInTheDocument();
  });

  it("gives a second folder of the same name a name of its own", async () => {
    // Names are unique, so another "app" was refused.
    pick("D:\\other\\app");
    show();
    fireEvent.click(screen.getByRole("button", { name: /Add a folder/ }));

    await waitFor(() =>
      expect(backend.createWorkspace).toHaveBeenCalledWith(
        expect.objectContaining({ name: "app 2", path: "D:\\other\\app" }),
      ),
    );
    await waitFor(() => expect(onSelect).toHaveBeenCalledWith("new"));
  });

  it("says nothing when the picker is closed without a folder", async () => {
    pick(null);
    show();
    fireEvent.click(screen.getByRole("button", { name: /Add a folder/ }));
    await waitFor(() => expect(screen.getByRole("button", { name: /Add a folder/ })).toBeEnabled());
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("offers no picker in a browser, which has none, and says where folders are added", () => {
    show();
    expect(screen.queryByRole("button", { name: /Add a folder/ })).not.toBeInTheDocument();
    expect(screen.getByText("Folders are added in the Flow desktop app.")).toBeInTheDocument();
  });
});
