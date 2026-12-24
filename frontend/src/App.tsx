import { Suspense, useEffect, useMemo, useRef } from "react";
import { lazyWithRetry } from "./app/recovery";
import { ErrorBoundary } from "./app/ErrorBoundary";
import { useLocation, useNavigate } from "./app/navigation";
import { ApprovalDialog } from "./components/ApprovalDialog";
import { ConfirmProvider } from "./components/ConfirmDialog";
import { Toasts } from "./components/Toasts";
import { SETTINGS_SECTION_IDS, type Section } from "./components/settingsSections";
import { FlowLogo } from "./components/brand/FlowLogo";
import { modeShortcutTarget } from "./components/ModeSwitcher";
import {
  flushScroll,
  homeRedirect,
  legacyModeRedirect,
  modeRoute,
  type AppMode,
} from "./lib/modeMemory";
import { modalIsOpen } from "./lib/shortcuts";
import { useSavedFiles } from "./hooks/useSavedFiles";
import { useApp } from "./store/app";
import { useTheme } from "./store/theme";

const ShortcutHelp = lazyWithRetry(async () => {
  const module = await import("./components/ShortcutHelp");
  return { default: module.ShortcutHelp };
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
  // Every screen is a task. A 2.x route (`/chat/…`, `/research/…`) goes where
  // it lives now; a route with no task in it (`/`, `/work`, `/coding`, where
  // the opening page and the mode homes were) opens a new one.
  const redirectTarget =
    legacyModeRedirect(location.pathname, location.search) ??
    homeRedirect(location.pathname, location.search);

  useEffect(() => {
    if (redirectTarget) navigate(redirectTarget, { replace: true });
  }, [redirectTarget, navigate]);

  // App-wide keys. The workbench owns Ctrl+K and Ctrl+N (it knows the task on
  // screen). Ctrl+1 and Ctrl+2 switch mode on every screen, so they live here
  // and nowhere else.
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
      const target = modeShortcutTarget(event);
      if (target && !modalIsOpen()) {
        event.preventDefault();
        flushScroll();
        navigate(modeRoute(target));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate, setShortcutsOpen]);

  useSavedFiles();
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
    window.flowDesktop?.reportGround?.(
      getComputedStyle(document.documentElement).getPropertyValue("--ground").trim(),
    );
  }, [bootstrap?.settings.updated_at, adoptTheme]);
  useEffect(() => {
    if (bootstrapRef.current && !loading && !error) {
      window.flowDesktop?.rendererReady?.();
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
        title="Starting Flow"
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
  const section =
    requestedSection && SETTINGS_SECTION_IDS.has(requestedSection) ? requestedSection : "providers";
  const settingsOpen = requestedSection !== null;

  function openSettings(nextSection = "providers") {
    const next = new URLSearchParams(location.search);
    next.set("settings", nextSection);
    navigate(`${location.pathname}?${next.toString()}`);
  }

  /**
   * Keep the URL naming the section on screen.
   *
   * `replace`, not `push`: clicking through the settings nav should not build
   * a back-button history of every panel you glanced at.
   */
  function syncSettingsSection(nextSection: Section) {
    const next = new URLSearchParams(location.search);
    next.set("settings", nextSection);
    navigate(`${location.pathname}?${next.toString()}`, { replace: true });
  }

  function closeSettings() {
    const next = new URLSearchParams(location.search);
    next.delete("settings");
    const suffix = next.toString();
    navigate(`${location.pathname}${suffix ? `?${suffix}` : ""}`, { replace: true });
  }

  const conversationMatch = /^\/(coding|work)\/([^/]+)$/.exec(location.pathname);
  let screen: React.ReactNode = null;
  // Anything else is redirected by the effect above, after this render; drawing
  // a screen for that one frame would flash the wrong one.
  if (!redirectTarget && conversationMatch) {
    const mode = conversationMatch[1] as AppMode;
    const id = conversationMatch[2];
    screen = (
      <Workbench
        bootstrap={bootstrap}
        mode={mode}
        requestedSessionId={id === "new" ? null : id}
        draft={id === "new"}
        onOpenSettings={openSettings}
        settingsSection={settingsOpen ? section : null}
      />
    );
  } else if (!redirectTarget) {
    // A route that is neither a task nor a redirect (a typo, an old bookmark).
    screen = (
      <AppStatus
        title="Nothing here"
        detail="This address does not open a task."
        action={
          <button className="primary-action" onClick={() => navigate("/work/new")}>
            Start a new task
          </button>
        }
      />
    );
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
  return <AppStatus busy title="Loading workspace" detail="Preparing the selected Flow surface…" />;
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
        <FlowLogo size={24} />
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
