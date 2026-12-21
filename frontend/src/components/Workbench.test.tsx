/**
 * The workbench keyboard shortcuts.
 *
 * `Ctrl B`, `Ctrl J`, `Ctrl N`, and `Ctrl .` are documented in readme.md and
 * shipped broken in every build: the handler bailed out whenever
 * `document.querySelector('[role="dialog"]')` matched, and the Settings drawer was
 * `forceMount`ed on every screen, so it always matched. Only `Ctrl K` survived,
 * because it is checked before the guard. The drawer no longer force-mounts, but
 * the guard still has to hold for any dialog that lingers in the DOM while
 * closed, so the closed-dialog case below is asserted directly rather than
 * through Settings.
 *
 * Nothing caught it because `Workbench.tsx` had no test. `lib/shortcuts.test.ts`
 * pins `modalIsOpen()` in isolation; this file pins the wiring around it — that
 * each binding reaches its action, and that the guard suppresses them only when a
 * modal is genuinely open.
 *
 * The heavy children are mocked. They are not what is under test here, and each
 * has its own test file; rendering them for real would make this a slow smoke test
 * of the whole shell rather than a sharp regression pin on the handler.
 */
import { act, fireEvent, render as renderBare, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryNavigationProvider, useLocation } from "../app/navigation";
import { backend } from "../api/client";
import type { AppSettings, Bootstrap } from "../api/types";
import { useApp } from "../store/app";
import { useSession } from "../store/session";
import { ConfirmProvider } from "./ConfirmDialog";
import { Workbench } from "./Workbench";

vi.mock("./ArtifactPanel", () => ({ ArtifactPanel: () => <div /> }));
vi.mock("./Conversation", () => ({ Conversation: () => <div /> }));
vi.mock("./RuntimePanel", () => ({ RuntimePanel: () => <div /> }));
// Not a display stub: the sidebar is where the workbench's own wiring is
// observable, so the stub exposes the props it is handed.
vi.mock("./SessionSidebar", () => ({
  SessionSidebar: ({
    onOpenSettings,
    onOpenAudit,
    onSessionDeleted,
    settingsActive,
    auditActive,
    onClose,
    closeShortcut,
  }: {
    onOpenSettings: () => void;
    onOpenAudit: () => void;
    onSessionDeleted?: (id: string) => void;
    settingsActive: boolean;
    auditActive: boolean;
    onClose?: () => void;
    closeShortcut?: string;
  }) => (
    <div>
      <button onClick={onClose}>stub close sidebar</button>
      <span data-testid="close-shortcut">{closeShortcut}</span>
      <button onClick={onOpenSettings}>stub settings</button>
      <button onClick={onOpenAudit}>stub audit</button>
      <button onClick={() => onSessionDeleted?.("open-session")}>stub delete open</button>
      <button onClick={() => onSessionDeleted?.("other-session")}>stub delete other</button>
      <span data-testid="settings-active">{String(settingsActive)}</span>
      <span data-testid="audit-active">{String(auditActive)}</span>
    </div>
  ),
}));
vi.mock("./TopBar", () => ({ TopBar: () => <div />, PermissionPicker: () => <div /> }));
vi.mock("./CommandPalette", () => ({
  CommandPalette: ({ open }: { open: boolean }) => (open ? <div data-testid="palette" /> : null),
}));

const settings = {
  schema_version: 1,
  onboarding_completed: true,
  selected_provider_id: null,
  selected_workspace_id: null,
  default_permission_mode: "supervised",
  permissions: { defaults: {} },
  agent: { max_turns: 20, context_window: 32768, max_output_tokens: 4096, retry_count: 3 },
  research: {
    selected_search_profile_id: null,
    search_backend: "disabled",
    searxng_base_url: null,
    max_sources: 20,
    fetch_timeout_seconds: 20,
  },
  privacy: {
    retain_history: true,
    history_retention_days: 30,
    audit_enabled: true,
    audit_retention_days: 30,
    vector_memory_enabled: false,
  },
  memory: {
    enabled: false,
    url: "",
    collection_prefix: "open_friday_memory",
    embedding_model: "",
    timeout_seconds: 10,
    api_key_configured: false,
  },
  appearance: { theme: "system", reduced_motion: false, font_scale: 1 },
  desktop: { launch_on_startup: false, restore_window: true, open_logs_on_error: false },
  // Empty, so the shortcuts fall back to their documented defaults. That is the
  // configuration every fresh install runs with, and the one that was broken.
  keyboard_shortcuts: {},
  updated_at: "2026-01-01T00:00:00Z",
} as unknown as AppSettings;

const bootstrap = {
  api_version: "v1",
  auth_required: true,
  onboarding_required: false,
  settings,
  providers: [],
  search_profiles: [],
  workspaces: [],
  sessions: [],
  features: {},
  security: {
    credential_store: "windows_credential_manager",
    credential_store_durable: true,
    authenticated_transport: true,
  },
  memory: { enabled: false, adapter: "disabled", healthy: true },
} as unknown as Bootstrap;

const startConversation = vi.fn();

const onOpenSettings = vi.fn();

function renderWorkbench({
  settingsSection = null,
  requestedSessionId = null,
  path = "/coding/new",
}: {
  settingsSection?: string | null;
  requestedSessionId?: string | null;
  path?: string;
} = {}) {
  return renderBare(
    <MemoryNavigationProvider initialPath={path}>
      <ConfirmProvider>
        <Workbench
          bootstrap={bootstrap}
          mode="coding"
          requestedSessionId={requestedSessionId}
          draft={false}
          onOpenSettings={onOpenSettings}
          settingsSection={settingsSection}
        />
      </ConfirmProvider>
    </MemoryNavigationProvider>,
  );
}

/** A Radix dialog as it actually appears in the DOM, open or closed. */
function mountDialog(state: "open" | "closed"): HTMLElement {
  const dialog = document.createElement("div");
  dialog.setAttribute("role", "dialog");
  dialog.setAttribute("data-state", state);
  document.body.appendChild(dialog);
  return dialog;
}

describe("Workbench keyboard shortcuts", () => {
  beforeEach(() => {
    startConversation.mockReset();
    useApp.setState({ sidebarOpen: true, artifactOpen: false, runtimeOpen: false });
    useSession.setState({
      connect: vi.fn(),
      setTransportEnabled: vi.fn(),
      startConversation,
      timeline: [],
      sessionId: null,
      connected: false,
    });
    vi.spyOn(backend, "git").mockResolvedValue({ branch: "main" } as never);
  });

  it("toggles the conversation sidebar on Ctrl B", () => {
    renderWorkbench();
    fireEvent.keyDown(window, { key: "b", ctrlKey: true });
    expect(useApp.getState().sidebarOpen).toBe(false);
  });

  it("toggles tool output on Ctrl J", () => {
    renderWorkbench();
    fireEvent.keyDown(window, { key: "j", ctrlKey: true });
    expect(useApp.getState().runtimeOpen).toBe(true);
  });

  it("toggles the side panel on Ctrl .", () => {
    renderWorkbench();
    fireEvent.keyDown(window, { key: ".", ctrlKey: true });
    expect(useApp.getState().artifactOpen).toBe(true);
  });

  it("leaves Ctrl Shift I to the browser's developer tools", () => {
    // It toggled the side panel until UX.md §10's Ctrl . replaced it.
    renderWorkbench();
    fireEvent.keyDown(window, { key: "i", ctrlKey: true, shiftKey: true });
    expect(useApp.getState().artifactOpen).toBe(false);
  });

  it("starts a conversation on Ctrl N", () => {
    renderWorkbench();
    fireEvent.keyDown(window, { key: "n", ctrlKey: true });
    expect(startConversation).toHaveBeenCalledWith("coding");
  });

  it("still opens the command palette on Ctrl K", () => {
    renderWorkbench();
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(screen.getByTestId("palette")).toBeInTheDocument();
  });

  it("keeps firing while a closed dialog sits in the DOM", () => {
    // The exact shape of the bug: a `role="dialog"` element present on every
    // screen even when nothing is open. Matching the role alone disabled all
    // four shortcuts, always.
    renderWorkbench();
    mountDialog("closed");

    fireEvent.keyDown(window, { key: "b", ctrlKey: true });
    fireEvent.keyDown(window, { key: "j", ctrlKey: true });

    expect(useApp.getState().sidebarOpen).toBe(false);
    expect(useApp.getState().runtimeOpen).toBe(true);
  });

  it("stands down while a dialog is actually open", () => {
    renderWorkbench();
    mountDialog("open");

    fireEvent.keyDown(window, { key: "b", ctrlKey: true });
    fireEvent.keyDown(window, { key: "j", ctrlKey: true });
    fireEvent.keyDown(window, { key: ".", ctrlKey: true });
    fireEvent.keyDown(window, { key: "n", ctrlKey: true });

    expect(useApp.getState().sidebarOpen).toBe(true);
    expect(useApp.getState().runtimeOpen).toBe(false);
    expect(useApp.getState().artifactOpen).toBe(false);
    expect(startConversation).not.toHaveBeenCalled();
  });

  it("stands down while a destructive confirm is open", () => {
    // `alertdialog`, not `dialog` — a shortcut firing underneath "delete this
    // conversation?" is the case the guard most needs to cover.
    renderWorkbench();
    const confirmDialog = document.createElement("div");
    confirmDialog.setAttribute("role", "alertdialog");
    confirmDialog.setAttribute("data-state", "open");
    document.body.appendChild(confirmDialog);

    fireEvent.keyDown(window, { key: "b", ctrlKey: true });

    expect(useApp.getState().sidebarOpen).toBe(true);
  });

  it("ignores shortcuts typed into the composer", () => {
    renderWorkbench();
    const input = document.createElement("textarea");
    document.body.appendChild(input);
    input.focus();

    fireEvent.keyDown(input, { key: "b", ctrlKey: true });

    expect(useApp.getState().sidebarOpen).toBe(true);
  });
});

/**
 * A draft route's first prompt creates the session while it is being sent, and
 * the workbench then rewrites `/coding/new` to `/coding/<id>`. That rewrite
 * changes `requestedSessionId`; reconnecting on it replaced the socket that was
 * still carrying the prompt, so every new conversation lost its first message.
 */
describe("Workbench draft adoption", () => {
  const connect = vi.fn();

  beforeEach(() => {
    connect.mockReset();
    useApp.setState({ sidebarOpen: true, artifactOpen: false, runtimeOpen: false });
    useSession.setState({
      connect,
      setTransportEnabled: vi.fn(),
      startConversation,
      timeline: [],
      sessionId: null,
      connected: false,
    });
    vi.spyOn(backend, "git").mockResolvedValue({ branch: "main" } as never);
    vi.spyOn(backend, "session").mockResolvedValue({ id: "created" } as never);
  });

  function DraftRoute() {
    // The same element App.tsx renders for both routes, so the workbench stays
    // mounted across the rewrite exactly as it does in the app.
    const location = useLocation();
    const match = /^\/coding\/([^/]+)$/.exec(location.pathname);
    const id = match?.[1] ?? "new";
    return (
      <Workbench
        bootstrap={bootstrap}
        mode="coding"
        requestedSessionId={id === "new" ? null : id}
        draft={id === "new"}
        onOpenSettings={onOpenSettings}
        settingsSection={null}
      />
    );
  }

  it("keeps the connection that created the session when the route catches up", async () => {
    renderBare(
      <MemoryNavigationProvider initialPath="/coding/new">
        <ConfirmProvider>
          <DraftRoute />
        </ConfirmProvider>
      </MemoryNavigationProvider>,
    );
    expect(connect).toHaveBeenCalledTimes(1);
    expect(connect).toHaveBeenLastCalledWith("coding", null);

    // The first prompt's openSocket assigns the new session id.
    act(() => useSession.setState({ sessionId: "created" }));

    await waitFor(() => expect(backend.session).toHaveBeenCalledWith("created"));
    expect(connect).toHaveBeenCalledTimes(1);
  });

  it("still connects when an existing conversation is opened", () => {
    renderWorkbench({ path: "/coding/existing", requestedSessionId: "existing" });
    expect(connect).toHaveBeenCalledWith("coding", "existing");
  });
});

/**
 * The two sidebar destinations and the delete path, which are wired here rather
 * than in the sidebar itself.
 */
describe("Workbench sidebar wiring", () => {
  beforeEach(() => {
    startConversation.mockReset();
    onOpenSettings.mockReset();
    useApp.setState({ sidebarOpen: true, artifactOpen: false, runtimeOpen: false });
    useSession.setState({
      connect: vi.fn(),
      setTransportEnabled: vi.fn(),
      startConversation,
      timeline: [],
      sessionId: "open-session",
      connected: false,
    });
    vi.spyOn(backend, "git").mockResolvedValue({ branch: "main" } as never);
  });

  it("opens the audit log over this screen instead of navigating to /audit", () => {
    // `/audit` matches no workbench route, so navigating there unmounted the
    // whole workbench — dropping the socket and the composer draft — and closing
    // the drawer landed on the workspace chooser, not the conversation.
    renderWorkbench({ path: "/coding/open-session", requestedSessionId: "open-session" });

    fireEvent.click(screen.getByText("stub audit"));

    expect(onOpenSettings).toHaveBeenCalledWith("audit");
  });

  it("opens Settings over this screen", () => {
    renderWorkbench();
    fireEvent.click(screen.getByText("stub settings"));
    expect(onOpenSettings).toHaveBeenCalledWith("providers");
  });

  it("marks whichever destination is open, and neither when none is", () => {
    const view = renderWorkbench();
    expect(screen.getByTestId("settings-active")).toHaveTextContent("false");
    expect(screen.getByTestId("audit-active")).toHaveTextContent("false");

    view.unmount();
    renderWorkbench({ settingsSection: "providers" });
    expect(screen.getByTestId("settings-active")).toHaveTextContent("true");
    expect(screen.getByTestId("audit-active")).toHaveTextContent("false");
  });

  it("marks audit, not settings, while the audit section is open", () => {
    renderWorkbench({ settingsSection: "audit" });
    expect(screen.getByTestId("settings-active")).toHaveTextContent("false");
    expect(screen.getByTestId("audit-active")).toHaveTextContent("true");
  });

  it("leaves the route when the conversation being read is deleted", () => {
    renderWorkbench({ path: "/coding/open-session", requestedSessionId: "open-session" });

    fireEvent.click(screen.getByText("stub delete open"));

    expect(startConversation).toHaveBeenCalledWith("coding");
  });

  it("closes the sidebar from its own button, and names the shortcut", () => {
    renderWorkbench();

    expect(screen.getByTestId("close-shortcut")).toHaveTextContent(/B$/);
    fireEvent.click(screen.getByText("stub close sidebar"));

    expect(useApp.getState().sidebarOpen).toBe(false);
  });

  it("stays put when a different conversation is deleted", () => {
    renderWorkbench({ path: "/coding/open-session", requestedSessionId: "open-session" });

    fireEvent.click(screen.getByText("stub delete other"));

    expect(startConversation).not.toHaveBeenCalled();
  });
});

/**
 * The side panel opens by itself once per task: the first time, during a run,
 * that the task makes a plan or an output (UX.md §3). Never again in that
 * task, and never while reading an old one.
 */
describe("Workbench side panel", () => {
  const step = { id: "1", title: "Look at the files", status: "in_progress" } as never;

  beforeEach(() => {
    useApp.setState({ sidebarOpen: true, artifactOpen: false, runtimeOpen: false });
    useSession.setState({
      connect: vi.fn(),
      setTransportEnabled: vi.fn(),
      startConversation,
      timeline: [],
      artifacts: [],
      plan: [],
      sessionId: "s1",
      connected: true,
      busy: true,
    });
    vi.spyOn(backend, "git").mockResolvedValue({ branch: "main" } as never);
  });

  it("opens on Steps when a running task makes its plan, and only the first time", () => {
    renderWorkbench({ requestedSessionId: "s1", path: "/coding/s1" });
    expect(useApp.getState().artifactOpen).toBe(false);

    act(() => useSession.setState({ plan: [step] }));
    expect(useApp.getState().artifactOpen).toBe(true);
    expect(useApp.getState().artifactTab).toBe("plan");

    act(() => useApp.getState().setArtifactOpen(false));
    act(() => useSession.setState({ plan: [step, { ...(step as object), id: "2" } as never] }));
    expect(useApp.getState().artifactOpen).toBe(false);
  });

  it("stays closed when an old task with a plan is opened to read", () => {
    useSession.setState({ busy: false, plan: [step] });
    renderWorkbench({ requestedSessionId: "s1", path: "/coding/s1" });

    expect(useApp.getState().artifactOpen).toBe(false);
  });

  it("opens on Outputs when a running task makes a canvas", () => {
    renderWorkbench({ requestedSessionId: "s1", path: "/coding/s1" });

    act(() => useSession.setState({ artifacts: [{ id: "c1", kind: "canvas" } as never] }));

    expect(useApp.getState().artifactOpen).toBe(true);
    expect(useApp.getState().artifactTab).toBe("canvas");
  });

  it("does not count Code's rollback points as something the task made", () => {
    // A reopened Code task's history holds the turn and file checkpoints of
    // its earlier runs. Counting them opened the panel on an empty Outputs
    // tab as soon as the next run started.
    renderWorkbench({ requestedSessionId: "s1", path: "/coding/s1" });

    act(() =>
      useSession.setState({
        artifacts: [
          { id: "turn-r1", kind: "turn_checkpoint" } as never,
          { id: "f1", kind: "file_checkpoint" } as never,
        ],
      }),
    );

    expect(useApp.getState().artifactOpen).toBe(false);
  });
});
