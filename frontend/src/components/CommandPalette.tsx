import { useEffect, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Command } from "cmdk";
import {
  Braces,
  Code2,
  FileCode2,
  Files,
  FlaskConical,
  FolderKanban,
  Home,
  Keyboard,
  LayoutPanelLeft,
  ListChecks,
  ListCollapse,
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
import { modeRoute, type AppMode } from "../lib/modeMemory";
import { useReturnFocus } from "../lib/returnFocus";
import { plural } from "../lib/time";
import type { ArtifactTab } from "../store/app";
import { useActivityToggle } from "../store/activity";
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
  onStartConversation: (mode: AppMode) => void;
  /** The mode Ctrl+N starts a conversation in (its hint sits on that entry). */
  currentMode?: AppMode;
  onShowShortcuts?: () => void;
  /** Workbench-only actions: omitted on the landing and mode-home screens. */
  onArtifactTab?: (tab: ArtifactTab) => void;
  /** Open the code map over the whole window (coding with a workspace). */
  onOpenCodeMap?: () => void;
  onToggleSidebar?: () => void;
  onToggleArtifact?: () => void;
  onToggleRuntime?: () => void;
}

/**
 * The fast path to everything, on every screen: past conversations by name,
 * modes, workspaces, settings sections and, inside a conversation, its panels.
 */
export function CommandPalette({
  open,
  onOpenChange,
  shortcuts,
  workspaces,
  selectedWorkspaceId,
  onSelectWorkspace,
  onNavigate,
  onStartConversation,
  currentMode = "chat",
  onShowShortcuts,
  onArtifactTab,
  onOpenCodeMap,
  onToggleSidebar,
  onToggleArtifact,
  onToggleRuntime,
}: Props) {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const returnFocus = useReturnFocus();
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

  const starts: { mode: AppMode; label: string; keywords: string[]; icon: LucideIcon }[] = [
    {
      mode: "chat",
      label: "New chat conversation",
      keywords: ["think", "draft"],
      icon: MessageCircle,
    },
    { mode: "coding", label: "New code conversation", keywords: ["code", "repo"], icon: Code2 },
    {
      mode: "research",
      label: "New research conversation",
      keywords: ["sources", "cite"],
      icon: FlaskConical,
    },
  ];
  // The current mode's entry comes first and carries the Ctrl+N hint: that is
  // the conversation the shortcut actually starts.
  starts.sort((a, b) => Number(b.mode === currentMode) - Number(a.mode === currentMode));

  const groups: { heading: string; actions: PaletteAction[] }[] = [
    {
      heading: "Start",
      actions: starts.map((item) => ({
        id: `new-${item.mode}`,
        label: item.label,
        keywords: ["new", "conversation", ...item.keywords],
        shortcut: item.mode === currentMode ? ("new_session" as const) : undefined,
        icon: item.icon,
        run: () => onStartConversation(item.mode),
      })),
    },
  ];

  if (onArtifactTab) {
    groups.push({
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
    });
  }

  const sections: [string, string][] = [
    ["providers", "Providers & models"],
    ["workspaces", "Workspaces"],
    ["permissions", "Permissions & sandbox"],
    ["research", "Search & research"],
    ["agent", "Agent limits and pricing"],
    ["appearance", "Appearance"],
    ["shortcuts", "Keyboard shortcuts settings"],
    ["privacy", "Privacy & retention"],
    ["diagnostics", "Diagnostics"],
  ];
  groups.push({
    heading: "Go to",
    actions: [
      {
        id: "go-home",
        label: "Home",
        keywords: ["landing", "modes"],
        icon: Home,
        run: () => onNavigate("/"),
      },
      {
        id: "go-chat",
        label: "Chat",
        icon: MessageCircle,
        run: () => onNavigate(modeRoute("chat")),
      },
      {
        id: "go-research",
        label: "Research",
        icon: FlaskConical,
        run: () => onNavigate(modeRoute("research")),
      },
      { id: "go-code", label: "Code", icon: Braces, run: () => onNavigate(modeRoute("coding")) },
      ...sections.map(([section, label]) => ({
        id: `settings-${section}`,
        label: `Settings: ${label}`,
        keywords: ["settings", "preferences", section],
        icon: Settings,
        run: () => onNavigate(`/settings/${section}`),
      })),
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
      ...(onShowShortcuts
        ? [
            {
              id: "shortcuts",
              label: "Keyboard shortcuts",
              keywords: ["keys", "help", "hotkeys"],
              icon: Keyboard,
              run: onShowShortcuts,
            },
          ]
        : []),
    ],
  });

  const view: PaletteAction[] = [];
  if (onOpenCodeMap) {
    view.push({
      id: "code-map",
      label: "Open the code map (full window)",
      keywords: ["graph", "dependencies", "imports", "architecture", "calls"],
      icon: Network,
      run: onOpenCodeMap,
    });
  }
  if (onToggleSidebar) {
    view.push({
      id: "sidebar",
      label: "Toggle conversation sidebar",
      shortcut: "toggle_sidebar",
      icon: LayoutPanelLeft,
      run: onToggleSidebar,
    });
  }
  if (onToggleArtifact) {
    view.push({
      id: "artifacts",
      label: "Toggle artifact panel",
      shortcut: "toggle_inspector",
      icon: PanelRight,
      run: onToggleArtifact,
    });
  }
  view.push({
    id: "activity",
    label: "Collapse or expand searching and thinking",
    shortcut: "toggle_activity",
    icon: ListCollapse,
    run: () => useActivityToggle.getState().toggleAll(),
  });
  if (onToggleRuntime) {
    view.push({
      id: "runtime",
      label: "Toggle terminal and problems",
      shortcut: "toggle_bottom",
      icon: TerminalSquare,
      run: onToggleRuntime,
    });
  }
  if (view.length) groups.push({ heading: "View", actions: view });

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
        detail: `${row.mode} · ${plural(row.message_count, "message")}`,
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
        <Dialog.Content className="command-palette" aria-describedby={undefined} {...returnFocus}>
          <Dialog.Title className="sr-only">Flow command palette</Dialog.Title>
          <Command label="Flow commands" loop>
            <div className="palette-search">
              <Search aria-hidden size={16} />
              <Command.Input placeholder="Search conversations, workspaces, and commands…" />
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
