import { Braces, FlaskConical, MessageCircle, Plus, Settings, ShieldCheck } from "lucide-react";
import { FridayLogo } from "./brand/FridayLogo";
import { SessionList } from "./SessionList";
import { ThemeToggle } from "./ThemeToggle";

export type SidebarMode = "coding" | "research" | "chat";

const MODES: { id: SidebarMode; label: string; icon: typeof Braces }[] = [
  { id: "chat", label: "Chat", icon: MessageCircle },
  { id: "research", label: "Research", icon: FlaskConical },
  { id: "coding", label: "Code", icon: Braces },
];

/**
 * The left column: the mode switcher, what you have worked on, and the two
 * places that are not a conversation. Settings and Audit sit at the foot rather
 * than in a separate activity rail — they are destinations you visit
 * occasionally, not a mode you work in.
 */
export function SessionSidebar({
  onNewConversation,
  mode,
  onSelectMode,
  onOpenSession,
  onOpenSettings,
  onOpenAudit,
  onSessionDeleted,
  settingsActive,
  auditActive,
  newSessionShortcut,
}: {
  onNewConversation: () => void;
  mode: SidebarMode;
  /** Switch workspaces. A mode is fixed per conversation, so this starts a new one. */
  onSelectMode?: (mode: SidebarMode) => void;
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
          <FridayLogo size={19} />
          open Friday
        </span>
        <ThemeToggle compact />
      </div>

      {onSelectMode && (
        <nav className="sidebar-modes" aria-label="Workspace mode">
          {MODES.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                className={mode === item.id ? "active" : ""}
                aria-current={mode === item.id ? "page" : undefined}
                onClick={() => onSelectMode(item.id)}
              >
                <Icon aria-hidden size={14} />
                {item.label}
              </button>
            );
          })}
        </nav>
      )}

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
