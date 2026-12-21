import { useEffect, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Command } from "cmdk";
import {
  Braces,
  Briefcase,
  Code2,
  FileCode2,
  Files,
  FlaskConical,
  FolderKanban,
  Keyboard,
  Layers,
  LayoutPanelLeft,
  ListChecks,
  ListCollapse,
  MessageSquare,
  Microscope,
  Network,
  PanelRight,
  Search,
  Settings,
  ShieldCheck,
  SquarePen,
  TerminalSquare,
  type LucideIcon,
} from "lucide-react";
import type { Bootstrap, SessionSummary } from "../api/types";
import { backend } from "../api/client";
import { formatShortcut, type ShortcutAction } from "../lib/shortcuts";
import { modeRoute, sessionRoute, type AppMode, type StartKind } from "../lib/modeMemory";
import { modeBadgeClass } from "./ProjectList";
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
  /** Start a Work task, a Work task that researches, or a Code session. */
  onStartConversation: (kind: StartKind) => void;
  /** The mode Ctrl+N starts an item in (its hint sits on that entry). */
  currentMode?: AppMode;
  onShowShortcuts?: () => void;
  /** Show a panel of the right rail (opening the rail first). */
  onArtifactTab?: (tab: ArtifactTab) => void;
  /** Every task (or session) in this mode, with search and bulk delete. */
  onOpenTaskList?: () => void;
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
  currentMode = "work",
  onShowShortcuts,
  onArtifactTab,
  onOpenTaskList,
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

  // Research is a Work task that searches and cites; it starts from here too.
  const starts: { kind: StartKind; label: string; keywords: string[]; icon: LucideIcon }[] = [
    {
      kind: "work",
      label: "New task",
      keywords: ["work", "chat", "think", "draft"],
      icon: SquarePen,
    },
    { kind: "coding", label: "New code session", keywords: ["code", "repo"], icon: Code2 },
    {
      kind: "research",
      label: "New research task",
      keywords: ["research", "sources", "cite"],
      icon: FlaskConical,
    },
  ];
  // The current mode's entry comes first and carries the Ctrl+N hint: that is
  // the item the shortcut actually starts.
  starts.sort((a, b) => Number(b.kind === currentMode) - Number(a.kind === currentMode));

  const groups: { heading: string; actions: PaletteAction[] }[] = [
    {
      heading: "Start",
      actions: starts.map((item) => ({
        id: `new-${item.kind}`,
        label: item.label,
        keywords: ["new", "task", "session", "conversation", ...item.keywords],
        shortcut: item.kind === currentMode ? ("new_session" as const) : undefined,
        icon: item.icon,
        run: () => onStartConversation(item.kind),
      })),
    },
  ];

  if (onArtifactTab) {
    groups.push({
      heading: "Side panel",
      actions: (
        [
          ["plan", "Show the steps", ListChecks],
          ["output", "Show what ran", TerminalSquare],
          ["library", "Show what is in use", Layers],
          ["files", "Browse project files", Files],
          ["changes", "Review changed files", FileCode2],
          ["graph", "Open the code graph", Network],
          ["sources", "Open research sources", FlaskConical],
          ["report", "Open the research report", Microscope],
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
      ...(onOpenTaskList
        ? [
            {
              id: "go-all-tasks",
              label: currentMode === "coding" ? "All sessions" : "All tasks",
              keywords: ["history", "list", "delete", "tasks", "sessions"],
              icon: ListChecks,
              run: onOpenTaskList,
            },
          ]
        : []),
      {
        id: "go-work",
        label: "Work",
        keywords: ["chat", "tasks", "research"],
        icon: Briefcase,
        run: () => onNavigate(modeRoute("work")),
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
      label: "Toggle sidebar",
      shortcut: "toggle_sidebar",
      icon: LayoutPanelLeft,
      run: onToggleSidebar,
    });
  }
  if (onToggleArtifact) {
    view.push({
      id: "artifacts",
      label: "Toggle the side panel",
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
        // and research hid every Work task from the palette.
        row.mode !== "skeleton",
    )
    .slice(0, 8);
  if (recent.length) {
    groups.splice(1, 0, {
      heading: "Recent",
      actions: recent.map((row) => ({
        id: `session-${row.id}`,
        label: row.title,
        // The mode's name, not its CSS class ("work", "code").
        detail: `${modeName(row.mode)} · ${plural(row.message_count, "message")}`,
        keywords: [modeBadgeClass(row.mode), modeName(row.mode)],
        icon: MessageSquare,
        run: () => onNavigate(sessionRoute(row.mode, row.id)),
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
              <Command.Input placeholder="Search tasks, workspaces, and commands…" />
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

/** What a task's row calls its mode: Code, Work, or Research for a Work task that researches. */
function modeName(mode: string): string {
  if (mode === "coding") return "Code";
  return mode === "research" ? "Research" : "Work";
}
