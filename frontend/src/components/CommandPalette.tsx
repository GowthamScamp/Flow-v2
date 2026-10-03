import { useEffect, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Command } from "cmdk";
import {
  Code2,
  FileCode2,
  Files,
  FlaskConical,
  FolderKanban,
  LayoutPanelLeft,
  ListChecks,
  MessageCircle,
  MessageSquare,
  Microscope,
  Network,
  PanelRight,
  Search,
  Settings,
  ShieldCheck,
  TerminalSquare,
  type LucideIcon,
} from "lucide-react";
import type { Bootstrap, SessionSummary } from "../api/types";
import { backend } from "../api/client";
import { formatShortcut, type ShortcutAction } from "../lib/shortcuts";
import type { ArtifactTab } from "../store/app";
import { useSession } from "../store/session";

type WorkspaceProfile = Bootstrap["workspaces"][number];

interface PaletteAction {
  id: string;
  label: string;
  detail?: string;
  keywords?: string[];
  shortcut?: ShortcutAction;
  icon: LucideIcon;
  run: () => void;
}

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  shortcuts: Record<string, string>;
  workspaces: WorkspaceProfile[];
  selectedWorkspaceId: string | null;
  onSelectWorkspace: (id: string) => void;
  onNavigate: (route: string) => void;
  onArtifactTab: (tab: ArtifactTab) => void;
  onStartConversation: (mode: "chat" | "coding" | "research") => void;
  onToggleSidebar: () => void;
  onToggleArtifact: () => void;
  onToggleRuntime: () => void;
}

/**
 * With the activity rail gone, this is the fast path to everything: past
 * conversations by name, workspaces, artifact tabs, and settings.
 */
export function CommandPalette({
  open,
  onOpenChange,
  shortcuts,
  workspaces,
  selectedWorkspaceId,
  onSelectWorkspace,
  onNavigate,
  onArtifactTab,
  onStartConversation,
  onToggleSidebar,
  onToggleArtifact,
  onToggleRuntime,
}: Props) {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const sessionId = useSession((state) => state.sessionId);

  // Only fetch while the palette is open; the list is a navigation aid, not
  // state the workbench depends on.
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    void backend
      .sessions()
      .then((rows) => {
        if (!cancelled) setSessions(rows);
      })
      .catch(() => {
        if (!cancelled) setSessions([]);
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  const groups: { heading: string; actions: PaletteAction[] }[] = [
    {
      heading: "Start",
      actions: [
        {
          id: "new-coding",
          label: "New code conversation",
          keywords: ["chat", "session"],
          shortcut: "new_session",
          icon: Code2,
          run: () => onStartConversation("coding"),
        },
        {
          id: "new-research",
          label: "New research conversation",
          keywords: ["sources", "cite"],
          icon: FlaskConical,
          run: () => onStartConversation("research"),
        },
        {
          id: "new-chat",
          label: "New chat conversation",
          keywords: ["think", "draft", "ideas"],
          icon: MessageCircle,
          run: () => onStartConversation("chat"),
        },
      ],
    },
    {
      heading: "Artifacts",
      actions: (
        [
          ["plan", "Show the plan", ListChecks],
          ["files", "Browse project files", Files],
          ["changes", "Review changed files", FileCode2],
          ["graph", "Open the code graph", Network],
          ["sources", "Open research sources", FlaskConical],
          ["report", "Open the research report", Microscope],
          ["output", "Show tool trace", TerminalSquare],
        ] as [ArtifactTab, string, LucideIcon][]
      ).map(([tab, label, icon]) => ({
        id: `artifact-${tab}`,
        label,
        icon,
        run: () => onArtifactTab(tab),
      })),
    },
    {
      heading: "Go to",
      actions: [
        {
          id: "settings",
          label: "Open settings",
          icon: Settings,
          run: () => onNavigate("/settings"),
        },
        {
          id: "audit",
          label: "Open audit log",
          keywords: ["history", "approvals"],
          icon: ShieldCheck,
          // A settings section, not `/audit`: the bare route matches no screen,
          // so it replaced the conversation you were in instead of opening over
          // it. This goes through the same drawer as every other section.
          run: () => onNavigate("/settings/audit"),
        },
      ],
    },
    {
      heading: "View",
      actions: [
        {
          id: "sidebar",
          label: "Toggle conversation sidebar",
          shortcut: "toggle_sidebar",
          icon: LayoutPanelLeft,
          run: onToggleSidebar,
        },
        {
          id: "artifacts",
          label: "Toggle artifact panel",
          shortcut: "toggle_inspector",
          icon: PanelRight,
          run: onToggleArtifact,
        },
        {
          id: "runtime",
          label: "Toggle terminal and problems",
          shortcut: "toggle_bottom",
          icon: TerminalSquare,
          run: onToggleRuntime,
        },
      ],
    },
  ];

  if (workspaces.length) {
    groups.splice(2, 0, {
      heading: "Workspaces",
      actions: workspaces.map((item) => ({
        id: `workspace-${item.id}`,
        label: item.name,
        detail: item.path,
        keywords: ["folder", "project", item.path],
        icon: FolderKanban,
        run: () => {
          if (item.id !== selectedWorkspaceId) onSelectWorkspace(item.id);
        },
      })),
    });
  }

  const recent = sessions
    .filter(
      (row) =>
        row.id !== sessionId &&
        !row.requires_rebind &&
        // Anything the workbench can actually route to. Listing only coding
        // and research hid every chat conversation from the palette.
        (row.mode === "coding" || row.mode === "research" || row.mode === "chat"),
    )
    .slice(0, 8);
  if (recent.length) {
    groups.splice(1, 0, {
      heading: "Conversations",
      actions: recent.map((row) => ({
        id: `session-${row.id}`,
        label: row.title,
        detail: `${row.mode} · ${row.message_count} msg`,
        keywords: [row.mode],
        icon: MessageSquare,
        run: () => onNavigate(`/${row.mode}/${row.id}`),
      })),
    });
  }

  const run = (action: PaletteAction) => {
    action.run();
    onOpenChange(false);
  };

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="palette-backdrop" />
        <Dialog.Content className="command-palette" aria-describedby={undefined}>
          <Dialog.Title className="sr-only">open Friday command palette</Dialog.Title>
          <Command label="open Friday commands" loop>
            <div className="palette-search">
              <Search aria-hidden size={16} />
              <Command.Input
                autoFocus
                placeholder="Search conversations, workspaces, and commands…"
              />
              <kbd>Esc</kbd>
            </div>
            <Command.List>
              <Command.Empty>No matching command.</Command.Empty>
              {groups.map((group) => (
                <Command.Group key={group.heading} heading={group.heading}>
                  {group.actions.map((action) => {
                    const Icon = action.icon;
                    return (
                      <Command.Item
                        key={action.id}
                        keywords={action.keywords}
                        value={`${action.label} ${action.detail ?? ""} ${action.keywords?.join(" ") ?? ""}`}
                        onSelect={() => run(action)}
                      >
                        <Icon aria-hidden size={15} strokeWidth={1.8} />
                        <span>
                          {action.label}
                          {action.detail && <span className="palette-sub"> — {action.detail}</span>}
                        </span>
                        {action.shortcut && <kbd>{formatShortcut(shortcuts, action.shortcut)}</kbd>}
                      </Command.Item>
                    );
                  })}
                </Command.Group>
              ))}
            </Command.List>
          </Command>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
