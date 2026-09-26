import { useEffect, useRef, useState } from "react";
import { useNavigate } from "../app/navigation";
import { Panel, PanelGroup, PanelResizeHandle } from "react-resizable-panels";
import type { Bootstrap, SessionSummary } from "../api/types";
import { backend } from "../api/client";
import { useMediaQuery } from "../hooks/useMediaQuery";
import { formatShortcut, matchesShortcut, modalIsOpen } from "../lib/shortcuts";
import { useApp } from "../store/app";
import { useSession } from "../store/session";
import { ArtifactPanel } from "./ArtifactPanel";
import { CapabilityChips } from "./CapabilityChips";
import { CommandPalette } from "./CommandPalette";
import { useConfirm } from "./ConfirmDialog";
import { Conversation } from "./Conversation";
import { RuntimePanel } from "./RuntimePanel";
import { SessionSidebar } from "./SessionSidebar";
import { TopBar } from "./TopBar";

type WorkbenchMode = "coding" | "research" | "chat";

/**
 * The application shell.
 *
 * Two layers: conversations on the left, the conversation in the middle. Every
 * artifact a run produces shares one panel on the right that opens on demand.
 * There is no activity rail, no surface-tab strip, and no bottom panel — those
 * three showed overlapping views of the same run state.
 */
export function Workbench({
  bootstrap,
  mode: requestedMode,
  requestedSessionId,
  draft,
  onOpenSettings,
  settingsSection,
  onBack,
}: {
  bootstrap: Bootstrap;
  mode: WorkbenchMode;
  requestedSessionId: string | null;
  draft: boolean;
  onOpenSettings: (section?: string) => void;
  /** The Settings section currently open over this screen, or null when closed. */
  settingsSection: string | null;
  onBack: () => void;
}) {
  const navigate = useNavigate();
  const confirm = useConfirm();
  const connect = useSession((state) => state.connect);
  const setTransportEnabled = useSession((state) => state.setTransportEnabled);
  const mode = useSession((state) => state.mode);
  const sessionId = useSession((state) => state.sessionId);
  const connected = useSession((state) => state.connected);
  const usage = useSession((state) => state.usage);
  const startConversation = useSession((state) => state.startConversation);
  const runtimeSignal = useSession(
    (state) =>
      state.timeline.filter(
        (item) =>
          item.kind === "error" ||
          (item.kind === "tool" &&
            (item.name === "run_command" || item.name === "run_tests"))
      ).length
  );

  const refresh = useApp((state) => state.refresh);
  const sidebarOpen = useApp((state) => state.sidebarOpen);
  const artifactOpen = useApp((state) => state.artifactOpen);
  const runtimeOpen = useApp((state) => state.runtimeOpen);
  const toggleSidebar = useApp((state) => state.toggleSidebar);
  const toggleArtifact = useApp((state) => state.toggleArtifact);
  const toggleRuntime = useApp((state) => state.toggleRuntime);
  const setSidebarOpen = useApp((state) => state.setSidebarOpen);
  const setArtifactOpen = useApp((state) => state.setArtifactOpen);
  const setRuntimeOpen = useApp((state) => state.setRuntimeOpen);
  const setArtifactTab = useApp((state) => state.setArtifactTab);

  const compact = useMediaQuery("(max-width: 1100px)");
  const [palette, setPalette] = useState(false);
  const [branch, setBranch] = useState<string | null>(null);
  const [binding, setBinding] = useState<SessionSummary | null>(
    requestedSessionId
      ? bootstrap.sessions.find((item) => item.id === requestedSessionId) ?? null
      : null
  );
  const previousRuntimeSignal = useRef(runtimeSignal);

  const shortcuts = bootstrap.settings.keyboard_shortcuts;
  const hasLoadedBinding = Boolean(sessionId && binding?.id === sessionId);
  const providerId = hasLoadedBinding
    ? binding?.provider_profile_id
    : bootstrap.settings.selected_provider_id;
  const provider = bootstrap.providers.find(
    (item) => item.id === providerId
  );
  const providerReady = Boolean(
    provider?.enabled &&
      provider.last_health === "healthy" &&
      provider.model.trim() &&
      (provider.kind !== "openrouter" || provider.api_key_configured)
  );
  const providerLabel = provider
    ? `${provider.name} · ${provider.model || "select model"}`
    : binding?.provider
      ? `${binding.provider.name ?? "Legacy provider"} · ${binding.provider.model ?? "model unavailable"}`
      : "No provider";
  const workspaceId = hasLoadedBinding
    ? binding?.workspace_profile_id
    : bootstrap.settings.selected_workspace_id;
  const workspace =
    bootstrap.workspaces.find((item) => item.id === workspaceId) ??
    binding?.workspace ??
    undefined;

  useEffect(() => {
    if (!requestedSessionId) {
      setBinding(null);
      return;
    }
    let mounted = true;
    void backend
      .session(requestedSessionId)
      .then((value) => {
        if (mounted) setBinding(value);
      })
      .catch(() => {
        if (mounted) setBinding(null);
      });
    return () => {
      mounted = false;
    };
  }, [requestedSessionId]);

  useEffect(() => {
    connect(requestedMode, requestedSessionId);
  }, [connect, requestedMode, requestedSessionId]);

  useEffect(() => {
    if (!draft || !sessionId) return;
    navigate(`/${requestedMode}/${sessionId}`, { replace: true });
  }, [draft, navigate, requestedMode, sessionId]);

  useEffect(() => {
    setTransportEnabled(providerReady);
    return () => setTransportEnabled(false);
  }, [providerReady, provider?.id, setTransportEnabled]);

  useEffect(() => {
    if (!workspace) {
      setBranch(null);
      return;
    }
    let active = true;
    void backend
      .git(workspace.id)
      .then((value) => {
        if (active) setBranch(value.branch);
      })
      .catch(() => {
        if (active) setBranch(null);
      });
    return () => {
      active = false;
    };
  }, [workspace?.id]);

  useEffect(() => {
    if (runtimeSignal > previousRuntimeSignal.current) {
      setRuntimeOpen(true);
    }
    previousRuntimeSignal.current = runtimeSignal;
  }, [runtimeSignal, setRuntimeOpen]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing) return;
      if (matchesShortcut(event, shortcuts, "command_palette")) {
        event.preventDefault();
        setPalette(true);
        return;
      }
      if (isEditableTarget(event.target) || modalIsOpen()) {
        return;
      }
      if (matchesShortcut(event, shortcuts, "toggle_sidebar")) {
        event.preventDefault();
        toggleSidebar();
      } else if (matchesShortcut(event, shortcuts, "toggle_bottom")) {
        event.preventDefault();
        toggleRuntime();
      } else if (matchesShortcut(event, shortcuts, "new_session")) {
        event.preventDefault();
        startConversation(requestedMode);
        navigate(`/${requestedMode}/new`);
      } else if (matchesShortcut(event, shortcuts, "toggle_inspector")) {
        event.preventDefault();
        toggleArtifact();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [
    navigate,
    requestedMode,
    shortcuts,
    startConversation,
    toggleArtifact,
    toggleRuntime,
    toggleSidebar,
  ]);

  async function selectWorkspace(id: string): Promise<void> {
    if (id === workspace?.id) return;
    try {
      if (sessionId) {
        if (
          !(await confirm({
            title: "Rebind this conversation to the selected project?",
            body: "Existing history remains readable, but future tools will use the new workspace snapshot.",
            confirmLabel: "Rebind",
          }))
        ) {
          return;
        }
        const updated = await backend.updateSession(sessionId, {
          workspace_id: id,
        });
        setBinding(updated);
        connect(requestedMode, sessionId);
        return;
      }
      await backend.saveSettings({ ...bootstrap.settings, selected_workspace_id: id });
      await refresh();
    } catch {
      // Settings → Workspaces surfaces the failure with full context.
      onOpenSettings("workspaces");
    }
  }

  async function rebindProvider(): Promise<void> {
    const selected = bootstrap.settings.selected_provider_id;
    if (!sessionId || !selected) {
      onOpenSettings("providers");
      return;
    }
    if (
      !(await confirm({
        title: "Use the currently selected model for this conversation?",
        body: "The existing history is preserved and future runs use a new provider snapshot.",
        confirmLabel: "Use this model",
      }))
    ) {
      return;
    }
    try {
      const updated = await backend.updateSession(sessionId, {
        provider_id: selected,
        ...(bootstrap.settings.selected_workspace_id
          ? { workspace_id: bootstrap.settings.selected_workspace_id }
          : {}),
      });
      setBinding(updated);
      connect(requestedMode, sessionId);
    } catch {
      onOpenSettings("providers");
    }
  }

  function goto(route: string): void {
    if (route.startsWith("/settings")) {
      onOpenSettings(route.split("/")[2] || "providers");
      return;
    }
    navigate(route);
    if (compact) setSidebarOpen(false);
  }

  function newConversation(): void {
    startConversation(requestedMode);
    goto(`/${requestedMode}/new`);
  }

  const sidebar = (
    <SessionSidebar
      onNewConversation={newConversation}
      mode={requestedMode}
      // A conversation's mode is fixed at creation, so switching modes starts a
      // new one in that workspace rather than converting this one.
      onSelectMode={(next) => {
        if (next === requestedMode) return;
        startConversation(next);
        goto(`/${next}/new`);
      }}
      onOpenSession={(id) => goto(`/${requestedMode}/${id}`)}
      // Both open the drawer over this screen. Audit used to navigate to
      // `/audit`, which matches no workbench route — so opening the activity log
      // from inside a conversation tore the workbench down, dropped the socket,
      // and closing it landed on the workspace chooser instead of the
      // conversation you were reading.
      onOpenSettings={() => onOpenSettings("providers")}
      onOpenAudit={() => onOpenSettings("audit")}
      settingsActive={settingsSection !== null && settingsSection !== "audit"}
      auditActive={settingsSection === "audit"}
      // The route still names the deleted session, so stay only if something
      // else was deleted.
      onSessionDeleted={(id) => {
        if (id === requestedSessionId || id === sessionId) newConversation();
      }}
      newSessionShortcut={formatShortcut(shortcuts, "new_session")}
    />
  );

  // Chat is conversation-only: no artifact or runtime surfaces, wide measure.
  const chatOnly = requestedMode === "chat";

  const workArea = chatOnly ? (
    <div className="work-area">
      <section className="center-surface">
        <Conversation workspaceId={workspace?.id} />
      </section>
    </div>
  ) : compact ? (
    <div className="work-area">
      <section className="center-surface">
        <Conversation workspaceId={workspace?.id} />
      </section>
      {artifactOpen && (
        <>
          <button
            className="drawer-backdrop artifact-backdrop"
            aria-label="Close artifact panel"
            onClick={() => setArtifactOpen(false)}
          />
          <ArtifactPanel
            workspace={workspace}
            mode={mode}
            onClose={() => setArtifactOpen(false)}
          />
        </>
      )}
    </div>
  ) : (
    <PanelGroup
      autoSaveId="friday:artifact-layout"
      className="work-area"
      direction="horizontal"
    >
      {/* Complements the 38 the artifacts panel takes when it is open. */}
      <Panel id="conversation" order={1} defaultSize={62} minSize={30}>
        <section className="center-surface">
          <Conversation workspaceId={workspace?.id} />
        </section>
      </Panel>
      {artifactOpen && (
        <>
          <ResizeHandle />
          <Panel id="artifacts" order={2} defaultSize={38} minSize={22} maxSize={70}>
            <ArtifactPanel workspace={workspace} mode={mode} />
          </Panel>
        </>
      )}
    </PanelGroup>
  );

  const main = (
    <div className="app-main">
      <TopBar
        workspaces={bootstrap.workspaces}
        workspace={workspace}
        branch={branch}
        onSelectWorkspace={(id) => void selectWorkspace(id)}
        onManageWorkspaces={() => onOpenSettings("workspaces")}
        mode={mode}
        provider={providerLabel}
        healthy={provider?.last_health === "healthy"}
        connected={connected}
        permission={
          binding?.permission?.mode ??
          workspace?.permission_mode ??
          bootstrap.settings.default_permission_mode
        }
        usage={usage}
        paletteShortcut={formatShortcut(shortcuts, "command_palette")}
        onOpenPalette={() => setPalette(true)}
        onToggleSidebar={toggleSidebar}
        showSidebarToggle={compact || !sidebarOpen}
        artifactOpen={artifactOpen}
        onToggleArtifact={toggleArtifact}
        onBack={onBack}
      />

      {!providerReady && (
        <div className="model-setup-banner" role="status">
          <span>
            <strong>
              {binding?.requires_rebind
                ? "Rebind this conversation to continue"
                : "Connect a model to start chatting"}
            </strong>
            <small>
              {binding?.requires_rebind
                ? "Historical messages remain readable until a current provider is selected."
                : "OpenRouter, Ollama, and vLLM are available in Settings."}
            </small>
          </span>
          <button
            onClick={() =>
              binding?.requires_rebind
                ? void rebindProvider()
                : onOpenSettings("providers")
            }
          >
            {binding?.requires_rebind ? "Use active model" : "Open Settings"}
          </button>
        </div>
      )}

      <CapabilityChips onOpenSettings={onOpenSettings} />

      {chatOnly ? (
        <div className="workbench-stack">{workArea}</div>
      ) : compact ? (
        <div className="workbench-stack">
          {workArea}
          {runtimeOpen && (
            <>
              <button
                className="drawer-backdrop runtime-backdrop"
                aria-label="Close runtime panel"
                onClick={() => setRuntimeOpen(false)}
              />
              <div className="runtime-drawer">
                <RuntimePanel onClose={() => setRuntimeOpen(false)} />
              </div>
            </>
          )}
        </div>
      ) : (
        <PanelGroup
          autoSaveId="friday:runtime-layout"
          className="workbench-stack"
          direction="vertical"
        >
          {/* Complements the runtime panel's 28. */}
          <Panel id="work-area" order={1} defaultSize={72} minSize={35}>
            {workArea}
          </Panel>
          {runtimeOpen && (
            <>
              <ResizeHandle axis="horizontal" />
              <Panel id="runtime" order={2} defaultSize={28} minSize={15} maxSize={55}>
                <RuntimePanel onClose={() => setRuntimeOpen(false)} />
              </Panel>
            </>
          )}
        </PanelGroup>
      )}
    </div>
  );

  return (
    <div className="app-shell">
      {compact ? (
        <>
          {sidebarOpen && (
            <>
              <button
                className="drawer-backdrop sidebar-backdrop"
                aria-label="Close sidebar"
                onClick={() => setSidebarOpen(false)}
              />
              {sidebar}
            </>
          )}
          {main}
        </>
      ) : (
        <PanelGroup autoSaveId="friday:primary-layout" className="app-panels" direction="horizontal">
          {sidebarOpen && (
            <>
              <Panel id="sidebar" order={1} defaultSize={19} minSize={14} maxSize={32}>
                {sidebar}
              </Panel>
              <ResizeHandle />
            </>
          )}
          {/* Complements the sidebar's 19. */}
          <Panel id="main" order={2} defaultSize={81} minSize={50}>
            {main}
          </Panel>
        </PanelGroup>
      )}

      <CommandPalette
        open={palette}
        onOpenChange={setPalette}
        shortcuts={shortcuts}
        workspaces={bootstrap.workspaces}
        selectedWorkspaceId={bootstrap.settings.selected_workspace_id}
        onSelectWorkspace={(id) => void selectWorkspace(id)}
        onNavigate={goto}
        onArtifactTab={setArtifactTab}
        onStartConversation={(next) => {
          startConversation(next);
          goto(`/${next}/new`);
        }}
        onToggleSidebar={toggleSidebar}
        onToggleArtifact={toggleArtifact}
        onToggleRuntime={toggleRuntime}
      />
    </div>
  );
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return Boolean(target.closest("input, textarea, select, [contenteditable='true']"));
}

function ResizeHandle({ axis = "vertical" }: { axis?: "vertical" | "horizontal" }) {
  return (
    <PanelResizeHandle
      className={`workbench-resize-handle ${axis === "horizontal" ? "horizontal" : ""}`}
    >
      <span />
    </PanelResizeHandle>
  );
}
