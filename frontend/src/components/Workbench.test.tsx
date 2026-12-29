/**
 * The workbench keyboard shortcuts.
 *
 * `Ctrl B`, `Ctrl J`, `Ctrl N`, and `Ctrl .` are documented in docs/USING_FLOW.md and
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
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryNavigationProvider, useLocation } from "../app/navigation";
import { ApiError, backend } from "../api/client";
import type { AppSettings, Bootstrap } from "../api/types";
import { lastModeSession, rememberModeSession, type AppMode } from "../lib/modeMemory";
import { useApp } from "../store/app";
import { useConversationModel } from "../store/conversationModel";
import { useSession } from "../store/session";
import { useToasts } from "../store/toasts";
import { ConfirmProvider } from "./ConfirmDialog";
import { Workbench } from "./Workbench";

vi.mock("./ArtifactPanel", () => ({ ArtifactPanel: () => <div /> }));
vi.mock("./Conversation", () => ({
  Conversation: ({
    approval,
    aboveComposer,
  }: {
    approval?: ReactNode;
    aboveComposer?: ReactNode;
  }) => (
    <div>
      {aboveComposer}
      {approval}
    </div>
  ),
}));
vi.mock("./RuntimePanel", () => ({ RuntimePanel: () => <div /> }));
// Not a display stub: the sidebar is where the workbench's own wiring is
// observable, so the stub exposes the props it is handed.
vi.mock("./SessionSidebar", () => ({
  SessionSidebar: ({
    onOpenSettings,
    onOpenAudit,
    onSessionDeleted,
    onOpenTaskList,
    onOpenProject,
    settingsActive,
    auditActive,
    onClose,
    closeShortcut,
  }: {
    onOpenSettings: () => void;
    onOpenAudit: () => void;
    onSessionDeleted?: (id: string) => void;
    onOpenTaskList: () => void;
    onOpenProject: (id: string) => void;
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
      <button onClick={onOpenTaskList}>stub all tasks</button>
      <button onClick={() => onOpenProject("p2")}>stub project</button>
      <button onClick={() => onSessionDeleted?.("open-session")}>stub delete open</button>
      <button onClick={() => onSessionDeleted?.("other-session")}>stub delete other</button>
      <span data-testid="settings-active">{String(settingsActive)}</span>
      <span data-testid="audit-active">{String(auditActive)}</span>
    </div>
  ),
}));
vi.mock("./TaskListPage", () => ({
  TaskListPage: ({ onClose }: { onClose: () => void }) => (
    <button onClick={onClose}>stub close page</button>
  ),
}));
vi.mock("./ProjectView", () => ({
  ProjectView: ({ onClose }: { onClose: () => void }) => (
    <button onClick={onClose}>stub close page</button>
  ),
}));
vi.mock("./TopBar", () => ({
  TopBar: ({ onManageCommands }: { onManageCommands?: () => void }) => (
    <button onClick={onManageCommands}>stub commands off</button>
  ),
  PermissionPicker: ({
    permission,
    onChange,
    disabled,
  }: {
    permission: string;
    onChange: (mode: string) => void;
    disabled?: boolean;
  }) => (
    <button disabled={disabled} onClick={() => onChange("strict")}>
      stub permission {permission}
    </button>
  ),
}));
vi.mock("./CommandPalette", () => ({
  CommandPalette: ({
    open,
    panels,
    onToggleRuntime,
    onSelectWorkspace,
    selectedWorkspaceId,
  }: {
    open: boolean;
    panels?: readonly string[];
    onToggleRuntime?: () => void;
    onSelectWorkspace: (id: string) => void;
    selectedWorkspaceId: string | null;
  }) =>
    open ? (
      <div data-testid="palette">
        <span data-testid="palette-panels">{panels?.join(" ")}</span>
        <span data-testid="palette-terminal">{String(Boolean(onToggleRuntime))}</span>
        <span data-testid="palette-folder">{selectedWorkspaceId ?? "none"}</span>
        <button onClick={() => onSelectWorkspace("w2")}>stub folder</button>
      </div>
    ) : null,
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

  it("leaves Ctrl Shift C to the user's own shell (B-329)", () => {
    // There it copies from the terminal; it put the last answer on the clipboard.
    renderWorkbench();
    const page = document.body.appendChild(document.createElement("div"));
    page.innerHTML = '<div class="terminal-host"><textarea></textarea></div><p></p>';
    // fireEvent says whether the page left the key alone.
    const left = (selector: string) =>
      fireEvent.keyDown(page.querySelector(selector)!, { key: "C", ctrlKey: true, shiftKey: true });
    expect(left("textarea")).toBe(true);
    expect(left("p")).toBe(false);
    page.remove();
  });

  it("stops the run on Esc from the message box, never from another field", () => {
    renderWorkbench();
    const stop = vi.fn();
    act(() => useSession.setState({ busy: true, stop }));
    const page = document.body.appendChild(document.createElement("div"));
    page.innerHTML =
      '<input id="rename" /><div contenteditable="true" id="editor"></div>' +
      '<div class="composer"><textarea id="message"></textarea></div>';
    const press = (id: string) => fireEvent.keyDown(page.querySelector(id)!, { key: "Escape" });

    // Cancelling a file's rename, or leaving a search, ended the agent's run.
    press("#rename");
    press("#editor");
    expect(stop).not.toHaveBeenCalled();

    press("#message");
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(stop).toHaveBeenCalledTimes(2);
    page.remove();
    act(() => useSession.setState({ busy: false }));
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

  it("opens on Outputs when a running task writes a document", () => {
    renderWorkbench({ requestedSessionId: "s1", path: "/coding/s1" });
    const write = {
      kind: "tool",
      id: "t1",
      toolCallId: "c1",
      name: "office_write",
      args: { path: "plan.docx" },
    };
    act(() => useSession.setState({ timeline: [{ ...write, status: "running" } as never] }));
    expect(useApp.getState().artifactOpen).toBe(false);

    act(() => useSession.setState({ timeline: [{ ...write, status: "ok" } as never] }));
    expect(useApp.getState().artifactOpen).toBe(true);
    expect(useApp.getState().artifactTab).toBe("documents");
  });

  it("stays closed for what a saved task had already made, and opens for something new", () => {
    useSession.setState({ busy: false });
    renderWorkbench({ requestedSessionId: "s1", path: "/coding/s1" });
    const written = (id: string) =>
      ({
        kind: "tool",
        id,
        toolCallId: id,
        name: "office_write",
        args: { path: `${id}.docx` },
        status: "ok",
      }) as never;
    const canvas = { id: "c1", kind: "canvas" } as never;
    act(() => useSession.setState({ timeline: [written("old")], artifacts: [canvas] }));
    const thanks = { kind: "user", id: "u2", text: "thanks" } as never;
    act(() => useSession.setState({ busy: true, timeline: [written("old"), thanks] }));
    expect(useApp.getState().artifactOpen).toBe(false);

    act(() => useSession.setState({ timeline: [written("old"), thanks, written("new")] }));
    expect(useApp.getState().artifactOpen).toBe(true);
    expect(useApp.getState().artifactTab).toBe("documents");
  });

  it("does not take a plan of an earlier run for a new one", () => {
    useSession.setState({ busy: false, plan: [step] });
    renderWorkbench({ requestedSessionId: "s1", path: "/coding/s1" });
    act(() => useSession.setState({ busy: true }));
    expect(useApp.getState().artifactOpen).toBe(false);

    act(() => useSession.setState({ plan: [step] }));
    expect(useApp.getState().artifactOpen).toBe(true);
    expect(useApp.getState().artifactTab).toBe("plan");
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

/** Code's terminal panel opens for what a run does, not for what it once did. */
describe("Workbench terminal panel", () => {
  const command = (id: string) =>
    ({ kind: "tool", id, toolCallId: id, name: "run_command", args: {}, status: "ok" }) as never;

  beforeEach(() => {
    useApp.setState({ sidebarOpen: true, artifactOpen: false, runtimeOpen: false });
    useSession.setState({
      connect: vi.fn(),
      setTransportEnabled: vi.fn(),
      startConversation,
      mode: "coding",
      timeline: [],
      artifacts: [],
      plan: [],
      sessionId: "s1",
      connected: true,
      busy: false,
    });
    vi.spyOn(backend, "git").mockResolvedValue({ branch: "main" } as never);
    vi.spyOn(backend, "session").mockResolvedValue({ id: "s1", mode: "coding" } as never);
  });

  it("stays closed when a saved session brings its commands back", () => {
    renderWorkbench({ requestedSessionId: "s1", path: "/coding/s1" });
    act(() => useSession.setState({ timeline: [command("t1"), command("t2")] }));
    expect(useApp.getState().runtimeOpen).toBe(false);

    // Nor when the next run starts: those commands are still the old ones.
    act(() => useSession.setState({ busy: true }));
    expect(useApp.getState().runtimeOpen).toBe(false);

    act(() => useSession.setState({ timeline: [command("t1"), command("t2"), command("t3")] }));
    expect(useApp.getState().runtimeOpen).toBe(true);
    act(() => useSession.setState({ busy: false }));
  });

  it("opens the setting for commands from the badge that says they are off", () => {
    onOpenSettings.mockReset();
    renderWorkbench({ requestedSessionId: "s1", path: "/coding/s1" });
    fireEvent.click(screen.getByText("stub commands off"));
    expect(onOpenSettings).toHaveBeenCalledWith("permissions");
  });
});

describe("Workbench: carrying out an approved plan", () => {
  const sendPrompt = vi.fn(async () => true);
  const connect = vi.fn();
  // As the store does it: saved, then connected again for the new mode.
  const reopenWith = vi.fn(async (save: () => Promise<unknown>) => {
    const saved = await save();
    if (useSession.getState().sessionId === "s1") useSession.setState({ connected: false });
    return saved;
  }) as unknown as ReturnType<typeof useSession.getState>["reopenWith"];

  beforeEach(() => {
    sendPrompt.mockClear();
    connect.mockClear();
    useToasts.setState({ toasts: [] });
    useApp.setState({ sidebarOpen: true, artifactOpen: false, runtimeOpen: false });
    useSession.setState({
      connect,
      reopenWith,
      setTransportEnabled: vi.fn(),
      startConversation,
      sendPrompt,
      mode: "coding",
      timeline: [{ kind: "assistant", id: "a1", text: "The plan", streaming: false }],
      artifacts: [],
      plan: [],
      sessionId: "s1",
      connected: true,
      busy: false,
    });
    const planning = { id: "s1", mode: "coding", permission: { mode: "strict" } } as never;
    vi.spyOn(backend, "git").mockResolvedValue({ branch: "main" } as never);
    vi.spyOn(backend, "session").mockResolvedValue(planning);
    vi.spyOn(backend, "updateSession").mockResolvedValue(planning);
  });

  async function approve() {
    renderWorkbench({ requestedSessionId: "s1", path: "/coding/s1" });
    act(() => useSession.setState({ sessionId: "s1", connected: true }));
    connect.mockClear();
    const button = await screen.findByRole("button", { name: "Continue as Edit" });
    await act(async () => {
      fireEvent.click(button);
    });
  }

  it("tells the session to go ahead once it has connected again", async () => {
    await approve();
    expect(backend.updateSession).toHaveBeenCalledWith("s1", { permission_mode: "supervised" });
    // The chat, with the plan in it, is not opened afresh.
    expect(connect).not.toHaveBeenCalled();
    expect(sendPrompt).not.toHaveBeenCalled();

    await act(async () => useSession.setState({ connected: true }));
    expect(sendPrompt).toHaveBeenCalledWith(expect.stringContaining("The plan is approved"));
    expect(useToasts.getState().toasts).toEqual([]);
  });

  it("sends the plan along when the agent forgot it as the mode changed", async () => {
    // With history off: told only to go ahead, it would have guessed at a plan.
    await approve();
    await act(async () => useSession.setState({ connected: true, forgotAbove: true }));
    expect(sendPrompt).toHaveBeenCalledWith(
      expect.stringMatching(/^The plan is approved[\s\S]*The plan$/),
    );
    useSession.setState({ forgotAbove: false });
  });

  it("never tells another session that was opened meanwhile", async () => {
    await approve();
    await act(async () => useSession.setState({ sessionId: "s2", connected: false }));
    await act(async () => useSession.setState({ connected: true }));

    expect(sendPrompt).not.toHaveBeenCalled();
    expect(useToasts.getState().toasts).toMatchObject([
      { title: "The plan was not started", message: expect.stringContaining("Open that session") },
    ]);
  });

  it("leaves another session on screen when it was opened while the mode was saved", async () => {
    let saved: (value: never) => void = () => undefined;
    vi.spyOn(backend, "updateSession").mockReturnValue(
      new Promise<never>((resolve) => (saved = resolve)),
    );
    await approve();
    act(() => useSession.setState({ sessionId: "s2", connected: true }));
    await act(async () => saved({ id: "s1" } as never));

    expect(connect).not.toHaveBeenCalled();
    expect(sendPrompt).not.toHaveBeenCalled();
  });
});

describe("Workbench: how the agent may act, changed in an open session", () => {
  let end: { save: (value: unknown) => void; fail: (cause: Error) => void };

  beforeEach(() => {
    useToasts.setState({ toasts: [] });
    useApp.setState({ sidebarOpen: true, artifactOpen: false, runtimeOpen: false });
    useSession.setState({
      connect: vi.fn(),
      reopenWith: (save) => save(),
      setTransportEnabled: vi.fn(),
      startConversation,
      mode: "coding",
      timeline: [{ kind: "user", id: "u1", text: "Hello" }],
      artifacts: [],
      plan: [],
      sessionId: "s1",
      connected: true,
      busy: false,
    });
    vi.spyOn(backend, "git").mockResolvedValue({ branch: "main" } as never);
    vi.spyOn(backend, "session").mockResolvedValue({
      id: "s1",
      mode: "coding",
      permission: { mode: "supervised" },
    } as never);
    vi.spyOn(backend, "updateSession").mockReturnValue(
      new Promise<never>((resolve, reject) => {
        end = { save: resolve as (value: unknown) => void, fail: reject };
      }),
    );
  });

  async function choosePlan() {
    renderWorkbench({ requestedSessionId: "s1", path: "/coding/s1" });
    act(() => useSession.setState({ sessionId: "s1", connected: true }));
    const picker = await screen.findByText("stub permission supervised");
    vi.mocked(useSession.getState().connect).mockClear();
    fireEvent.click(picker);
  }

  it("shows the choice at once, and never opens the chat afresh", async () => {
    await choosePlan();
    // Not saved yet, and already on screen.
    expect(screen.getByText("stub permission strict")).toBeInTheDocument();

    await act(async () => end.save({ id: "s1", mode: "coding", permission: { mode: "strict" } }));
    expect(screen.getByText("stub permission strict")).toBeInTheDocument();
    expect(useSession.getState().connect).not.toHaveBeenCalled();
    expect(useToasts.getState().toasts).toEqual([]);
  });

  it("goes back to the old one, and says so, when it could not be saved", async () => {
    await choosePlan();
    await act(async () => end.fail(new Error("Stop this session first.")));

    expect(screen.getByText("stub permission supervised")).toBeInTheDocument();
    expect(useToasts.getState().toasts).toMatchObject([
      { title: "Could not change the permission mode", message: "Stop this session first." },
    ]);
  });
});

describe("Workbench: a model without tools", () => {
  function withModel(tool_calling: boolean | null, mode: "work" | "research" = "work") {
    onOpenSettings.mockReset();
    vi.spyOn(backend, "git").mockResolvedValue({ branch: "main" } as never);
    useSession.setState({
      connect: vi.fn(),
      setTransportEnabled: vi.fn(),
      startConversation,
      mode,
      timeline: [],
      artifacts: [],
      plan: [],
      sessionId: null,
      connected: false,
      busy: false,
    });
    const provider = {
      id: "p1",
      name: "Ollama",
      kind: "ollama",
      enabled: true,
      last_health: "healthy",
      model: "tiny:1b",
      capabilities: { tool_calling },
    };
    renderRouted("/work/new", {
      ...bootstrap,
      providers: [provider],
      settings: { ...settings, selected_provider_id: "p1" },
    } as unknown as Bootstrap);
  }
  const line = () =>
    screen.queryByText("tiny:1b can't use tools, so it can't read files or search.");

  it("says what it cannot do, and offers another", () => {
    withModel(false);
    expect(line()).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Choose another model" }));
    expect(onOpenSettings).toHaveBeenCalledWith("providers");
  });

  /** A saved task that runs `snapshot`, while Settings has `profile` now. */
  async function openTask(profile: object, snapshot: object) {
    const task = {
      id: "s1",
      mode: "chat",
      provider_profile_id: "p1",
      provider: { id: "p1", kind: "ollama", ...snapshot },
    };
    vi.spyOn(backend, "git").mockResolvedValue({ branch: "main" } as never);
    vi.spyOn(backend, "session").mockResolvedValue(task as never);
    const connect = vi.fn();
    onOpenSettings.mockReset();
    useSession.setState({
      connect,
      setTransportEnabled: vi.fn(),
      startConversation,
      mode: "work",
      timeline: [],
      artifacts: [],
      plan: [],
      sessionId: "s1",
      connected: true,
      busy: false,
    });
    const provider = {
      id: "p1",
      name: "Ollama",
      kind: "ollama",
      enabled: true,
      last_health: "healthy",
      ...profile,
    };
    renderRouted("/work/s1", {
      ...bootstrap,
      providers: [provider],
      settings: { ...settings, selected_provider_id: "p1" },
    } as unknown as Bootstrap);
    await waitFor(() => expect(backend.session).toHaveBeenCalled());
    await act(async () => undefined);
    connect.mockClear();
    return { connect, task };
  }
  const tiny = { model: "tiny:1b", capabilities: { tool_calling: false } };
  const able = { model: "qwen3:8b", capabilities: { tool_calling: true } };

  it("says nothing of a task that runs a model with tools, whatever Settings has now", async () => {
    await openTask(tiny, able);
    expect(line()).toBeNull();
  });

  it("speaks of the model an open task runs, and moves the task to the one chosen since", async () => {
    // The choice in Settings took the line away, and the task ran on as it was.
    const { connect, task } = await openTask(able, tiny);
    expect(line()).toBeInTheDocument();
    const updateSession = vi
      .spyOn(backend, "updateSession")
      .mockResolvedValue({ ...task, provider: { ...task.provider, ...able } } as never);

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Use qwen3:8b" }));
    });

    expect(updateSession).toHaveBeenCalledWith("s1", { provider_id: "p1" });
    expect(connect).toHaveBeenCalledWith("work", "s1");
    expect(line()).toBeNull();
    expect(onOpenSettings).not.toHaveBeenCalled();
  });

  it("offers Settings to a task when the model chosen there cannot do it either", async () => {
    await openTask(tiny, tiny);
    fireEvent.click(screen.getByRole("button", { name: "Choose another model" }));
    expect(onOpenSettings).toHaveBeenCalledWith("providers");
  });

  it("leaves another task on screen when it was opened while the model was saved", async () => {
    const { connect } = await openTask(able, tiny);
    let saved: (value: never) => void = () => undefined;
    vi.spyOn(backend, "updateSession").mockReturnValue(
      new Promise<never>((resolve) => (saved = resolve)),
    );
    fireEvent.click(screen.getByRole("button", { name: "Use qwen3:8b" }));
    act(() => useSession.setState({ sessionId: "s2" }));
    await act(async () => saved({ id: "s1" } as never));

    expect(connect).not.toHaveBeenCalled();
  });

  it("says nothing while nobody knows, or where research does the searching", () => {
    withModel(null);
    expect(line()).toBeNull();
    withModel(false, "research");
    expect(line()).toBeNull();
  });
});

/** Where the workbench is, and which task it was asked for, as App.tsx would. */
function Routed({ value = bootstrap }: { value?: Bootstrap }) {
  const location = useLocation();
  const [, mode, id] = location.pathname.split("/");
  return (
    <>
      <output data-testid="path">{`${location.pathname}${location.search}`}</output>
      <Workbench
        bootstrap={value}
        mode={mode as AppMode}
        requestedSessionId={id === "new" ? null : id}
        draft={id === "new"}
        onOpenSettings={onOpenSettings}
        settingsSection={null}
      />
    </>
  );
}

function renderRouted(path: string, value?: Bootstrap) {
  return renderBare(
    <MemoryNavigationProvider initialPath={path}>
      <ConfirmProvider>
        <Routed value={value} />
      </ConfirmProvider>
    </MemoryNavigationProvider>,
  );
}

describe("Workbench: research on a new task", () => {
  const { connect, startConversation: startReal } = useSession.getInitialState();

  beforeEach(() => {
    // The dialogs that earlier tests left open keep the shortcuts off.
    document.body.replaceChildren();
    vi.spyOn(backend, "git").mockResolvedValue({ branch: "main" } as never);
    useSession.setState({
      connect,
      startConversation: startReal,
      setTransportEnabled: vi.fn(),
      timeline: [],
      artifacts: [],
      plan: [],
      mode: "coding",
      sessionId: null,
      connected: false,
      busy: false,
      submitting: false,
    });
  });
  const address = () => screen.getByTestId("path").textContent;

  it("follows the choice in its address, and keeps the project", async () => {
    renderRouted("/work/new?in=p1");
    expect(useSession.getState().mode).toBe("work");
    expect(address()).toBe("/work/new?in=p1");

    await act(async () => void useSession.getState().setResearch(true));
    expect(address()).toBe("/work/new?in=p1&research=1");
    expect(useSession.getState().mode).toBe("research");

    await act(async () => void useSession.getState().setResearch(false));
    expect(address()).toBe("/work/new?in=p1");
    expect(useSession.getState().mode).toBe("work");
  });

  it("opens an address that asks for research as it is", () => {
    renderRouted("/work/new?research=1");
    expect(address()).toBe("/work/new?research=1");
    expect(useSession.getState().mode).toBe("research");
  });

  it.each(["stub all tasks", "stub project"])(
    "is the same new task again after %s was opened over it and closed",
    (page) => {
      renderRouted("/work/new?in=p1&research=1");
      fireEvent.click(screen.getByText(page));
      expect(address()).toMatch(/view=tasks|project=p2/);
      fireEvent.click(screen.getByText("stub close page"));
      expect(address()).toBe("/work/new?in=p1&research=1");
      expect(useSession.getState().mode).toBe("research");
    },
  );

  it("starts New task as a normal one", () => {
    renderRouted("/work/new?research=1");
    fireEvent.keyDown(window, { key: "n", ctrlKey: true });
    expect(address()).toBe("/work/new");
    expect(useSession.getState().mode).toBe("work");
  });
});

describe("Workbench: which task an address opens", () => {
  beforeEach(() => {
    localStorage.clear();
    startConversation.mockReset();
    onOpenSettings.mockReset();
    useToasts.setState({ toasts: [] });
    useApp.setState({ sidebarOpen: true, artifactOpen: false, runtimeOpen: false });
    useConversationModel.setState({ pendingPermission: null });
    useSession.setState({
      connect: vi.fn(),
      setTransportEnabled: vi.fn(),
      startConversation,
      timeline: [],
      artifacts: [],
      plan: [],
      mode: "work",
      sessionId: null,
      connected: false,
      busy: false,
    });
    vi.spyOn(backend, "git").mockResolvedValue({ branch: "main" } as never);
    vi.spyOn(backend, "session").mockResolvedValue({ id: "x" } as never);
  });

  it("says a deleted task is gone, forgets it, and opens a new one", async () => {
    // It opened an empty new task under the old address, without a word.
    rememberModeSession("work", "gone");
    vi.spyOn(backend, "session").mockRejectedValue(
      new ApiError("No such session", 404, "session_not_found", null, null),
    );
    renderRouted("/work/gone");

    await waitFor(() => expect(screen.getByTestId("path")).toHaveTextContent(/^\/work\/new$/));
    expect(useToasts.getState().toasts.map((item) => item.title)).toEqual([
      "That task is no longer here",
    ]);
    expect(lastModeSession("work")).toBeNull();
  });

  it("stays put when the task could not be read for another reason", async () => {
    rememberModeSession("work", "here");
    vi.spyOn(backend, "session").mockRejectedValue(new ApiError("Busy", 503, null, null, null));
    renderRouted("/work/here");

    await waitFor(() => expect(backend.session).toHaveBeenCalled());
    await act(async () => undefined);
    expect(screen.getByTestId("path")).toHaveTextContent("/work/here");
    expect(lastModeSession("work")).toBe("here");
  });

  it("opens a Work task in Work, whatever the address says", async () => {
    vi.spyOn(backend, "session").mockResolvedValue({ id: "t1", mode: "chat" } as never);
    useSession.setState({ sessionId: "t1" });
    renderRouted("/coding/t1");

    await waitFor(() => expect(screen.getByTestId("path")).toHaveTextContent(/^\/work\/t1$/));
    // Remembered as Code's, Ctrl+2 would come back here instead of to Code.
    expect(lastModeSession("coding")).toBeNull();
    expect(lastModeSession("work")).toBe("t1");
  });

  it("sets how the agent may act before the first message", async () => {
    const updateSession = vi.spyOn(backend, "updateSession");
    useSession.setState({ mode: "coding" });
    renderRouted("/coding/new");

    fireEvent.click(screen.getByText("stub permission supervised"));

    expect(await screen.findByText("stub permission strict")).toBeInTheDocument();
    expect(useConversationModel.getState().pendingPermission).toBe("strict");
    expect(updateSession).not.toHaveBeenCalled();
  });

  it("does not change how the agent may act while it works", () => {
    useSession.setState({ mode: "coding", busy: true });
    renderRouted("/coding/new");

    expect(screen.getByText("stub permission supervised")).toBeDisabled();
  });

  it("tells the palette what the side panel has here", () => {
    const folder = { id: "w1", name: "repo", path: "C:/repo" };
    const value = {
      ...bootstrap,
      settings: { ...settings, selected_workspace_id: "w1" },
      workspaces: [folder],
    } as unknown as Bootstrap;
    const { unmount } = renderRouted("/work/new", value);
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(screen.getByTestId("palette-panels")).toHaveTextContent(/^plan output library$/);
    expect(screen.getByTestId("palette-terminal")).toHaveTextContent("false");
    // No folder is open in Work, so choosing the default one opens Code there.
    expect(screen.getByTestId("palette-folder")).toHaveTextContent("none");
    unmount();

    useSession.setState({ mode: "coding" });
    renderRouted("/coding/new", value);
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(screen.getByTestId("palette-panels")).toHaveTextContent(
      /^plan output library files graph$/,
    );
    expect(screen.getByTestId("palette-terminal")).toHaveTextContent("true");
    expect(screen.getByTestId("palette-folder")).toHaveTextContent("w1");
  });

  it("opens a Code session in a folder chosen from Work, and moves nothing", async () => {
    useApp.setState({ bootstrap, refresh: vi.fn(async () => undefined) });
    vi.spyOn(backend, "settings").mockResolvedValue({
      ...settings,
      default_permission_mode: "auto_edit",
    });
    const saveSettings = vi.spyOn(backend, "saveSettings").mockResolvedValue(settings);
    const updateSession = vi.spyOn(backend, "updateSession").mockResolvedValue({} as never);
    vi.spyOn(backend, "session").mockResolvedValue({ id: "t1", mode: "work" } as never);
    useSession.setState({ sessionId: "t1" });
    renderRouted("/work/t1");

    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    fireEvent.click(screen.getByText("stub folder"));

    await waitFor(() => expect(screen.getByTestId("path")).toHaveTextContent(/^\/coding\/new$/));
    expect(saveSettings).toHaveBeenCalledWith(
      // Changed elsewhere since this copy was read, and kept.
      expect.objectContaining({
        selected_workspace_id: "w2",
        default_permission_mode: "auto_edit",
      }),
    );
    expect(updateSession).not.toHaveBeenCalled();
  });
});
