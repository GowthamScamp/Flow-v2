import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { lazyWithRetry } from "./app/recovery";
import { ErrorBoundary } from "./app/ErrorBoundary";
import { useLocation, useNavigate } from "./app/navigation";
import { backend } from "./api/client";
import { ApprovalDialog } from "./components/ApprovalDialog";
import { ConfirmProvider } from "./components/ConfirmDialog";
import { TaskCenter } from "./components/TaskCenter";
import { Toasts } from "./components/Toasts";
import { SETTINGS_SECTION_IDS, type Section } from "./components/settingsSections";
import { FridayLogo } from "./components/brand/FridayLogo";
import { modeFromPath } from "./lib/modeMemory";
import { matchesShortcut, modalIsOpen } from "./lib/shortcuts";
import { useApp } from "./store/app";
import { useSession } from "./store/session";
import { useTheme } from "./store/theme";

const CommandPalette = lazyWithRetry(async () => {
  const module = await import("./components/CommandPalette");
  return { default: module.CommandPalette };
});
const ShortcutHelp = lazyWithRetry(async () => {
  const module = await import("./components/ShortcutHelp");
  return { default: module.ShortcutHelp };
});

const ModeHome = lazyWithRetry(async () => {
  const module = await import("./components/ModeHome");
  return { default: module.ModeHome };
});
const Onboarding = lazyWithRetry(async () => {
  const module = await import("./components/Onboarding");
  return { default: module.Onboarding };
});
const SettingsDrawer = lazyWithRetry(async () => {
  const module = await import("./components/SettingsDrawer");
  return { default: module.SettingsDrawer };
});
const Workbench = lazyWithRetry(async () => {
  const module = await import("./components/Workbench");
  return { default: module.Workbench };
});
const WorkflowLanding = lazyWithRetry(async () => {
  const module = await import("./components/WorkflowLanding");
  return { default: module.WorkflowLanding };
});

export default function App() {
  const location = useLocation();
  const navigate = useNavigate();
  const initialize = useApp((state) => state.initialize);
  const refresh = useApp((state) => state.refresh);
  const bootstrap = useApp((state) => state.bootstrap);
  const loading = useApp((state) => state.loading);
  const error = useApp((state) => state.error);
  const initTheme = useTheme((state) => state.init);
  const adoptTheme = useTheme((state) => state.adopt);

  const bootstrapRef = useRef(bootstrap);
  bootstrapRef.current = bootstrap;
  const shortcutsOpen = useApp((state) => state.shortcutsOpen);
  const setShortcutsOpen = useApp((state) => state.setShortcutsOpen);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const routeMode = modeFromPath(location.pathname);
  const workbenchRoute = /^\/(coding|research|chat)\/[^/]+$/.test(location.pathname);

  // App-wide keys. Inside a conversation the workbench owns Ctrl+K and Ctrl+N
  // (it knows the conversation); everywhere else they are handled here, so the
  // palette and "new conversation" work on the landing and mode homes too.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing) return;
      const snapshot = bootstrapRef.current;
      if (!snapshot || snapshot.onboarding_required) return;
      if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key === "/") {
        event.preventDefault();
        setShortcutsOpen(!useApp.getState().shortcutsOpen);
        return;
      }
      if (workbenchRoute || modalIsOpen()) return;
      const shortcuts = snapshot.settings.keyboard_shortcuts;
      if (matchesShortcut(event, shortcuts, "command_palette")) {
        event.preventDefault();
        setPaletteOpen(true);
      } else if (matchesShortcut(event, shortcuts, "new_session")) {
        event.preventDefault();
        const mode = routeMode ?? "chat";
        useSession.getState().startConversation(mode);
        navigate(`/${mode}/new`);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate, routeMode, setShortcutsOpen, workbenchRoute]);

  useEffect(() => initTheme(), [initTheme]);
  useEffect(() => {
    void initialize();
  }, [initialize]);
  useEffect(() => {
    const snapshot = bootstrapRef.current;
    if (!snapshot) return;
    const appearance = snapshot.settings.appearance;
    adoptTheme(appearance);
    document.documentElement.style.fontSize = `${Math.round(appearance.font_scale * 100)}%`;
    document.documentElement.classList.toggle("reduced-motion", appearance.reduced_motion);
    // The shell creates its window and splash before this renderer exists, so
    // it cannot ask what colour to paint. Reporting the resolved ground lets
    // the *next* launch open in the theme actually in use instead of a
    // hardcoded dark -- which a light-theme user saw as a dark flash.
    window.openFridayDesktop?.reportGround?.(
      getComputedStyle(document.documentElement).getPropertyValue("--ground").trim(),
    );
  }, [bootstrap?.settings.updated_at, adoptTheme]);
  useEffect(() => {
    if (bootstrapRef.current && !loading && !error) {
      window.openFridayDesktop?.rendererReady?.();
    }
  }, [bootstrap?.settings.updated_at, error, loading]);

  const legacySection = useMemo(() => {
    if (!location.pathname.startsWith("/settings")) return null;
    const requested = location.pathname.split("/")[2] as Section | undefined;
    return requested && SETTINGS_SECTION_IDS.has(requested) ? requested : "providers";
  }, [location.pathname]);

  useEffect(() => {
    if (!legacySection) return;
    navigate(`/?settings=${legacySection}`, { replace: true });
  }, [legacySection, navigate]);

  if (loading) {
    return (
      <AppStatus
        busy
        title="Starting open Friday"
        detail="Loading secure local settings and provider health…"
      />
    );
  }
  if (error || !bootstrap) {
    return (
      <AppStatus
        title="The local agent is unavailable"
        detail={error ?? "Bootstrap did not return data."}
        action={
          <button className="primary-action" onClick={() => void initialize()}>
            Retry connection
          </button>
        }
      />
    );
  }
  if (bootstrap.onboarding_required) {
    return (
      <Suspense fallback={<RouteFallback />}>
        <Onboarding bootstrap={bootstrap} onComplete={refresh} />
      </Suspense>
    );
  }

  const params = new URLSearchParams(location.search);
  const requestedSection = params.get("settings") as Section | null;
  const auditRoute = location.pathname === "/audit";
  const section = auditRoute
    ? "audit"
    : requestedSection && SETTINGS_SECTION_IDS.has(requestedSection)
      ? requestedSection
      : "providers";
  const settingsOpen = auditRoute || requestedSection !== null;

  function openSettings(nextSection = "providers") {
    const next = new URLSearchParams(location.search);
    next.set("settings", nextSection);
    navigate(`${location.pathname}?${next.toString()}`);
  }

  /**
   * Keep the URL naming the section on screen.
   *
   * `replace`, not `push`: clicking through the settings nav should not build
   * a back-button history of every panel you glanced at. The audit route is
   * left alone -- it is a route, not a query parameter.
   */
  function syncSettingsSection(nextSection: Section) {
    if (auditRoute) return;
    const next = new URLSearchParams(location.search);
    next.set("settings", nextSection);
    navigate(`${location.pathname}?${next.toString()}`, { replace: true });
  }

  function closeSettings() {
    if (auditRoute) {
      navigate("/");
      return;
    }
    const next = new URLSearchParams(location.search);
    next.delete("settings");
    const suffix = next.toString();
    navigate(`${location.pathname}${suffix ? `?${suffix}` : ""}`, { replace: true });
  }

  const codingMatch = /^\/coding\/([^/]+)$/.exec(location.pathname);
  const researchMatch = /^\/research\/([^/]+)$/.exec(location.pathname);
  const chatMatch = /^\/chat\/([^/]+)$/.exec(location.pathname);
  let screen: React.ReactNode;
  if (codingMatch) {
    screen = (
      <Workbench
        bootstrap={bootstrap}
        mode="coding"
        requestedSessionId={codingMatch[1] === "new" ? null : codingMatch[1]}
        draft={codingMatch[1] === "new"}
        onOpenSettings={openSettings}
        settingsSection={settingsOpen ? section : null}
        onBack={() => navigate("/coding")}
      />
    );
  } else if (researchMatch) {
    screen = (
      <Workbench
        bootstrap={bootstrap}
        mode="research"
        requestedSessionId={researchMatch[1] === "new" ? null : researchMatch[1]}
        draft={researchMatch[1] === "new"}
        onOpenSettings={openSettings}
        settingsSection={settingsOpen ? section : null}
        onBack={() => navigate("/research")}
      />
    );
  } else if (chatMatch) {
    screen = (
      <Workbench
        bootstrap={bootstrap}
        mode="chat"
        requestedSessionId={chatMatch[1] === "new" ? null : chatMatch[1]}
        draft={chatMatch[1] === "new"}
        onOpenSettings={openSettings}
        settingsSection={settingsOpen ? section : null}
        onBack={() => navigate("/chat")}
      />
    );
  } else if (location.pathname === "/coding") {
    screen = <ModeHome bootstrap={bootstrap} mode="coding" onOpenSettings={openSettings} />;
  } else if (location.pathname === "/research") {
    screen = <ModeHome bootstrap={bootstrap} mode="research" onOpenSettings={openSettings} />;
  } else if (location.pathname === "/chat") {
    screen = <ModeHome bootstrap={bootstrap} mode="chat" onOpenSettings={openSettings} />;
  } else {
    screen = <WorkflowLanding bootstrap={bootstrap} onOpenSettings={openSettings} />;
  }

  return (
    <ConfirmProvider>
      <ErrorBoundary panel name="Workspace" key={location.pathname.split("/")[1]}>
        <Suspense fallback={<RouteFallback />}>{screen}</Suspense>
      </ErrorBoundary>
      {settingsOpen && (
        <ErrorBoundary panel name="Settings">
          <Suspense fallback={null}>
            <SettingsDrawer
              bootstrap={bootstrap}
              open
              section={section}
              onClose={closeSettings}
              onSectionChange={syncSettingsSection}
            />
          </Suspense>
        </ErrorBoundary>
      )}
      {/* A conversation mounts its own, in its top bar: this corner is where
          the composer's Send button sits. */}
      {!(codingMatch || researchMatch || chatMatch) && <TaskCenter sessions={bootstrap.sessions} />}
      {!workbenchRoute && paletteOpen && (
        <Suspense fallback={null}>
          <CommandPalette
            open
            onOpenChange={setPaletteOpen}
            shortcuts={bootstrap.settings.keyboard_shortcuts}
            workspaces={bootstrap.workspaces}
            selectedWorkspaceId={bootstrap.settings.selected_workspace_id}
            onSelectWorkspace={(id) => {
              void backend
                .saveSettings({ ...bootstrap.settings, selected_workspace_id: id })
                .then(refresh)
                .catch(() => openSettings("workspaces"));
            }}
            onNavigate={(route) => {
              if (route.startsWith("/settings")) openSettings(route.split("/")[2] || "providers");
              else navigate(route);
            }}
            onStartConversation={(mode) => {
              useSession.getState().startConversation(mode);
              navigate(`/${mode}/new`);
            }}
            currentMode={routeMode ?? "chat"}
            onShowShortcuts={() => setShortcutsOpen(true)}
          />
        </Suspense>
      )}
      {shortcutsOpen && (
        <Suspense fallback={null}>
          <ShortcutHelp
            open
            onOpenChange={setShortcutsOpen}
            shortcuts={bootstrap.settings.keyboard_shortcuts}
          />
        </Suspense>
      )}
      <ApprovalDialog />
      {/* Above the route switch, not inside the workbench: a notification
          raised from the hub, Onboarding, or Settings had no surface before
          and was dropped silently. */}
      <Toasts />
    </ConfirmProvider>
  );
}

function RouteFallback() {
  return (
    <AppStatus
      busy
      title="Loading workspace"
      detail="Preparing the selected open Friday surface…"
    />
  );
}

function AppStatus({
  title,
  detail,
  action,
  busy = false,
}: {
  title: string;
  detail: string;
  action?: React.ReactNode;
  /** Show that work is still in progress, rather than looking hung. */
  busy?: boolean;
}) {
  return (
    // `alert` when this is the terminal failure screen: "The local agent is
    // unavailable" is not a status update a reader should hear only if they
    // happen to navigate to it.
    <main
      className={`app-status ${busy ? "" : "app-status-fatal"}`.trim()}
      role={busy ? "status" : "alert"}
      aria-busy={busy}
    >
      <div className="status-mark">
        <FridayLogo size={24} />
      </div>
      <h1>{title}</h1>
      <p>{detail}</p>
      {busy && (
        <div className="status-progress" aria-hidden>
          <span />
        </div>
      )}
      {action}
    </main>
  );
}
