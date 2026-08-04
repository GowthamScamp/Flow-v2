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
  useApp: (selector: (state: { refresh: () => Promise<void> }) => unknown) =>
    selector({ refresh }),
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
    </MemoryNavigationProvider>
  );
}

beforeEach(() => {
  refresh.mockClear();
  onOpenSettings.mockClear();
});

describe("WorkflowLanding", () => {
  it("shows the two stable workflow choices and opens a mode home", () => {
    renderLanding();

    expect(screen.getByText("Coding Assistant")).toBeInTheDocument();
    expect(screen.getByText("Research Assistant")).toBeInTheDocument();
    expect(screen.getByText("Model knowledge only")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Research Assistant"));
    expect(screen.getByText("Research mode home")).toBeInTheDocument();
  });

  it("opens the activity log over this screen instead of navigating away", () => {
    // `navigate("/audit")` matched no screen route, so the audit log replaced
    // whatever you were looking at and closing it landed somewhere else.
    renderLanding();

    fireEvent.click(screen.getByText("Activity"));

    expect(onOpenSettings).toHaveBeenCalledWith("audit");
    expect(screen.getByText("Coding Assistant")).toBeInTheDocument();
  });

  it("renames a conversation from the recent list", async () => {
    renderLanding();

    fireEvent.click(screen.getByRole("button", { name: "Rename Evidence review" }));
    fireEvent.change(screen.getByLabelText("Conversation title"), {
      target: { value: "Evidence review v2" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save title" }));

    await waitFor(() =>
      expect(backend.updateSession).toHaveBeenCalledWith("research-session", {
        title: "Evidence review v2",
      })
    );
    expect(refresh).toHaveBeenCalled();
  });

  it("asks before deleting, and does not delete when the answer is no", async () => {
    renderLanding();

    fireEvent.click(screen.getByRole("button", { name: "Delete Evidence review" }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));

    await waitFor(() => expect(screen.queryByText(/Delete “/)).not.toBeInTheDocument());
    expect(backend.deleteSession).not.toHaveBeenCalled();
  });

  it("deletes once the question is answered yes", async () => {
    renderLanding();

    fireEvent.click(screen.getByRole("button", { name: "Delete Evidence review" }));
    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));

    await waitFor(() =>
      expect(backend.deleteSession).toHaveBeenCalledWith("research-session")
    );
    expect(refresh).toHaveBeenCalled();
  });
});

function LandingTestRoute() {
  const location = useLocation();
  return location.pathname === "/research" ? (
    <div>Research mode home</div>
  ) : (
    <WorkflowLanding bootstrap={bootstrap} onOpenSettings={onOpenSettings} />
  );
}
