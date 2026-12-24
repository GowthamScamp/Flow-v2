import { useState } from "react";
import {
  Blocks,
  ListChecks,
  PanelLeftClose,
  Plus,
  Search,
  Settings,
  ShieldCheck,
} from "lucide-react";
import { ITEM_NOUN, NEW_ITEM_LABEL, type AppMode } from "../lib/modeMemory";
import { FlowLogo } from "./brand/FlowLogo";
import { ModeSwitcher } from "./ModeSwitcher";
import { ProjectList } from "./ProjectList";
import { SessionList } from "./SessionList";
import { ThemeToggle } from "./ThemeToggle";
import { Tip } from "./Tip";

/**
 * The left column, top to bottom: the mode switch, the few places you go
 * (a new task, search, extensions), your projects and recent tasks, and at the
 * foot the model in use, Audit and Settings.
 *
 * There is no opening page: a new task is the home, so this column is the one
 * way around the app and is the same on every screen.
 */
export function SessionSidebar({
  onNewConversation,
  mode,
  onOpenSession,
  onOpenSettings,
  onOpenAudit,
  onOpenExtensions,
  onOpenTaskList,
  onSessionDeleted,
  settingsActive,
  auditActive,
  taskListActive = false,
  newSessionShortcut,
  workspace,
  onClose,
  closeShortcut,
  activeProjectId = null,
  onOpenProject,
  runtime,
}: {
  onNewConversation: () => void;
  mode: AppMode;
  onOpenSession: (id: string) => void;
  onOpenSettings: () => void;
  onOpenAudit: () => void;
  /** Settings → Apps & connectors: MCP servers, connectors and skills. */
  onOpenExtensions: () => void;
  /** Every task (or session) in this mode, with search and bulk delete. */
  onOpenTaskList: () => void;
  onSessionDeleted?: (id: string) => void;
  settingsActive: boolean;
  auditActive: boolean;
  taskListActive?: boolean;
  newSessionShortcut: string;
  /** The coding workspace in view; its history can be shown on its own. */
  workspace?: { id: string; name: string };
  /** Hides the column (or the drawer below 1100px); the top bar brings it back. */
  onClose?: () => void;
  closeShortcut?: string;
  /** The project shown in the main area, highlighted in the list. */
  activeProjectId?: string | null;
  onOpenProject?: (id: string) => void;
  /** The model row at the foot (`RuntimeRow`). */
  runtime?: React.ReactNode;
}) {
  // One search for both lists: projects by name and instructions,
  // conversations by title and text.
  const [query, setQuery] = useState("");
  const noun = ITEM_NOUN[mode];
  return (
    <aside className="app-sidebar" aria-label={`Projects and ${noun.many}`}>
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

      <nav className="sidebar-nav" aria-label="Go to">
        <button className="sidebar-nav-item sidebar-new" onClick={onNewConversation}>
          <Plus aria-hidden size={15} />
          <span>{NEW_ITEM_LABEL[mode]}</span>
          <kbd>{newSessionShortcut}</kbd>
        </button>
        <label className="sidebar-nav-item sidebar-search">
          <Search aria-hidden size={15} />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== "Escape" || !query) return;
              event.preventDefault();
              setQuery("");
            }}
            // Short enough to fit the column; the label says what it searches.
            placeholder="Search"
            aria-label={`Search projects and ${noun.many}`}
          />
        </label>
        <button
          className={`sidebar-nav-item ${taskListActive ? "active" : ""}`}
          onClick={onOpenTaskList}
          aria-current={taskListActive ? "page" : undefined}
        >
          <ListChecks aria-hidden size={15} />
          <span>{mode === "coding" ? "All sessions" : "All tasks"}</span>
        </button>
        <button className="sidebar-nav-item" onClick={onOpenExtensions}>
          <Blocks aria-hidden size={15} />
          <span>Extensions</span>
        </button>
      </nav>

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
        {runtime}
        <div className="sidebar-foot-links">
          <button className={auditActive ? "active" : ""} onClick={onOpenAudit}>
            <ShieldCheck aria-hidden size={15} />
            Audit
          </button>
          <button className={settingsActive ? "active" : ""} onClick={onOpenSettings}>
            <Settings aria-hidden size={15} />
            Settings
          </button>
        </div>
      </div>
    </aside>
  );
}
