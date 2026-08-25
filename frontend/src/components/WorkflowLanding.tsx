import {
  ArrowRight,
  Braces,
  FlaskConical,
  History,
  MessageCircle,
  Settings,
  ShieldCheck,
} from "lucide-react";
import { useEffect } from "react";
import { useNavigate } from "../app/navigation";
import type { Bootstrap, SessionSummary } from "../api/types";
import { FridayLogo } from "./brand/FridayLogo";
import { SessionEntry } from "./SessionEntry";
import { ThemeToggle } from "./ThemeToggle";
import { useApp } from "../store/app";
import { researchCapability } from "../lib/researchCapability";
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
    (item) => item.id === bootstrap.settings.selected_provider_id
  );
  const providerReady = Boolean(
    provider?.enabled &&
      provider.last_health === "healthy" &&
      provider.model.trim() &&
      (provider.kind !== "openrouter" || provider.api_key_configured)
  );
  const recent = bootstrap.sessions.slice(0, 5);
  const counts = {
    coding: bootstrap.sessions.filter((item) => item.mode === "coding").length,
    research: bootstrap.sessions.filter((item) => item.mode === "research").length,
    chat: bootstrap.sessions.filter((item) => item.mode === "chat").length,
  };

  return (
    <main className="workflow-landing">
      <header className="hub-topbar">
        <span className="hub-brand">
          <FridayLogo size={22} />
          open Friday
        </span>
        <div>
          <span className={`hub-health ${providerReady ? "ready" : ""}`}>
            <i />
            {providerReady
              ? `${provider?.name} · ${provider?.model}`
              : "Model not connected"}
          </span>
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

      <section className="workflow-hero">
        <p className="eyebrow">Choose a workspace</p>
        <h1>What would you like to work on?</h1>
        <p>
          Start with a focused coding or research workspace. Your conversations,
          projects, reports, and active tasks remain available in both.
        </p>
      </section>

      <section className="workflow-grid" aria-label="open Friday workspaces">
        <WorkflowCard
          icon={<MessageCircle aria-hidden size={22} />}
          title="Chat"
          description="Think out loud, draft, and explore ideas."
          detail={`${counts.chat} saved conversation${counts.chat === 1 ? "" : "s"}`}
          onOpen={() => navigate("/chat")}
        />
        <WorkflowCard
          icon={<Braces aria-hidden size={22} />}
          title="Coding Assistant"
          description="Explore, edit, run, and verify projects."
          detail={`${counts.coding} saved conversation${counts.coding === 1 ? "" : "s"}`}
          onOpen={() => navigate("/coding")}
        />
        <WorkflowCard
          icon={<FlaskConical aria-hidden size={22} />}
          title="Research Assistant"
          description="Investigate questions, evaluate sources, and create reports."
          detail={`${counts.research} saved conversation${counts.research === 1 ? "" : "s"}`}
          onOpen={() => navigate("/research")}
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
              <span>Choose a workspace above to start your first task.</span>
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
              <dd>{bootstrap.memory.enabled ? (bootstrap.memory.healthy ? "Ready" : "Degraded") : "Off"}</dd>
            </div>
          </dl>
        </aside>
      </section>
    </main>
  );
}

function WorkflowCard({
  icon,
  title,
  description,
  detail,
  onOpen,
}: {
  icon: React.ReactNode;
  title: string;
  description: string;
  detail: string;
  onOpen: () => void;
}) {
  return (
    <button className="workflow-card" onClick={onOpen}>
      <span className="workflow-icon">{icon}</span>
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
  const mode =
    session.mode === "research" ? "research" : session.mode === "chat" ? "chat" : "coding";
  const label = mode === "research" ? "Research" : mode === "chat" ? "Chat" : "Coding";
  return (
    <SessionEntry
      session={session}
      leading={
        <span className={`recent-mode ${mode}`}>
          {mode === "research" ? (
            <FlaskConical aria-hidden size={13} />
          ) : mode === "chat" ? (
            <MessageCircle aria-hidden size={13} />
          ) : (
            <Braces aria-hidden size={13} />
          )}
        </span>
      }
      subtitle={`${label} · ${session.message_count} messages`}
      onOpen={() => navigate(`/${mode}/${session.id}`)}
      onChanged={onChanged}
    />
  );
}
