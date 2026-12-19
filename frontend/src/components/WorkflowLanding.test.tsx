import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryNavigationProvider, useLocation } from "../app/navigation";
import type { Bootstrap } from "../api/types";
import { backend } from "../api/client";
import { ConfirmProvider } from "./ConfirmDialog";
import { WorkflowLanding } from "./WorkflowLanding";

// `vi.hoisted` so the mock factory, which is lifted above every import, can still
// close over the same spy the assertions read.
const { refresh } = vi.hoisted(() => ({ refresh: vi.fn(async () => undefined) }));

vi.mock("../store/app", () => ({
  useApp: (selector: (state: { refresh: () => Promise<void> }) => unknown) => selector({ refresh }),
}));

vi.mock("../api/client", () => ({
  backend: {
    updateSession: vi.fn(async () => ({})),
    deleteSession: vi.fn(async () => ({})),
  },
}));

const bootstrap = {
  settings: {
    selected_provider_id: "provider",
    research: { selected_search_profile_id: null },
  },
  providers: [
    {
      id: "provider",
      name: "OpenRouter",
      kind: "openrouter",
      model: "openrouter/free",
      enabled: true,
      last_health: "healthy",
      api_key_configured: true,
    },
  ],
  workspaces: [],
  sessions: [
    {
      id: "research-session",
      mode: "research",
      title: "Evidence review",
      message_count: 4,
      requires_rebind: false,
    },
  ],
  memory: { enabled: false, healthy: true },
} as unknown as Bootstrap;

const onOpenSettings = vi.fn();

function renderLanding() {
  return render(
    <MemoryNavigationProvider>
      <ConfirmProvider>
        <LandingTestRoute />
      </ConfirmProvider>
    </MemoryNavigationProvider>,
  );
}

beforeEach(() => {
  refresh.mockClear();
  onOpenSettings.mockClear();
});

describe("WorkflowLanding", () => {
  it("shows the two stable workflow choices and opens a mode home", () => {
    renderLanding();

    expect(
      screen.getByRole("button", { name: /^Code\s*Explore, edit, run, and verify/ }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Coding Assistant")).toBeNull();
    expect(screen.getAllByText("Work").length).toBeGreaterThan(0);
    expect(screen.queryByText("Chat")).toBeNull();
    expect(screen.getByText("Model knowledge only")).toBeInTheDocument();

    // Research is not a mode: it starts a Work task that researches.
    fireEvent.click(screen.getByText("Research a topic"));
    expect(screen.getByText("New research task")).toBeInTheDocument();
  });

  it("calls the choices modes, because a workspace is a code folder", () => {
    // B-040: the chooser was "Workspaces" here, while everywhere else in the
    // app a workspace is the folder a coding conversation works in.
    renderLanding();

    expect(screen.getByRole("region", { name: "Modes" })).toBeInTheDocument();
    expect(screen.queryAllByText(/workspace/i)).toEqual([]);
  });

  it("opens the activity log over this screen instead of navigating away", () => {
    // `navigate("/audit")` matched no screen route, so the audit log replaced
    // whatever you were looking at and closing it landed somewhere else.
    renderLanding();

    fireEvent.click(screen.getByText("Activity"));

    expect(onOpenSettings).toHaveBeenCalledWith("audit");
    expect(
      screen.getByRole("button", { name: /^Code\s*Explore, edit, run, and verify/ }),
    ).toBeInTheDocument();
  });

  it("renames a conversation from the recent list", async () => {
    renderLanding();

    fireEvent.click(screen.getByRole("button", { name: "Rename Evidence review" }));
    fireEvent.change(screen.getByLabelText("Title"), {
      target: { value: "Evidence review v2" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save title" }));

    await waitFor(() =>
      expect(backend.updateSession).toHaveBeenCalledWith("research-session", {
        title: "Evidence review v2",
      }),
    );
    expect(refresh).toHaveBeenCalled();
  });

  it("deletes at once, undoably, without a confirmation dialog", async () => {
    renderLanding();

    fireEvent.click(screen.getByRole("button", { name: "Delete Evidence review" }));

    await waitFor(() =>
      expect(backend.deleteSession).toHaveBeenCalledWith("research-session", { undoable: true }),
    );
    expect(screen.queryByText(/Delete “/)).not.toBeInTheDocument();
    expect(refresh).toHaveBeenCalled();
  });
});

function LandingTestRoute() {
  const location = useLocation();
  return location.pathname === "/work/new" && location.search === "?research=1" ? (
    <div>New research task</div>
  ) : (
    <WorkflowLanding bootstrap={bootstrap} onOpenSettings={onOpenSettings} />
  );
}
