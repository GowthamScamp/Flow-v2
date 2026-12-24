import { useEffect, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Command, defaultFilter } from "cmdk";
import {
  Braces,
  Briefcase,
  Code2,
  FileCode2,
  FileText,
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
  PenSquare,
  Search,
  Settings,
  ShieldCheck,
  SquarePen,
  TerminalSquare,
  type LucideIcon,
} from "lucide-react";
import type { Bootstrap, SearchResult, SessionSummary } from "../api/types";
import { backend } from "../api/client";
import { formatShortcut, type ShortcutAction } from "../lib/shortcuts";
import { modeRoute, sessionRoute, type AppMode, type StartKind } from "../lib/modeMemory";
import { modeBadgeClass } from "./ProjectList";
import { useReturnFocus } from "../lib/returnFocus";
import { formatRelative, plural } from "../lib/time";
import { SETTINGS_SECTIONS } from "./settingsSections";
import type { ArtifactTab } from "../store/app";
import { useActivityToggle } from "../store/activity";
import { useSession } from "../store/session";

type WorkspaceProfile = Bootstrap["workspaces"][number];

/** What each view of the side panel is called here, in the panel's own order. */
const PANEL_ACTIONS: Record<ArtifactTab, { label: string; icon: LucideIcon }> = {
  plan: { label: "Show the steps", icon: ListChecks },
  output: { label: "Show what ran", icon: TerminalSquare },
  report: { label: "Open the research report", icon: Microscope },
  sources: { label: "Open research sources", icon: FlaskConical },
  documents: { label: "Show the documents made here", icon: FileText },
  canvas: { label: "Open the canvas", icon: PenSquare },
  library: { label: "Show what is in use", icon: Layers },
  changes: { label: "Review changed files", icon: FileCode2 },
  files: { label: "Browse project files", icon: Files },
  graph: { label: "Open the code graph", icon: Network },
};

const PANEL_ORDER = Object.keys(PANEL_ACTIONS) as ArtifactTab[];

/** Letters typed before every task is searched, not only the recent ones. */
const SEARCH_FROM = 2;

/**
 * Splits what an item is matched on from what keeps it unique: two tasks can
 * have the same title, and cmdk lights up every item that shares a value.
 */
const VALUE_ID = "\u2063";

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
  /** The views the side panel has here; a command for any other did nothing. */
  panels?: readonly ArtifactTab[];
  /** Every task (or session) in this mode, with search and bulk delete. */
  onOpenTaskList?: () => void;
  /** Open the code map over the whole window (coding with a workspace). */
  onOpenCodeMap?: () => void;
  onToggleSidebar?: () => void;
  onToggleArtifact?: () => void;
  onToggleRuntime?: () => void;
}

/**
 * The fast path to everything, on every screen: any past task or session by
 * its title or what was said in it, modes, folders, every settings section and
 * the panels this screen has.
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
  panels = NO_PANELS,
  onOpenTaskList,
  onOpenCodeMap,
  onToggleSidebar,
  onToggleArtifact,
  onToggleRuntime,
}: Props) {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [query, setQuery] = useState("");
  /** What the server found, and for which text; null until it has answered. */
  const [found, setFound] = useState<{ query: string; hits: SearchResult[] } | null>(null);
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

  // Each opening starts from an empty search.
  useEffect(() => {
    if (open) return;
    setQuery("");
    setFound(null);
  }, [open]);

  // Typing searches every task, by title and by what was said in it: the
  // recent ones above are only the newest, so an older one could not be found.
  const text = query.trim();
  const searching = open && text.length >= SEARCH_FROM;
  useEffect(() => {
    if (!searching) {
      setFound(null);
      return;
    }
    let current = true;
    const timer = window.setTimeout(() => {
      void backend
        .searchConversations(text)
        .then((hits) => {
          if (current) setFound({ query: text, hits });
        })
        .catch(() => {
          // The recent tasks stay, matched by title.
          if (current) setFound(null);
        });
    }, 200);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [searching, text]);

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

  if (onArtifactTab && panels.length) {
    groups.push({
      heading: "Side panel",
      actions: PANEL_ORDER.filter((tab) => panels.includes(tab)).map((tab) => ({
        id: `artifact-${tab}`,
        ...PANEL_ACTIONS[tab],
        run: () => onArtifactTab(tab),
      })),
    });
  }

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
      // Every section Settings has; the audit log keeps the entry of its own below.
      ...SETTINGS_SECTIONS.filter((section) => section.id !== "audit").map((section) => ({
        id: `settings-${section.id}`,
        label: `Settings: ${section.label}`,
        keywords: ["settings", "preferences", section.id, section.description],
        icon: Settings,
        run: () => onNavigate(`/settings/${section.id}`),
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
      // Only Code works in one: from Work, choosing it opens a Code session there.
      heading: "Code folders",
      actions: workspaces.map((item) => ({
        id: `workspace-${item.id}`,
        label: item.name,
        detail: item.path,
        keywords: ["folder", "workspace", "project", item.path],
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
        // Anything the workbench can actually route to. Listing only coding
        // and research hid every Work task from the palette.
        row.mode !== "skeleton",
    )
    .slice(0, 8);
  if (found) {
    const hits = found.hits.filter((hit) => hit.mode !== "skeleton");
    if (hits.length) {
      groups.splice(1, 0, {
        heading: "Tasks and sessions",
        actions: hits.map((hit) => ({
          // Named by its search too: cmdk scores an item once, when it mounts.
          id: `found-${found.query}-${hit.session_id}`,
          label: hit.title,
          detail: `${modeName(hit.mode)} · ${formatRelative(hit.updated_at)}`,
          // The words may be in a message, not the title. The server has
          // already matched them, so the palette's own filter must agree.
          keywords: [found.query],
          icon: MessageSquare,
          run: () => onNavigate(sessionRoute(hit.mode, hit.session_id)),
        })),
      });
    }
  } else if (recent.length) {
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
          <Command label="Flow commands" loop filter={matchItem}>
            <div className="palette-search">
              <Search aria-hidden size={16} />
              <Command.Input
                value={query}
                onValueChange={setQuery}
                placeholder="Search tasks, folders, and commands…"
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
                        value={`${action.label} ${action.detail ?? ""} ${action.keywords?.join(" ") ?? ""}${VALUE_ID}${action.id}`}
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

const NO_PANELS: readonly ArtifactTab[] = [];

/** cmdk's own matching, on everything but the part that keeps items apart. */
function matchItem(value: string, search: string, keywords?: string[]): number {
  return defaultFilter(value.split(VALUE_ID)[0], search, keywords);
}

/** What a task's row calls its mode: Code, Work, or Research for a Work task that researches. */
function modeName(mode: string): string {
  if (mode === "coding") return "Code";
  return mode === "research" ? "Research" : "Work";
}
