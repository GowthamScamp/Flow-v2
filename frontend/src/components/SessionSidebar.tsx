import { useState } from "react";
import { PanelLeftClose, Plus, Search, Settings, ShieldCheck } from "lucide-react";
import type { AppMode } from "../lib/modeMemory";
import { FlowLogo } from "./brand/FlowLogo";
import { ModeSwitcher } from "./ModeSwitcher";
import { ProjectList } from "./ProjectList";
import { SessionList } from "./SessionList";
import { ThemeToggle } from "./ThemeToggle";
import { Tip } from "./Tip";

/** What a mode calls one of its items: a task in Work, a session in Code. */
export const NEW_ITEM_LABEL: Record<AppMode, string> = {
  work: "New task",
  coding: "New session",
};

/**
 * The left column: the mode switcher, what you have worked on, and the two
 * places that are not a conversation. Settings and Audit sit at the foot rather
 * than in a separate activity rail — they are destinations you visit
 * occasionally, not a mode you work in.
 */
export function SessionSidebar({
  onNewConversation,
  mode,
  onOpenSession,
  onOpenSettings,
  onOpenAudit,
  onSessionDeleted,
  settingsActive,
  auditActive,
  newSessionShortcut,
  workspace,
  onClose,
  closeShortcut,
  activeProjectId = null,
  onOpenProject,
}: {
  onNewConversation: () => void;
  mode: AppMode;
  onOpenSession: (id: string) => void;
  onOpenSettings: () => void;
  onOpenAudit: () => void;
  onSessionDeleted?: (id: string) => void;
  settingsActive: boolean;
  auditActive: boolean;
  newSessionShortcut: string;
  /** The coding workspace in view; its history can be shown on its own. */
  workspace?: { id: string; name: string };
  /** Hides the column (or the drawer below 1100px); the top bar brings it back. */
  onClose?: () => void;
  closeShortcut?: string;
  /** The project shown in the main area, highlighted in the list. */
  activeProjectId?: string | null;
  onOpenProject?: (id: string) => void;
}) {
  // One search for both lists: projects by name and instructions,
  // conversations by title and text.
  const [query, setQuery] = useState("");
  return (
    <aside className="app-sidebar" aria-label="Conversations">
      <div className="sidebar-head">
        <span className="sidebar-brand">
          <FlowLogo size={19} />
          Flow
        </span>
        <ThemeToggle compact />
        {onClose && (
          <Tip label={closeShortcut ? `Close sidebar (${closeShortcut})` : "Close sidebar"}>
            <button
              type="button"
              className="icon-button sidebar-close"
              onClick={onClose}
              aria-label="Close sidebar"
            >
              <PanelLeftClose aria-hidden size={16} />
            </button>
          </Tip>
        )}
      </div>

      <ModeSwitcher current={mode} variant="sidebar" />

      <button className="sidebar-new" onClick={onNewConversation}>
        <Plus aria-hidden size={14} />
        {NEW_ITEM_LABEL[mode]}
        <kbd>{newSessionShortcut}</kbd>
      </button>

      <label className="session-search sidebar-search">
        <Search aria-hidden size={13} />
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          // Short enough to fit the column; the label says what it searches.
          placeholder="Search"
          aria-label="Search projects and conversations"
        />
      </label>

      <div className="sidebar-scroll">
        {onOpenProject && (
          <ProjectList
            query={query}
            mode={mode}
            activeProjectId={activeProjectId}
            onOpenProject={onOpenProject}
          />
        )}
        <SessionList
          expanded
          mode={mode}
          query={query}
          excludeProjects
          heading="Recents"
          workspace={mode === "coding" ? workspace : undefined}
          onOpenSession={onOpenSession}
          onSessionDeleted={onSessionDeleted}
        />
      </div>

      <div className="sidebar-foot">
        <button className={auditActive ? "active" : ""} onClick={onOpenAudit}>
          <ShieldCheck aria-hidden size={15} />
          Audit
        </button>
        <button className={settingsActive ? "active" : ""} onClick={onOpenSettings}>
          <Settings aria-hidden size={15} />
          Settings
        </button>
      </div>
    </aside>
  );
}
