import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useShallow } from "zustand/react/shallow";
import { ArrowLeft, FolderOpen, Square } from "lucide-react";
import { useLocation, useNavigate } from "../app/navigation";
import { ErrorBoundary } from "../app/ErrorBoundary";
import { Panel, PanelGroup, PanelResizeHandle } from "react-resizable-panels";
import type { Bootstrap, PermissionMode, ProviderProfile, SessionSummary } from "../api/types";
import { backend } from "../api/client";
import { useMediaQuery } from "../hooks/useMediaQuery";
import { useRunNotifications } from "../hooks/useRunNotifications";
import {
  appModeOf,
  draftRoute,
  forgetSession,
  ITEM_NOUN,
  onNewItemRequest,
  rememberModeSession,
  sessionRoute,
  type AppMode,
  type StartKind,
} from "../lib/modeMemory";
import { rememberWorkspace } from "../lib/recentWorkspaces";
import { formatShortcut, matchesShortcut, modalIsOpen } from "../lib/shortcuts";
import { isNotFound } from "../lib/apiErrors";
import { folderName, sameFolder } from "../lib/folderPath";
import { useApp, type ArtifactTab } from "../store/app";
import { useCodeGraphLive } from "../store/codeGraphLive";
import { isProblem, researchViews, useSession, type SessionState } from "../store/session";
import { PLAN_APPROVED_PROMPT, PlanApprovalCard } from "./PlanApprovalCard";
import { toast } from "../store/toasts";
import { ArtifactPanel } from "./ArtifactPanel";
import { CommandPalette } from "./CommandPalette";
import { useConfirm } from "./ConfirmDialog";
import { Conversation } from "./Conversation";
import { InterruptedRunBanner } from "./InterruptedRunBanner";
import { ModelSetupCard } from "./ModelSetupCard";
import { ModelStatus } from "./ModelStatus";
import { ProjectView } from "./ProjectView";
import { ConversationSettingsDialog } from "./ConversationSettingsDialog";
import { documentsOf, isDocumentStep } from "./DocumentsList";
import { RuntimePanel } from "./RuntimePanel";
import { RuntimeRow } from "./RuntimeRow";
import { SessionSidebar } from "./SessionSidebar";
import { TaskCenter } from "./TaskCenter";
import { TaskListPage } from "./TaskListPage";
import { PermissionPicker, TopBar } from "./TopBar";
import { canSwitchThinking, useConversationModel } from "../store/conversationModel";
import { useActivityToggle } from "../store/activity";
import { useProjects } from "../store/projects";

/**
 * The application shell.
 *
 * Two layers: conversations on the left, the conversation in the middle. Every
 * artifact a run produces shares one panel on the right that opens on demand.
 * There is no activity rail, no surface-tab strip, and no bottom panel — those
 * three showed overlapping views of the same run state.
 */
/** What carries out the plan on screen. With history off the agent forgot it as
 * the mode changed, so it is sent along: told only "go ahead", it would guess. */
function goAhead({ forgotAbove, timeline }: Pick<SessionState, "forgotAbove" | "timeline">) {
  const plan = [...timeline].reverse().find((item) => item.kind === "assistant");
  return forgotAbove && plan?.kind === "assistant"
    ? `${PLAN_APPROVED_PROMPT}\n\nThe plan:\n\n${plan.text}`
    : PLAN_APPROVED_PROMPT;
}

/**
 * Resolves true once this session's socket is ready, or false if it does not
 * come back or another one was opened meanwhile.
 */
function untilConnected(sessionId: string, timeoutMs = 15_000): Promise<boolean> {
  return new Promise((resolve) => {
    const settled = (state: { connected: boolean; sessionId: string | null }): boolean | null =>
      state.sessionId !== sessionId ? false : state.connected ? true : null;
    const now = settled(useSession.getState());
    if (now !== null) {
      resolve(now);
      return;
    }
    const timer = setTimeout(() => {
      unsubscribe();
      resolve(false);
    }, timeoutMs);
    const unsubscribe = useSession.subscribe((state) => {
      const result = settled(state);
      if (result === null) return;
      clearTimeout(timer);
      unsubscribe();
      resolve(result);
    });
  });
}

/** Set up, and it answered the last check. */
function isReady(provider: ProviderProfile | undefined): provider is ProviderProfile {
  return Boolean(
    provider?.enabled &&
    provider.last_health === "healthy" &&
    provider.model.trim() &&
    (provider.kind !== "openrouter" || provider.api_key_configured),
  );
}

/** Only when the provider says so; null means that nobody has asked it yet. */
function lacksTools(provider: Partial<ProviderProfile> | null | undefined): boolean {
  return provider?.capabilities?.tool_calling === false;
}

export function Workbench({
  bootstrap,
  mode: requestedMode,
  requestedSessionId,
  draft,
  onOpenSettings,
  settingsSection,
}: {
  bootstrap: Bootstrap;
  mode: AppMode;
  requestedSessionId: string | null;
  draft: boolean;
  onOpenSettings: (section?: string) => void;
  /** The Settings section currently open over this screen, or null when closed. */
  settingsSection: string | null;
}) {
  const navigate = useNavigate();
  const location = useLocation();
  // `?project=<id>` shows that project in the main area; `?in=<id>` on a new
  // conversation's route makes the conversation part of it.
  const routeParams = new URLSearchParams(location.search);
  const projectViewId = routeParams.get("project");
  // `?view=tasks` shows every task in the main area, over the open one.
  const taskListOpen = !projectViewId && routeParams.get("view") === "tasks";
  const draftInProject = draft ? routeParams.get("in") : null;
  // `/work/new?research=1`: a new Work task that researches.
  const draftResearch = draft && requestedMode === "work" && routeParams.get("research") === "1";
  const setDraftProject = useProjects((state) => state.setDraftProject);
  useEffect(() => {
    setDraftProject(draftInProject);
  }, [draftInProject, setDraftProject]);
  // The project this screen works in: the one on screen, the one a new
  // conversation is about to join, or the open conversation's. The top bar
  // names it, and a new conversation started from here joins it (B-198).
  const openConversationProjectId = useSession((state) => state.projectId);
  const conversationTitle = useSession((state) => state.sessionTitle);
  const projects = useProjects((state) => state.projects);
  const loadProjects = useProjects((state) => state.load);
  const contextProjectId = projectViewId ?? draftInProject ?? openConversationProjectId;
  const contextProject = contextProjectId
    ? projects?.find((item) => item.id === contextProjectId)
    : undefined;
  useEffect(() => {
    if (contextProjectId && projects === null) void loadProjects();
  }, [contextProjectId, projects, loadProjects]);
  // Read by handlers registered once (the keyboard, /clear). Until the list
  // has loaded the id is taken on trust; once it has, a deleted project is
  // simply not joined.
  const newConversationProjectRef = useRef<string | null>(null);
  newConversationProjectRef.current =
    contextProject?.id ?? (projects === null ? contextProjectId : null);
  /** A new item's route: inside the project this screen works in. */
  const newConversationRoute = useCallback(
    (next: StartKind): string => draftRoute(next, newConversationProjectRef.current),
    [],
  );
  const confirm = useConfirm();
  const connect = useSession((state) => state.connect);
  const reopenWith = useSession((state) => state.reopenWith);
  const setTransportEnabled = useSession((state) => state.setTransportEnabled);
  const mode = useSession((state) => state.mode);
  /** "task" in Work, "session" in Code, for what the user sees. */
  const noun = ITEM_NOUN[requestedMode];
  const sessionId = useSession((state) => state.sessionId);
  const connected = useSession((state) => state.connected);
  const startConversation = useSession((state) => state.startConversation);
  const runtimeSignal = useSession(
    (state) =>
      state.timeline.filter(
        (item) =>
          isProblem(item) ||
          (item.kind === "tool" && (item.name === "run_command" || item.name === "run_tests")),
      ).length,
  );

  const refresh = useApp((state) => state.refresh);
  const changeSettings = useApp((state) => state.changeSettings);
  const sidebarOpen = useApp((state) => state.sidebarOpen);
  const artifactOpen = useApp((state) => state.artifactOpen);
  const runtimeOpen = useApp((state) => state.runtimeOpen);
  const toggleSidebar = useApp((state) => state.toggleSidebar);
  const setSidebarOpen = useApp((state) => state.setSidebarOpen);
  const toggleArtifact = useApp((state) => state.toggleArtifact);
  const toggleRuntime = useApp((state) => state.toggleRuntime);
  const setArtifactOpen = useApp((state) => state.setArtifactOpen);
  const setRuntimeOpen = useApp((state) => state.setRuntimeOpen);
  const setArtifactTab = useApp((state) => state.setArtifactTab);
  const setGraphExpanded = useCodeGraphLive((state) => state.setExpanded);
  useRunNotifications(bootstrap.settings.desktop?.notify_when_done !== false, navigate);
  const setShortcutsOpen = useApp((state) => state.setShortcutsOpen);
  const busy = useSession((state) => state.busy);
  const lastIsAnswer = useSession((state) => state.timeline.at(-1)?.kind === "assistant");
  const [approvingPlan, setApprovingPlan] = useState(false);
  const stop = useSession((state) => state.stop);

  const compact = useMediaQuery("(max-width: 1100px)");
  // Below the compact width the sidebar is a drawer over the conversation. It
  // used the persisted desktop `sidebarOpen`, so every conversation opened
  // hidden behind it, and closing it wrote "sidebar closed" into the wide
  // layout's saved preference. The drawer has its own state, closed by default.
  const [drawerOpen, setDrawerOpen] = useState(false);
  const toggleSidebarForLayout = useCallback(() => {
    if (compact) setDrawerOpen((open) => !open);
    else toggleSidebar();
  }, [compact, toggleSidebar]);
  // The sidebar's own close button. It unmounts with the column, so focus moves
  // to the top bar's button that brings it back rather than being dropped.
  const closeSidebar = useCallback(() => {
    if (compact) setDrawerOpen(false);
    else setSidebarOpen(false);
    window.requestAnimationFrame(() =>
      document.querySelector<HTMLButtonElement>("[data-sidebar-toggle]")?.focus(),
    );
  }, [compact, setSidebarOpen]);
  const [palette, setPalette] = useState(false);
  const [conversationSettingsOpen, setConversationSettingsOpen] = useState(false);
  const [branch, setBranch] = useState<string | null>(null);
  const [binding, setBinding] = useState<SessionSummary | null>(
    requestedSessionId
      ? (bootstrap.sessions.find((item) => item.id === requestedSessionId) ?? null)
      : null,
  );
  /** How the agent may act, just chosen for a task and not yet taken on by it. */
  const [choosing, setChoosing] = useState<{ sessionId: string; mode: PermissionMode } | null>(
    null,
  );
  const previousRuntimeSignal = useRef(runtimeSignal);
  /**
   * The session a draft route just created with its first prompt.
   *
   * That prompt is still in flight on the socket that created the session.
   * Rewriting `/mode/new` to `/mode/<id>` changes `requestedSessionId`, and
   * treating that as a request to open the session replaced the socket before
   * it could send — every new conversation silently lost its first prompt.
   */
  const adoptedSessionRef = useRef<string | null>(null);

  const shortcuts = bootstrap.settings.keyboard_shortcuts;
  const hasLoadedBinding = Boolean(sessionId && binding?.id === sessionId);
  const providerId = hasLoadedBinding
    ? binding?.provider_profile_id
    : bootstrap.settings.selected_provider_id;
  const provider = bootstrap.providers.find((item) => item.id === providerId);
  const providerReady = isReady(provider);
  // An open task runs the copy of its model that it was given, whatever has
  // been chosen in Settings since. Research searches by itself, whatever its
  // model can do.
  const answering = sessionId ? (hasLoadedBinding ? binding?.provider : null) : provider;
  const withoutTools = providerReady && mode !== "research" && lacksTools(answering);
  // So a new choice reaches an open task only when it is moved to it.
  const chosen = bootstrap.providers.find(
    (item) => item.id === bootstrap.settings.selected_provider_id,
  );
  const moveTo = sessionId && isReady(chosen) && !lacksTools(chosen) ? chosen : null;
  const updateConversationModel = useConversationModel((state) => state.update);
  const pendingPermission = useConversationModel((state) => state.pendingPermission);
  const bindingSettings = hasLoadedBinding ? (binding?.settings ?? null) : undefined;
  const thinkByDefault = bootstrap.settings.local_models?.think_by_default ?? false;
  useEffect(() => {
    updateConversationModel({
      canThink: canSwitchThinking(provider),
      local: provider?.kind === "ollama",
      thinkByDefault,
      // Until a new conversation's binding arrives, keep what it was created
      // with; a conversation not created yet has no settings of its own.
      ...(sessionId
        ? bindingSettings !== undefined
          ? { settings: bindingSettings }
          : {}
        : { settings: null }),
    });
  }, [provider, thinkByDefault, sessionId, bindingSettings, updateConversationModel]);
  const providerLabel = provider
    ? `${provider.name} · ${provider.model || "select model"}`
    : binding?.provider
      ? `${binding.provider.name ?? "Legacy provider"} · ${binding.provider.model ?? "model unavailable"}`
      : "No provider";
  const workspaceId = hasLoadedBinding
    ? binding?.workspace_profile_id
    : bootstrap.settings.selected_workspace_id;
  const workspace =
    bootstrap.workspaces.find((item) => item.id === workspaceId) ?? binding?.workspace ?? undefined;

  useEffect(() => {
    if (!requestedSessionId) {
      setBinding(null);
      return;
    }
    let mounted = true;
    void backend
      .session(requestedSessionId)
      .then((value) => {
        if (!mounted) return;
        // An address in the other mode (an old link, a hand-typed one): Code's
        // shell around a Work task offered folders and commands it has not got.
        if (value.mode && appModeOf(value.mode) !== requestedMode) {
          // This mode remembered it on the way in, and would bring it back
          // each time instead of a task of its own.
          forgetSession(value.id);
          navigate(sessionRoute(value.mode, value.id), { replace: true });
          return;
        }
        setBinding(value);
        // The mode picked for a session not created yet is now the session's.
        useConversationModel.getState().update({ pendingPermission: null });
      })
      .catch((error: unknown) => {
        if (!mounted) return;
        setBinding(null);
        if (!isNotFound(error)) return;
        // An old link, or a task deleted since this mode last showed it. An
        // empty new task with nothing said read as "your work is gone".
        forgetSession(requestedSessionId);
        toast({
          level: "info",
          title: `That ${ITEM_NOUN[requestedMode].one} is no longer here`,
          message: "It may have been deleted. This is a new one.",
        });
        navigate(draftRoute(requestedMode), { replace: true });
      });
    return () => {
      mounted = false;
    };
  }, [navigate, requestedMode, requestedSessionId]);

  useEffect(() => {
    const adopted = adoptedSessionRef.current;
    adoptedSessionRef.current = null;
    // The route is only catching up with the conversation this workbench is
    // already attached to; the store's connection is the right one.
    if (requestedSessionId !== null && requestedSessionId === adopted) return;
    // A stored task's own mode (chat, research) is adopted once its row loads.
    connect(draftResearch ? "research" : requestedMode, requestedSessionId);
  }, [connect, draftResearch, requestedMode, requestedSessionId]);

  // Research turned on or off on a new task: its address says so, for a reload.
  // In place of the old one, so that Back does not step through the choices.
  useEffect(() => {
    if (!draft || requestedMode !== "work") return;
    // As it is now: `connect` above may just have changed it.
    const open = useSession.getState();
    if (open.sessionId || (open.mode === "research") === draftResearch) return;
    const query = new URLSearchParams(location.search);
    if (draftResearch) query.delete("research");
    else query.set("research", "1");
    const search = query.toString();
    navigate(`${location.pathname}${search ? `?${search}` : ""}`, { replace: true });
  }, [draft, draftResearch, location.pathname, location.search, mode, navigate, requestedMode]);

  useEffect(() => {
    if (!draft || !sessionId) return;
    // Only a conversation this draft created, which the store still holds.
    // Arriving at `/mode/new` from an open conversation, this render still
    // sees that conversation's id: `connect` above has just cleared it, but
    // after the render. Adopting it sent the route back to the old
    // conversation and dropped `?in=<project>`, so the next message started a
    // conversation outside the project (B-197).
    if (useSession.getState().sessionId !== sessionId) return;
    adoptedSessionRef.current = sessionId;
    navigate(`/${requestedMode}/${sessionId}`, { replace: true });
  }, [draft, navigate, requestedMode, sessionId]);

  // Remember which conversation this mode shows, so switching modes and back
  // returns here instead of to an empty draft.
  useEffect(() => {
    if (workspace?.id && requestedMode === "coding") rememberWorkspace(workspace.id);
  }, [workspace?.id, requestedMode]);

  useEffect(() => {
    if (sessionId) rememberModeSession(requestedMode, sessionId);
  }, [requestedMode, sessionId]);

  // The side panel opens by itself once per task: the first time, during a
  // run, that the task makes a plan or an output. Never again in that task,
  // and never while reading an old one (UX.md §3: panels do not open in the
  // middle of reading). Below the compact width it would cover the
  // conversation, so there it waits to be asked for.
  const plan = useSession((state) => state.plan);
  // Only what Outputs shows: a canvas, or a research report. A task's
  // history also holds file and turn checkpoints (Code's rollback points), and
  // counting those opened the panel on an empty Outputs tab.
  const outputs = useSession((state) =>
    state.artifacts
      .filter((item) => item.kind === "canvas" || item.kind === "report")
      .map((item) => `${item.kind}:${item.id}`)
      .join(" "),
  );
  const documentSteps = useSession((state) => state.timeline.filter(isDocumentStep).length);
  // What the side panel can show here, for the palette's commands: a command
  // for a view this task does not have opened the panel on something else.
  const hasCanvas = useSession((state) => state.artifacts.some((item) => item.kind === "canvas"));
  const hasDocuments = useSession((state) => documentsOf(state.timeline).length > 0);
  const hasChanges = useSession((state) =>
    state.artifacts.some((item) => item.kind === "file_checkpoint"),
  );
  const research = useSession(useShallow(researchViews));
  const panels = useMemo<ArtifactTab[]>(() => {
    const list: ArtifactTab[] = ["plan", "output", "library", ...research];
    if (hasDocuments) list.push("documents");
    if (hasCanvas) list.push("canvas");
    if (mode === "coding" && hasChanges) list.push("changes");
    if (mode === "coding" && workspace) list.push("files", "graph");
    return list;
  }, [hasCanvas, hasChanges, hasDocuments, mode, research, workspace]);
  const autoOpened = useRef(new Set<string>());
  // What the task had when its run began. A saved one has all it ever made,
  // and the panel opened on that at the next message, whatever it said.
  const had = useRef({ sessionId, plan, outputs, documentSteps });
  useEffect(() => {
    if (!busy || had.current.sessionId !== sessionId) {
      had.current = { sessionId, plan, outputs, documentSteps };
      return;
    }
    if (compact || !sessionId || autoOpened.current.has(sessionId)) return;
    const known = had.current.outputs.split(" ");
    const made = outputs.split(" ").find((item) => item && !known.includes(item));
    const tab: ArtifactTab | null =
      plan.length && plan !== had.current.plan
        ? "plan"
        : made
          ? made.startsWith("canvas:")
            ? "canvas"
            : "report"
          : documentSteps > had.current.documentSteps
            ? "documents"
            : null;
    if (!tab) return;
    autoOpened.current.add(sessionId);
    const app = useApp.getState();
    if (!app.artifactOpen) app.setArtifactTab(tab);
  }, [busy, compact, documentSteps, outputs, plan, sessionId]);

  // Below the compact width the artifact panel covers the conversation. It must
  // never be what a newly opened conversation shows, so close it whenever the
  // conversation changes; the wide layout keeps its saved preference.
  const compactRef = useRef(compact);
  compactRef.current = compact;
  useEffect(() => {
    if (compactRef.current) useApp.getState().setArtifactOpen(false);
  }, [sessionId]);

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
  }, [workspace]);

  useEffect(() => {
    // Work has no runtime panel; opening it there would only leave it open,
    // unasked for, in the next coding conversation. And only for what a run
    // does now: the commands of a saved session opened it to be read.
    if (requestedMode !== "work" && busy && runtimeSignal > previousRuntimeSignal.current) {
      setRuntimeOpen(true);
    }
    previousRuntimeSignal.current = runtimeSignal;
  }, [busy, requestedMode, runtimeSignal, setRuntimeOpen]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing) return;
      if (matchesShortcut(event, shortcuts, "command_palette")) {
        event.preventDefault();
        setPalette(true);
        return;
      }
      if (modalIsOpen()) return;
      // These three work while typing: the composer has focus almost all the
      // time, and a "new conversation" key that ignores it does nothing (B-012).
      if (matchesShortcut(event, shortcuts, "new_session")) {
        event.preventDefault();
        const route = newConversationRoute(requestedMode);
        startConversation(requestedMode);
        navigate(route);
        return;
      }
      if (event.key === "Escape" && useSession.getState().busy) {
        // In a field of its own Esc is that field's: cancelling a file's
        // rename in the side panel stopped the agent's run.
        if (isEditableTarget(event.target) && !inComposer(event.target)) return;
        event.preventDefault();
        useSession.getState().stop();
        return;
      }
      if (
        (event.ctrlKey || event.metaKey) &&
        event.shiftKey &&
        !event.altKey &&
        event.key.toLowerCase() === "c"
      ) {
        // In the user's own shell this is the key to copy from it.
        if (event.target instanceof Element && event.target.closest(".terminal-host")) return;
        event.preventDefault();
        void copyLastResponse();
        return;
      }
      // Works from the composer too: no text editing uses this combination.
      if (matchesShortcut(event, shortcuts, "toggle_activity")) {
        event.preventDefault();
        useActivityToggle.getState().toggleAll();
        return;
      }
      if (isEditableTarget(event.target)) return;
      if (matchesShortcut(event, shortcuts, "toggle_sidebar")) {
        event.preventDefault();
        toggleSidebarForLayout();
      } else if (matchesShortcut(event, shortcuts, "toggle_bottom")) {
        event.preventDefault();
        if (requestedMode === "work") {
          // Work has no runtime panel: its tool output is the artifact
          // panel's Output tab, so the key opens the panel there, or closes it.
          const app = useApp.getState();
          if (app.artifactOpen) app.setArtifactOpen(false);
          else app.setArtifactTab("output");
        } else {
          toggleRuntime();
        }
      } else if (matchesShortcut(event, shortcuts, "toggle_inspector")) {
        event.preventDefault();
        toggleArtifact();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [
    navigate,
    newConversationRoute,
    requestedMode,
    shortcuts,
    startConversation,
    toggleArtifact,
    toggleRuntime,
    toggleSidebarForLayout,
  ]);

  async function selectWorkspace(id: string): Promise<void> {
    if (id === workspace?.id && requestedMode === "coding") return;
    if (requestedMode === "coding" && sessionId && busy) {
      toast({
        level: "warning",
        title: "Stop the current run first",
        message: "A session moves to another folder between runs.",
      });
      return;
    }
    try {
      if (requestedMode !== "coding") {
        // Only Code works in a folder: choosing one from Work (the palette)
        // opens a Code session there. A Work task has nothing to move.
        await changeSettings((current) => ({ ...current, selected_workspace_id: id }));
        await refresh();
        startConversation("coding");
        goto(draftRoute("coding"));
        return;
      }
      if (sessionId) {
        const folder = bootstrap.workspaces.find((item) => item.id === id);
        if (
          !(await confirm({
            title: `Move this session to “${folder?.name ?? "the selected folder"}”?`,
            body: "Its messages stay. From now on it reads and changes files in that folder.",
            confirmLabel: "Move the session",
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
      await changeSettings((current) => ({ ...current, selected_workspace_id: id }));
      await refresh();
    } catch (cause) {
      toast({
        level: "error",
        title: "Could not use that folder",
        message: cause instanceof Error ? cause.message : String(cause),
        action: { label: "Folders", run: () => onOpenSettings("workspaces") },
      });
    }
  }

  /**
   * Choose the folder a new Code session works in, from its "Working in" line.
   * A folder already registered is selected rather than added twice.
   */
  async function openFolder(): Promise<void> {
    const choose = window.flowDesktop?.selectWorkspace;
    if (!choose) {
      // In a browser there is no folder picker; Settings adds one by path.
      onOpenSettings("workspaces");
      return;
    }
    const path = await choose();
    if (!path) return;
    const platform = window.flowDesktop?.platform;
    try {
      const existing = bootstrap.workspaces.find((item) => sameFolder(item.path, path, platform));
      const id =
        existing?.id ??
        (
          await backend.createWorkspace({
            name: folderName(path) || "Project",
            path,
            permission_mode: "supervised",
            execution_profile: "no_exec",
            trusted: false,
            research_enabled: false,
          })
        ).id;
      await selectWorkspace(id);
    } catch (cause) {
      toast({
        level: "error",
        title: "Could not open that folder",
        message: cause instanceof Error ? cause.message : String(cause),
      });
    }
  }

  /** Change how the agent may act in this conversation, from the header. */
  // The code map over the whole window: a coding conversation with a folder.
  const openCodeMap =
    mode === "coding" && workspace
      ? () => {
          setArtifactTab("graph");
          setGraphExpanded(true);
        }
      : undefined;

  /** Whether the mode changed. */
  async function changePermission(permission_mode: PermissionMode): Promise<boolean> {
    if (busy) {
      toast({
        level: "warning",
        title: "Stop the current run first",
        message: "The permission mode changes between runs.",
      });
      return false;
    }
    if (
      permission_mode === "full" &&
      !(await confirm({
        title: `Turn on Full auto for this ${noun.one}?`,
        body: "The agent stops asking before edits and most commands. It still asks about secrets, the network, anything outside the project and changes to Windows, but it cannot see into a script it writes and runs. Only Docker truly isolates commands.",
        confirmLabel: "Turn on Full auto",
        tone: "danger",
      }))
    ) {
      return false;
    }
    if (!sessionId) {
      // Not created yet: it is created in this mode, with its first message.
      useConversationModel.getState().update({ pendingPermission: permission_mode });
      return true;
    }
    // Shown at once, over a chat that stays as it is.
    const choice = { sessionId, mode: permission_mode };
    setChoosing(choice);
    try {
      // The mode is fixed when the conversation connects.
      const updated = await reopenWith(() => backend.updateSession(sessionId, { permission_mode }));
      // Another one was opened while it was saved: that one stays on screen.
      if (useSession.getState().sessionId === sessionId) setBinding(updated);
      return true;
    } catch (cause) {
      toast({
        level: "error",
        title: "Could not change the permission mode",
        message: cause instanceof Error ? cause.message : String(cause),
      });
      return false;
    } finally {
      // A newer choice is shown until it is settled itself.
      setChoosing((current) => (current === choice ? null : current));
    }
  }

  /** Switch to what was chosen, then tell the agent to go ahead. */
  async function approvePlan(permission_mode: PermissionMode): Promise<void> {
    // The plan of this session: the go-ahead must not reach another one.
    if (!sessionId) return;
    setApprovingPlan(true);
    try {
      if (!(await changePermission(permission_mode))) return;
      const sent =
        (await untilConnected(sessionId)) &&
        (await useSession.getState().sendPrompt(goAhead(useSession.getState())));
      if (!sent) {
        const left = useSession.getState().sessionId !== sessionId;
        toast({
          level: "error",
          title: "The plan was not started",
          message: left
            ? `The mode has changed. Open that ${noun.one} again and send “go ahead”.`
            : `The mode has changed. Send “go ahead” when the ${noun.one} has connected again.`,
        });
      }
    } finally {
      setApprovingPlan(false);
    }
  }

  const planWaiting =
    binding?.permission?.mode === "strict" && !busy && lastIsAnswer && Boolean(sessionId);

  /** Move the open task onto the model new tasks use. Its messages stay. */
  async function carryOnWithCurrentModel(): Promise<void> {
    const selected = bootstrap.settings.selected_provider_id;
    if (!sessionId || !selected) {
      onOpenSettings("providers");
      return;
    }
    // Only a session that never had a folder takes the selected one. Sent
    // every time, changing the model also moved the session to another folder.
    const folder =
      requestedMode === "coding" && !binding?.workspace_profile_id
        ? bootstrap.settings.selected_workspace_id
        : null;
    try {
      const updated = await backend.updateSession(sessionId, {
        provider_id: selected,
        ...(folder ? { workspace_id: folder } : {}),
      });
      // Another one was opened while it was saved: that one stays on screen.
      if (useSession.getState().sessionId !== sessionId) return;
      setBinding(updated);
      connect(requestedMode, sessionId);
    } catch (cause) {
      toast({
        level: "error",
        title: "Could not change the model",
        message: cause instanceof Error ? cause.message : String(cause),
        action: { label: "Models", run: () => onOpenSettings("providers") },
      });
    }
  }

  /** This address with a page over the task, or with none. What it says of a new
   * task (its project, research) stays: closing the page brings that task back. */
  function withPage(name?: "project" | "view", value = ""): string {
    const query = new URLSearchParams(location.search);
    query.delete("project");
    query.delete("view");
    if (name) query.set(name, value);
    const search = query.toString();
    return `${location.pathname}${search ? `?${search}` : ""}`;
  }

  function goto(route: string): void {
    if (route.startsWith("/settings")) {
      onOpenSettings(route.split("/")[2] || "providers");
      return;
    }
    navigate(route);
    if (compact) setDrawerOpen(false);
  }

  /** New task or session, and /clear: inside this screen's project, if any. */
  function newConversation(): void {
    // The route first: starting the conversation clears the open one's project.
    const route = newConversationRoute(requestedMode);
    startConversation(requestedMode);
    goto(route);
  }

  // /clear in the composer.
  const newConversationRef = useRef(newConversation);
  newConversationRef.current = newConversation;
  useEffect(() => onNewItemRequest(() => newConversationRef.current()), []);

  const sidebar = (
    <ErrorBoundary panel name="The sidebar">
      <SessionSidebar
        onNewConversation={() => newConversation()}
        mode={requestedMode}
        onOpenSession={(id) => goto(`/${requestedMode}/${id}`)}
        activeProjectId={projectViewId}
        onOpenProject={(id) => goto(withPage("project", id))}
        // Both open the drawer over this screen. Audit used to navigate to
        // `/audit`, which matches no workbench route — so opening the activity log
        // from inside a conversation tore the workbench down, dropped the socket,
        // and closing it landed on the workspace chooser instead of the
        // conversation you were reading.
        onOpenSettings={() => onOpenSettings("providers")}
        onOpenAudit={() => onOpenSettings("audit")}
        onOpenExtensions={() => onOpenSettings("connectors")}
        onOpenTaskList={() => goto(withPage("view", "tasks"))}
        taskListActive={taskListOpen}
        settingsActive={settingsSection !== null && settingsSection !== "audit"}
        auditActive={settingsSection === "audit"}
        workspace={workspace ? { id: workspace.id, name: workspace.name } : undefined}
        // The route still names the deleted session, so stay only if something
        // else was deleted.
        onSessionDeleted={(id) => {
          forgetSession(id);
          if (id === requestedSessionId || id === sessionId) newConversation();
        }}
        newSessionShortcut={formatShortcut(shortcuts, "new_session")}
        onClose={closeSidebar}
        closeShortcut={formatShortcut(shortcuts, "toggle_sidebar")}
        runtime={<RuntimeRow bootstrap={bootstrap} onOpenSettings={onOpenSettings} />}
      />
    </ErrorBoundary>
  );

  // Work has no workspace and runs no commands, so it gets no runtime panel. It
  // does keep the artifact panel: that is where its document library lives,
  // and hiding the panel left the library unreachable. Only coding reads the
  // workspace, so only coding offers @file mentions of it.
  const chatOnly = requestedMode === "work";
  // The model a message goes to sits beside Send, as in Claude's composer.
  const modelChip = (
    <ModelStatus
      provider={provider}
      label={providerLabel}
      healthy={connected && provider?.last_health === "healthy"}
      keepLoaded={bootstrap.settings.local_models?.keep_loaded ?? "until_close"}
      useIntegratedGpu={bootstrap.settings.local_models?.use_integrated_gpu ?? true}
      onOpenSettings={() => onOpenSettings("providers")}
    />
  );
  const conversationWorkspaceId = requestedMode === "coding" ? workspace?.id : undefined;
  // How the agent may act, beside the model in a Code session's composer:
  // what happens on Send is decided there.
  const approval =
    mode === "coding" ? (
      <PermissionPicker
        permission={
          (choosing?.sessionId === sessionId ? choosing?.mode : undefined) ??
          binding?.permission?.mode ??
          pendingPermission ??
          workspace?.permission_mode ??
          bootstrap.settings.default_permission_mode
        }
        onChange={(next) => void changePermission(next)}
        disabled={busy}
      />
    ) : undefined;
  // The side panel's share of the work area: about 360px beside a 1280px
  // window's sidebar, and wider in Code, whose six tabs need the room.
  const railSize = requestedMode === "coding" ? 40 : 34;

  const center = projectViewId ? (
    <ProjectView
      projectId={projectViewId}
      mode={requestedMode}
      onClose={() => navigate(withPage())}
    />
  ) : taskListOpen ? (
    <TaskListPage
      mode={requestedMode}
      onOpenSession={(id) => goto(`/${requestedMode}/${id}`)}
      onNewConversation={() => newConversation()}
      onOpenSettings={onOpenSettings}
      onClose={() => navigate(withPage())}
      onDeleted={(ids) => {
        for (const id of ids) forgetSession(id);
        const open = requestedSessionId ?? sessionId;
        if (!open || !ids.includes(open)) return;
        // The task under this page is gone. A new one takes its place, and the
        // page stays: tidying up is not over with the first delete.
        startConversation(requestedMode);
        navigate(`${draftRoute(requestedMode)}?view=tasks`, { replace: true });
      }}
    />
  ) : (
    <Conversation
      workspaceId={conversationWorkspaceId}
      modelChip={modelChip}
      approval={approval}
      onOpenSettings={onOpenSettings}
      workingIn={
        requestedMode === "coding" ? (
          <p className="home-working-in">
            <FolderOpen aria-hidden size={14} />
            {workspace ? (
              <span>
                Working in <strong>{workspace.name}</strong>
                {branch ? ` · ${branch}` : ""}
              </span>
            ) : (
              // Without a folder the server gives Code no file or command
              // tools (ws.py, _build_for_mode), so say what that means.
              <span>
                No folder yet. Code can answer questions, but reads and changes files only in a
                folder you open.
              </span>
            )}
            <button type="button" onClick={() => void openFolder()}>
              {workspace ? "Change folder" : "Open a folder…"}
            </button>
          </p>
        ) : undefined
      }
      aboveComposer={
        <>
          {planWaiting && (
            <PlanApprovalCard
              onApprove={(next) => void approvePlan(next)}
              disabled={approvingPlan || !connected}
            />
          )}
          {withoutTools && (
            <p className="composer-note" role="note">
              <span>{answering?.model} can't use tools, so it can't read files or search.</span>{" "}
              {moveTo ? (
                <button
                  type="button"
                  disabled={busy}
                  title={`Carry on in this ${noun.one} with ${moveTo.model}`}
                  onClick={() => void carryOnWithCurrentModel()}
                >
                  Use {moveTo.model}
                </button>
              ) : (
                <button type="button" onClick={() => onOpenSettings("providers")}>
                  Choose another model
                </button>
              )}
            </p>
          )}
        </>
      }
    />
  );

  const workArea = compact ? (
    <div className="work-area">
      <section className="center-surface">
        <ErrorBoundary panel name={`This ${noun.one}`}>
          {center}
        </ErrorBoundary>
      </section>
      {artifactOpen && (
        <>
          <button
            className="drawer-backdrop artifact-backdrop"
            aria-label="Close the side panel"
            onClick={() => setArtifactOpen(false)}
          />
          {/* The sheet covers the composer at these widths, so it carries its
              own way back and, while a reply runs, its own Stop (B-034). */}
          <div className="artifact-sheet">
            <div className="artifact-sheet-bar">
              <button className="quiet-action" onClick={() => setArtifactOpen(false)}>
                <ArrowLeft aria-hidden size={14} />
                Back to the {noun.one}
              </button>
              {busy && (
                <button className="secondary-action" onClick={stop}>
                  <Square aria-hidden size={12} />
                  Stop
                </button>
              )}
            </div>
            <ErrorBoundary panel name="Task details">
              <ArtifactPanel
                workspace={workspace}
                mode={mode}
                onClose={() => setArtifactOpen(false)}
                onOpenSettings={onOpenSettings}
              />
            </ErrorBoundary>
          </div>
        </>
      )}
    </div>
  ) : (
    // Saved per mode: Code's panel is wider by default, and one shared
    // record handed Work's narrower width to Code, where six tabs need room.
    <PanelGroup
      autoSaveId={`flow:artifact-layout:${requestedMode}`}
      className="work-area"
      direction="horizontal"
    >
      {/* Complements the side panel's `railSize` when it is open. A group's
          sizes must total 100, so alone it takes the whole width. */}
      <Panel
        id="conversation"
        order={1}
        defaultSize={artifactOpen ? 100 - railSize : 100}
        minSize={30}
      >
        <section className="center-surface">
          <ErrorBoundary panel name={`This ${noun.one}`}>
            {center}
          </ErrorBoundary>
        </section>
      </Panel>
      {artifactOpen && (
        <>
          <ResizeHandle />
          <Panel id="artifacts" order={2} defaultSize={railSize} minSize={24} maxSize={60}>
            <ErrorBoundary panel name="Task details">
              <ArtifactPanel workspace={workspace} mode={mode} onOpenSettings={onOpenSettings} />
            </ErrorBoundary>
          </Panel>
        </>
      )}
    </PanelGroup>
  );

  const main = (
    <main className="app-main">
      <TopBar
        workspaces={bootstrap.workspaces}
        workspace={workspace}
        branch={branch}
        onSelectWorkspace={(id) => void selectWorkspace(id)}
        onManageWorkspaces={() => onOpenSettings("workspaces")}
        onManageCommands={() => onOpenSettings("permissions")}
        mode={mode}
        project={contextProject ? { id: contextProject.id, name: contextProject.name } : undefined}
        conversationTitle={sessionId ? (conversationTitle ?? "") : null}
        projectPageOpen={Boolean(projectViewId)}
        onOpenProject={(id) => goto(withPage("project", id))}
        paletteShortcut={formatShortcut(shortcuts, "command_palette")}
        onOpenPalette={() => setPalette(true)}
        onToggleSidebar={toggleSidebarForLayout}
        showSidebarToggle={compact || !sidebarOpen}
        artifactOpen={artifactOpen}
        onToggleArtifact={toggleArtifact}
        taskCenter={<TaskCenter sessions={bootstrap.sessions} />}
        onConversationSettings={sessionId ? () => setConversationSettingsOpen(true) : undefined}
        onOpenCodeMap={openCodeMap}
      />
      {sessionId && conversationSettingsOpen && (
        <ConversationSettingsDialog
          open={conversationSettingsOpen}
          onOpenChange={setConversationSettingsOpen}
          sessionId={sessionId}
        />
      )}

      {/* A new task says this in its own card, under the composer. */}
      {!providerReady && hasLoadedBinding && (
        <ModelSetupCard
          onOpenSettings={(section) => onOpenSettings(section)}
          task={{ noun: noun.one, provider, onUseCurrent: () => void carryOnWithCurrentModel() }}
        />
      )}

      <InterruptedRunBanner />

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
                <ErrorBoundary panel name="Runtime">
                  <RuntimePanel onClose={() => setRuntimeOpen(false)} workspaceId={workspace?.id} />
                </ErrorBoundary>
              </div>
            </>
          )}
        </div>
      ) : (
        <PanelGroup
          autoSaveId="flow:runtime-layout"
          className="workbench-stack"
          direction="vertical"
        >
          {/* Complements the runtime panel's 28; alone, the whole height. */}
          <Panel id="work-area" order={1} defaultSize={runtimeOpen ? 72 : 100} minSize={35}>
            {workArea}
          </Panel>
          {runtimeOpen && (
            <>
              <ResizeHandle axis="horizontal" />
              <Panel id="runtime" order={2} defaultSize={28} minSize={15} maxSize={55}>
                <ErrorBoundary panel name="Runtime">
                  <RuntimePanel onClose={() => setRuntimeOpen(false)} workspaceId={workspace?.id} />
                </ErrorBoundary>
              </Panel>
            </>
          )}
        </PanelGroup>
      )}
    </main>
  );

  return (
    <div className="app-shell">
      {compact ? (
        <>
          {drawerOpen && (
            <>
              <button
                className="drawer-backdrop sidebar-backdrop"
                aria-label="Close sidebar"
                onClick={() => setDrawerOpen(false)}
              />
              {sidebar}
            </>
          )}
          {main}
        </>
      ) : (
        <PanelGroup autoSaveId="flow:primary-layout" className="app-panels" direction="horizontal">
          {sidebarOpen && (
            <>
              <Panel id="sidebar" order={1} defaultSize={19} minSize={14} maxSize={32}>
                {sidebar}
              </Panel>
              <ResizeHandle />
            </>
          )}
          {/* Complements the sidebar's 19; alone, the whole width. */}
          <Panel id="main" order={2} defaultSize={sidebarOpen ? 81 : 100} minSize={50}>
            {main}
          </Panel>
        </PanelGroup>
      )}

      <CommandPalette
        open={palette}
        onOpenChange={setPalette}
        shortcuts={shortcuts}
        workspaces={bootstrap.workspaces}
        // The folder on screen, which only Code has: compared with the default
        // one, choosing a folder from Work, or that default, did nothing.
        selectedWorkspaceId={requestedMode === "coding" ? (workspace?.id ?? null) : null}
        onSelectWorkspace={(id) => void selectWorkspace(id)}
        onNavigate={goto}
        onArtifactTab={setArtifactTab}
        panels={panels}
        onOpenCodeMap={openCodeMap}
        onOpenTaskList={() => goto(withPage("view", "tasks"))}
        currentMode={requestedMode}
        onShowShortcuts={() => setShortcutsOpen(true)}
        onStartConversation={(next) => {
          const route = newConversationRoute(next);
          startConversation(next);
          goto(route);
        }}
        onToggleSidebar={toggleSidebarForLayout}
        onToggleArtifact={toggleArtifact}
        onToggleRuntime={requestedMode === "coding" ? toggleRuntime : undefined}
      />
    </div>
  );
}

async function copyLastResponse(): Promise<void> {
  const timeline = useSession.getState().timeline;
  for (let index = timeline.length - 1; index >= 0; index -= 1) {
    const item = timeline[index];
    if (item.kind === "assistant" && item.text.trim()) {
      try {
        await navigator.clipboard.writeText(item.text);
        toast({ level: "success", title: "Copied the last response", timeoutMs: 2_500 });
      } catch {
        toast({
          level: "warning",
          title: "Could not copy",
          message: "Clipboard access was refused.",
        });
      }
      return;
    }
  }
  toast({ level: "info", title: "Nothing to copy yet", timeoutMs: 2_500 });
}

function inComposer(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && target.closest(".composer") !== null;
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
