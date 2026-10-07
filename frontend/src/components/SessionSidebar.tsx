import { Plus, Settings, ShieldCheck } from "lucide-react";
import { FridayLogo } from "./brand/FridayLogo";
import { ModeSwitcher } from "./ModeSwitcher";
import { SessionList } from "./SessionList";
import { ThemeToggle } from "./ThemeToggle";

export type SidebarMode = "coding" | "research" | "chat";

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
}: {
  onNewConversation: () => void;
  mode: SidebarMode;
  onOpenSession: (id: string) => void;
  onOpenSettings: () => void;
  onOpenAudit: () => void;
  onSessionDeleted?: (id: string) => void;
  settingsActive: boolean;
  auditActive: boolean;
  newSessionShortcut: string;
  /** The coding workspace in view; its history can be shown on its own. */
  workspace?: { id: string; name: string };
}) {
  return (
    <aside className="app-sidebar" aria-label="Conversations">
      <div className="sidebar-head">
        <span className="sidebar-brand">
          <FridayLogo size={19} />
          open Friday
        </span>
        <ThemeToggle compact />
      </div>

      <ModeSwitcher current={mode} variant="sidebar" />

      <button className="sidebar-new" onClick={onNewConversation}>
        <Plus aria-hidden size={14} />
        New conversation
        <kbd>{newSessionShortcut}</kbd>
      </button>

      <div className="sidebar-scroll">
        <SessionList
          expanded
          mode={mode}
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
