import { Plus, Settings, ShieldCheck } from "lucide-react";
import { OrionLogo } from "./brand/OrionLogo";
import { SessionList } from "./SessionList";
import { ThemeToggle } from "./ThemeToggle";

/**
 * The left column: what you have worked on, and the two places that are not a
 * conversation. Settings and Audit sit at the foot rather than in a separate
 * activity rail — they are destinations you visit occasionally, not a mode you
 * work in.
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
}: {
  onNewConversation: () => void;
  mode: "coding" | "research";
  onOpenSession: (id: string) => void;
  onOpenSettings: () => void;
  onOpenAudit: () => void;
  onSessionDeleted?: (id: string) => void;
  settingsActive: boolean;
  auditActive: boolean;
  newSessionShortcut: string;
}) {
  return (
    <aside className="app-sidebar" aria-label="Conversations">
      <div className="sidebar-head">
        <span className="sidebar-brand">
          <OrionLogo size={19} />
          Orion
        </span>
        <ThemeToggle compact />
      </div>

      <button className="sidebar-new" onClick={onNewConversation}>
        <Plus aria-hidden size={14} />
        New conversation
        <kbd>{newSessionShortcut}</kbd>
      </button>

      <div className="sidebar-scroll">
        <SessionList
          expanded
          mode={mode}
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
