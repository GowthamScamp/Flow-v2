import {
  ArrowLeft,
  ArrowRight,
  Braces,
  FolderOpen,
  FlaskConical,
  MessageCircle,
  Plus,
  Search,
  Settings,
  Trash2,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "../app/navigation";
import { backend } from "../api/client";
import type { Bootstrap } from "../api/types";
import { useApp } from "../store/app";
import { researchCapability } from "../lib/researchCapability";
import { Tip } from "./Tip";
import { useComposer } from "../store/composer";
import { FridayLogo } from "./brand/FridayLogo";
import { SessionEntry } from "./SessionEntry";
import { useSessionActions } from "./useSessionActions";

type WorkspaceMode = "coding" | "research" | "chat";

const SUGGESTIONS: Record<WorkspaceMode, { title: string; prompt: string }[]> = {
  chat: [
    {
      title: "Think something through",
      prompt: "Help me think through this decision, laying out the options and tradeoffs.",
    },
    {
      title: "Explain a concept",
      prompt: "Explain this concept clearly, starting from the fundamentals.",
    },
    { title: "Draft some writing", prompt: "Help me draft and refine a piece of writing." },
    {
      title: "Brainstorm ideas",
      prompt: "Brainstorm ideas with me and help me pick the strongest ones.",
    },
  ],
  coding: [
    {
      title: "Understand a repository",
      prompt: "Explain how this project is structured and identify its main entry points.",
    },
    {
      title: "Fix failing tests",
      prompt:
        "Run the relevant tests, diagnose the failures, implement a focused fix, and verify it.",
    },
    {
      title: "Review changes",
      prompt: "Review the current changes for bugs, security issues, and missing tests.",
    },
    {
      title: "Implement a feature",
      prompt: "Help me plan and implement a production-quality feature in this project.",
    },
  ],
  research: [
    {
      title: "Investigate a topic",
      prompt:
        "Research this topic from first principles and clearly separate verified evidence from model knowledge.",
    },
    {
      title: "Compare approaches",
      prompt:
        "Compare the leading approaches, their tradeoffs, and the strength of available evidence.",
    },
    {
      title: "Validate a claim",
      prompt:
        "Assess this claim, identify what evidence would verify it, and report any uncertainty.",
    },
    {
      title: "Create a report",
      prompt: "Create a structured research plan and an editable report for this question.",
    },
  ],
};

export function ModeHome({
  bootstrap,
  mode,
  onOpenSettings,
}: {
  bootstrap: Bootstrap;
  mode: WorkspaceMode;
  onOpenSettings: (section?: string) => void;
}) {
  const navigate = useNavigate();
  const refresh = useApp((state) => state.refresh);
  const setDraft = useComposer((state) => state.setDraft);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [deleting, setDeleting] = useState(false);
  const { removeMany, error: bulkError } = useSessionActions(refresh);
  useEffect(() => {
    void refresh();
  }, [refresh]);
  const sessions = useMemo(
    () =>
      bootstrap.sessions.filter(
        (item) =>
          item.mode === mode &&
          (!query.trim() || item.title.toLowerCase().includes(query.trim().toLowerCase())),
      ),
    [bootstrap.sessions, mode, query],
  );
  const research = mode === "research";
  const searchState = researchCapability(bootstrap.settings);
  const chat = mode === "chat";
  const provider = bootstrap.providers.find(
    (item) => item.id === bootstrap.settings.selected_provider_id,
  );

  // Everything the user can act on is the selection intersected with what the
  // filter currently shows. `selected` deliberately keeps ids the filter hides
  // -- clearing the query brings them back -- but counting or deleting them
  // would promise one thing and do another.
  const visibleSelected = useMemo(
    () => sessions.filter((item) => selected.has(item.id)),
    [sessions, selected],
  );
  const allSelected = sessions.length > 0 && visibleSelected.length === sessions.length;

  function toggleSelected(id: string) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  /** Deselect the filtered rows, leaving selections outside the filter alone. */
  function clearVisible() {
    setSelected((current) => {
      const next = new Set(current);
      for (const item of sessions) next.delete(item.id);
      return next;
    });
  }

  /** Select or clear the filtered rows, leaving selections outside it alone. */
  function toggleAllVisible() {
    setSelected((current) => {
      const next = new Set(current);
      for (const item of sessions) {
        if (allSelected) next.delete(item.id);
        else next.add(item.id);
      }
      return next;
    });
  }

  async function deleteSelected() {
    const chosen = visibleSelected;
    if (!chosen.length) return;
    setDeleting(true);
    try {
      const removed = await removeMany(chosen);
      if (!removed) return;
      // On a clean run, drop what went. On a partial failure keep the batch
      // selected so a retry needs no reselecting -- `removeMany` has already
      // refreshed, so the rows that did go are gone from `sessions` and the
      // count derived from it corrects itself. Always a new Set: handing React
      // the same reference back is a no-op, which is why the old code's
      // partial-failure branch never re-rendered at all.
      setSelected((current) => {
        const next = new Set(current);
        if (removed === chosen.length) {
          for (const item of chosen) next.delete(item.id);
        }
        return next;
      });
    } finally {
      setDeleting(false);
    }
  }

  function start(prompt?: string) {
    if (prompt) {
      setDraft(prompt);
    }
    navigate(`/${mode}/new`);
  }

  async function openProject() {
    const path = await window.openFridayDesktop?.selectWorkspace?.();
    if (!path) {
      onOpenSettings("workspaces");
      return;
    }
    try {
      const name =
        path
          .replace(/[\\/]+$/, "")
          .split(/[\\/]/)
          .pop() || "Project";
      const workspace = await backend.createWorkspace({
        name,
        path,
        permission_mode: "supervised",
        execution_profile: "no_exec",
        trusted: false,
        research_enabled: false,
      });
      await backend.saveSettings({
        ...bootstrap.settings,
        selected_workspace_id: workspace.id,
      });
      await refresh();
      start();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    }
  }

  return (
    <main className="mode-home">
      <header className="hub-topbar">
        <button className="back-workspaces" onClick={() => navigate("/")}>
          <ArrowLeft aria-hidden size={15} />
          Workspaces
        </button>
        <span className="hub-brand">
          <FridayLogo size={20} />
          open Friday
        </span>
        <Tip label="Settings">
          <button
            className="icon-button"
            onClick={() => onOpenSettings("providers")}
            aria-label="Open Settings"
          >
            <Settings aria-hidden size={17} />
          </button>
        </Tip>
      </header>

      <section className="mode-hero">
        <span className={`mode-hero-icon ${research ? "research" : chat ? "chat" : ""}`}>
          {research ? (
            <FlaskConical aria-hidden size={24} />
          ) : chat ? (
            <MessageCircle aria-hidden size={24} />
          ) : (
            <Braces aria-hidden size={24} />
          )}
        </span>
        <div>
          <p className="eyebrow">
            {research ? "Research workspace" : chat ? "Chat workspace" : "Coding workspace"}
          </p>
          <h1>{research ? "Research Assistant" : chat ? "Chat Assistant" : "Coding Assistant"}</h1>
          <p>
            {research
              ? "Investigate questions, evaluate evidence, and build structured reports."
              : chat
                ? "Think out loud, draft, and explore ideas — no workspace or tools required."
                : "Understand repositories, make focused changes, and verify the result."}
          </p>
        </div>
        <div className="mode-health">
          <i className={provider?.last_health === "healthy" ? "ready" : ""} />
          {provider
            ? `${provider.name} · ${provider.model || "model not selected"}`
            : "No model connected"}
        </div>
      </section>

      <section className="mode-primary-actions">
        <button className="new-task-card" onClick={() => start()}>
          <Plus aria-hidden size={20} />
          <span>
            <strong>New {research ? "research" : chat ? "chat" : "coding"} task</strong>
            <small>Start with a fresh, focused conversation.</small>
          </span>
          <ArrowRight aria-hidden size={17} />
        </button>
        {!research && !chat && (
          <button className="open-project-card" onClick={() => void openProject()}>
            <FolderOpen aria-hidden size={20} />
            <span>
              <strong>Open project folder</strong>
              <small>
                {bootstrap.workspaces.length
                  ? `${bootstrap.workspaces.length} project${bootstrap.workspaces.length === 1 ? "" : "s"} available`
                  : "Select a local project for file and terminal tools"}
              </small>
            </span>
            <ArrowRight aria-hidden size={17} />
          </button>
        )}
        {research && (
          <div className={`research-capability ${searchState.tone}`}>
            <FlaskConical aria-hidden size={18} />
            <span>
              <strong>{searchState.title}</strong>
              <small>{searchState.detail}</small>
            </span>
            <button onClick={() => onOpenSettings("research")}>Configure</button>
          </div>
        )}
      </section>

      <section className="mode-content-grid">
        <div className="mode-recents">
          <header>
            <h2>Recent conversations</h2>
            {sessions.length > 0 && (
              <label className="select-all">
                <input
                  type="checkbox"
                  checked={allSelected}
                  ref={(node) => {
                    // Some but not all: neither checked nor unchecked describes
                    // it, and clicking must extend the selection rather than
                    // silently drop what is already picked.
                    if (node) {
                      node.indeterminate = visibleSelected.length > 0 && !allSelected;
                    }
                  }}
                  onChange={toggleAllVisible}
                  aria-label="Select all conversations"
                />
                Select all
              </label>
            )}
            <label className="mode-search">
              <Search aria-hidden size={14} />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search"
                aria-label="Search recent conversations"
              />
            </label>
          </header>
          {sessions.length ? (
            <>
              {visibleSelected.length > 0 && (
                <div className="bulk-bar" role="status">
                  <strong>{visibleSelected.length} selected</strong>
                  <button className="quiet-action" onClick={clearVisible}>
                    Clear
                  </button>
                  <button
                    className="confirm-danger"
                    disabled={deleting}
                    onClick={() => void deleteSelected()}
                  >
                    <Trash2 aria-hidden size={13} />
                    {deleting ? "Deleting…" : "Delete selected"}
                  </button>
                </div>
              )}
              {bulkError && (
                <p className="session-status" role="status">
                  {bulkError}
                </p>
              )}
              {/* Every conversation, not the first handful — the list scrolls
                  inside its own box so a long history stays reachable without
                  the page growing without bound. */}
              <div className="mode-session-list">
                {sessions.map((session) => (
                  <SessionEntry
                    key={session.id}
                    session={session}
                    subtitle={
                      <>
                        {session.message_count} messages · {formatRelative(session.updated_at)}
                        {session.requires_rebind ? " · rebind required" : ""}
                      </>
                    }
                    onOpen={() => navigate(`/${mode}/${session.id}`)}
                    onChanged={refresh}
                    selected={selected.has(session.id)}
                    onToggleSelected={() => toggleSelected(session.id)}
                  />
                ))}
              </div>
            </>
          ) : (
            <div className="hub-empty">
              <strong>{query ? "No matching conversations" : "No saved conversations"}</strong>
              <span>Start a task to create one.</span>
            </div>
          )}
        </div>
        <aside className="suggested-tasks">
          <h2>Start with an idea</h2>
          {SUGGESTIONS[mode].map((item) => (
            <button key={item.title} onClick={() => start(item.prompt)}>
              <strong>{item.title}</strong>
              <small>{item.prompt}</small>
              <ArrowRight aria-hidden size={13} />
            </button>
          ))}
        </aside>
      </section>
      {status && (
        <p className="mode-home-status" role="status">
          {status}
        </p>
      )}
    </main>
  );
}

function formatRelative(timestamp: number): string {
  const minutes = Math.max(0, Math.floor((Date.now() - timestamp * 1_000) / 60_000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}
