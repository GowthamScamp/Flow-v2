import {
  ArrowRight,
  Braces,
  Briefcase,
  FlaskConical,
  History,
  Settings,
  ShieldCheck,
} from "lucide-react";
import { useEffect, useState } from "react";
import { backend } from "../api/client";
import { useNavigate } from "../app/navigation";
import type { Bootstrap, SessionSummary } from "../api/types";
import { FlowLogo } from "./brand/FlowLogo";
import { ModeSwitcher } from "./ModeSwitcher";
import { modeBadgeClass } from "./ProjectList";
import { SessionEntry } from "./SessionEntry";
import { ThemeToggle } from "./ThemeToggle";
import { useApp } from "../store/app";
import { appModeOf, draftRoute, sessionRoute } from "../lib/modeMemory";
import { researchCapability } from "../lib/researchCapability";
import { formatRelative, plural } from "../lib/time";
import { Tip } from "./Tip";

export function WorkflowLanding({
  bootstrap,
  onOpenSettings,
}: {
  bootstrap: Bootstrap;
  onOpenSettings: (section?: string) => void;
}) {
  const navigate = useNavigate();
  const refresh = useApp((state) => state.refresh);
  useEffect(() => {
    void refresh();
  }, [refresh]);
  const provider = bootstrap.providers.find(
    (item) => item.id === bootstrap.settings.selected_provider_id,
  );
  const configured = Boolean(
    provider?.enabled &&
    provider.model.trim() &&
    (provider.kind !== "openrouter" || provider.api_key_configured),
  );
  const providerReady = configured && provider?.last_health === "healthy";
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState("");

  // last_health is written only by an explicit test, so it is a record of the
  // last check rather than of the present. Three states, said plainly: an
  // unverified profile is not a broken one, and the old two-state pill reported
  // both as "Model not connected". Re-testing stays a click, never automatic --
  // a test streams a real reply, which costs a cloud key and a local model's RAM.
  const health: "ready" | "failed" | "unverified" | "unconfigured" = !configured
    ? "unconfigured"
    : provider?.last_health === "healthy"
      ? "ready"
      : provider?.last_health === "unhealthy"
        ? "failed"
        : "unverified";
  const healthLabel = {
    ready: `${provider?.name} · ${provider?.model}`,
    failed: "Connection failed - retest",
    unverified: `${provider?.name ?? "Model"} - not verified yet`,
    unconfigured: "No model connected",
  }[health];

  async function runTest() {
    if (!provider || testing) return;
    setTesting(true);
    setTestResult("Testing...");
    try {
      const result = await backend.testProvider(provider.id);
      setTestResult(result.message);
    } catch (error) {
      setTestResult(error instanceof Error ? error.message : String(error));
    } finally {
      setTesting(false);
      try {
        await refresh();
      } catch {
        /* the message above is what the user asked for; a stale list can wait */
      }
    }
  }
  const recent = bootstrap.sessions.slice(0, 5);
  const counts = {
    coding: bootstrap.sessions.filter((item) => appModeOf(item.mode) === "coding").length,
    // A 2.x chat or research conversation is one of Work's tasks.
    work: bootstrap.sessions.filter((item) => appModeOf(item.mode) === "work").length,
    research: bootstrap.sessions.filter((item) => item.mode === "research").length,
  };

  return (
    <main className="workflow-landing">
      <header className="hub-topbar">
        <span className="hub-brand">
          <FlowLogo size={22} />
          Flow
        </span>
        <ModeSwitcher current={null} />
        <div>
          {health === "unconfigured" ? (
            <span className="hub-health">
              <i />
              {healthLabel}
            </span>
          ) : (
            <Tip label={testing ? "Testing connection" : "Test this connection"}>
              <button
                type="button"
                className={`hub-health hub-health-action ${health}`}
                onClick={() => void runTest()}
                disabled={testing}
                aria-label={`${healthLabel}. Test this connection.`}
              >
                <i />
                {testing ? "Testing..." : healthLabel}
              </button>
            </Tip>
          )}
          <ThemeToggle compact />
          <Tip label="Settings">
            <button
              className="icon-button"
              onClick={() => onOpenSettings("providers")}
              aria-label="Open Settings"
            >
              <Settings aria-hidden size={17} />
            </button>
          </Tip>
        </div>
      </header>

      {testResult && (
        <p className="hub-test-result" role="status">
          {testResult}
        </p>
      )}

      <section className="workflow-hero">
        <p className="eyebrow">Choose a mode</p>
        <h1>What would you like to work on?</h1>
        <p>
          Work or Code — each mode keeps its own conversations, and research happens inside Work.
          Your projects, reports, and active tasks stay available in both.
        </p>
      </section>

      <section className="workflow-grid" aria-label="Modes">
        <WorkflowCard
          mode="work"
          icon={<Briefcase aria-hidden size={22} />}
          title="Work"
          description="Think out loud, draft, and get tasks done."
          detail={plural(counts.work, "saved task")}
          onOpen={() => navigate("/work")}
        />
        <WorkflowCard
          mode="code"
          icon={<Braces aria-hidden size={22} />}
          title="Coding Assistant"
          description="Explore, edit, run, and verify projects."
          detail={plural(counts.coding, "saved session")}
          onOpen={() => navigate("/coding")}
        />
        {/* Not a third mode: a Work task that searches, reads and cites. */}
        <WorkflowCard
          mode="research"
          icon={<FlaskConical aria-hidden size={22} />}
          title="Research a topic"
          description="A Work task that investigates sources and writes a cited answer or report."
          detail={plural(counts.research, "research task")}
          onOpen={() => navigate(draftRoute("research"))}
        />
      </section>

      <section className="hub-secondary">
        <div className="recent-work">
          <header>
            <span>
              <History aria-hidden size={16} />
              Recent work
            </span>
            <button onClick={() => onOpenSettings("audit")}>
              <ShieldCheck aria-hidden size={14} />
              Activity
            </button>
          </header>
          {recent.length ? (
            <div className="recent-list">
              {recent.map((session) => (
                <RecentSession key={session.id} session={session} onChanged={refresh} />
              ))}
            </div>
          ) : (
            <div className="hub-empty">
              <strong>No conversations yet</strong>
              <span>Choose a mode above to start your first conversation.</span>
            </div>
          )}
        </div>
        <aside className="runtime-summary">
          <p className="eyebrow">Runtime</p>
          <dl>
            <div>
              <dt>Model</dt>
              <dd>{providerReady ? "Ready" : "Configure in Settings"}</dd>
            </div>
            <div>
              <dt>Projects</dt>
              <dd>{bootstrap.workspaces.length}</dd>
            </div>
            <div>
              <dt>Research search</dt>
              <dd>{researchCapability(bootstrap.settings).title}</dd>
            </div>
            <div>
              <dt>Vector memory</dt>
              <dd>
                {bootstrap.memory.enabled
                  ? bootstrap.memory.healthy
                    ? "Ready"
                    : "Degraded"
                  : "Off"}
              </dd>
            </div>
          </dl>
        </aside>
      </section>
    </main>
  );
}

function WorkflowCard({
  mode,
  icon,
  title,
  description,
  detail,
  onOpen,
}: {
  /** The mode's own colour on its icon, as on its badges. */
  mode: "work" | "research" | "code";
  icon: React.ReactNode;
  title: string;
  description: string;
  detail: string;
  onOpen: () => void;
}) {
  return (
    <button className="workflow-card" onClick={onOpen}>
      <span className={`workflow-icon ${mode}`}>{icon}</span>
      <span>
        <strong>{title}</strong>
        <small>{description}</small>
      </span>
      <span className="workflow-card-foot">
        <small>{detail}</small>
        <span>
          Open
          <ArrowRight aria-hidden size={15} />
        </span>
      </span>
    </button>
  );
}

function RecentSession({
  session,
  onChanged,
}: {
  session: SessionSummary;
  onChanged: () => void | Promise<void>;
}) {
  const navigate = useNavigate();
  const kind = modeBadgeClass(session.mode);
  const label = kind === "research" ? "Research" : kind === "work" ? "Work" : "Coding";
  return (
    <SessionEntry
      session={session}
      leading={
        <span className={`recent-mode ${kind}`}>
          {kind === "research" ? (
            <FlaskConical aria-hidden size={13} />
          ) : kind === "work" ? (
            <Briefcase aria-hidden size={13} />
          ) : (
            <Braces aria-hidden size={13} />
          )}
        </span>
      }
      subtitle={`${label} · ${plural(session.message_count, "message")} · ${formatRelative(session.updated_at)}`}
      onOpen={() => navigate(sessionRoute(session.mode, session.id))}
      onChanged={onChanged}
    />
  );
}
