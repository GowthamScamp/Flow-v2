import * as Popover from "@radix-ui/react-popover";
import { sandboxTier } from "../lib/sandboxTier";
import { useSession } from "../store/session";
import { Tip } from "./Tip";
import {
  Check,
  ChevronDown,
  ClipboardList,
  FlaskConical,
  FolderClosed,
  FolderKanban,
  GitBranch,
  MessageCircleQuestion,
  Network,
  PanelLeftOpen,
  PanelRight,
  PencilLine,
  Search,
  ShieldAlert,
  SlidersHorizontal,
  Zap,
  type LucideIcon,
} from "lucide-react";
import type { Bootstrap, PermissionMode } from "../api/types";
import { appModeOf } from "../lib/modeMemory";
import { ALL_PERMISSION_MODES, FULL_AUTO, PERMISSION_MODES } from "../lib/permissionModes";
import { byRecentUse } from "../lib/recentWorkspaces";
import { ModeSwitcher } from "./ModeSwitcher";
import { UsingAppChip } from "./UsingAppChip";
import { MenuButton } from "./ui/MenuButton";

type WorkspaceProfile = Bootstrap["workspaces"][number];

interface Props {
  workspaces: WorkspaceProfile[];
  workspace: WorkspaceProfile | undefined;
  branch: string | null;
  onSelectWorkspace: (id: string) => void;
  onManageWorkspaces: () => void;
  /** Opens the setting for where commands run, which the reach badge names. */
  onManageCommands?: () => void;
  mode: string;
  paletteShortcut: string;
  onOpenPalette: () => void;
  onToggleSidebar: () => void;
  showSidebarToggle: boolean;
  artifactOpen: boolean;
  onToggleArtifact: () => void;
  /** The Task Center's toolbar trigger, when the workbench mounts it here. */
  taskCenter?: React.ReactNode;
  /** Opens this conversation's own settings, once it exists. */
  onConversationSettings?: () => void;
  /** Open the code map over the whole window (coding with a workspace). */
  onOpenCodeMap?: () => void;
  /** The project this screen works in, named before the conversation (B-198). */
  project?: { id: string; name: string };
  /** The open task's title; a new one is "New task" (or "New session" in Code). */
  conversationTitle?: string | null;
  /** The project's own page is on screen, so it is the last crumb. */
  projectPageOpen?: boolean;
  onOpenProject?: (id: string) => void;
}

/**
 * Where you are, when it is inside a project: "kaggle / Explain black holes".
 * The project opens its page; the conversation is the current page.
 */
function ProjectCrumbs({
  project,
  conversationTitle,
  untitled,
  projectPageOpen,
  onOpenProject,
}: {
  project: { id: string; name: string };
  conversationTitle?: string | null;
  /** What an item with no title yet is called in this mode. */
  untitled: string;
  projectPageOpen?: boolean;
  onOpenProject?: (id: string) => void;
}) {
  const title = conversationTitle?.trim() || untitled;
  return (
    <nav className="topbar-crumbs" aria-label="Breadcrumb">
      {projectPageOpen || !onOpenProject ? (
        <span className="topbar-crumb-project" aria-current={projectPageOpen ? "page" : undefined}>
          <FolderClosed aria-hidden size={13} />
          <span>{project.name}</span>
        </span>
      ) : (
        <Tip label="Open this project">
          <button
            type="button"
            className="topbar-crumb-project"
            onClick={() => onOpenProject(project.id)}
          >
            <FolderClosed aria-hidden size={13} />
            <span>{project.name}</span>
          </button>
        </Tip>
      )}
      {!projectPageOpen && (
        <>
          <span className="topbar-crumb-separator" aria-hidden>
            /
          </span>
          <span className="topbar-crumb-title" aria-current="page" title={title}>
            {title}
          </span>
        </>
      )}
    </nav>
  );
}

/**
 * The single row of run context: which folder and which conversation kind.
 * The model sits in the composer, beside Send. Everything here is either status
 * or a picker — no destructive control lives in the topbar.
 */
/** How far a command can reach here, always in view while a run can start one. */
function SandboxBadge({ onManage }: { onManage: () => void }) {
  const name = useSession((state) => state.adapters?.sandbox);
  const tier = sandboxTier(name);
  if (!tier) return null;
  return (
    <Tip label={tier.detail}>
      <button
        type="button"
        className={`sandbox-badge sandbox-${tier.tone}`}
        aria-label={`${tier.label}: ${tier.detail} Open permission settings.`}
        onClick={onManage}
      >
        {tier.label}
      </button>
    </Tip>
  );
}

const MODE_ICON: Record<PermissionMode, LucideIcon> = {
  ask_only: MessageCircleQuestion,
  strict: ClipboardList,
  supervised: PencilLine,
  auto_edit: Zap,
  full: ShieldAlert,
};

/**
 * How the agent may act in this Code session (ADR-051), in the composer beside
 * the model, because it decides what happens when you press Send. Before the
 * first message it sets the mode the session starts in. The mode is fixed while
 * a run goes on, so the button is read only then and its tooltip says so.
 *
 * It was a native select: its list was drawn by Windows, white in a dark theme,
 * and could not say what a mode does (the owner's review, 2026-12-25).
 */
export function PermissionPicker({
  permission,
  onChange,
  disabled = false,
}: {
  permission: PermissionMode;
  onChange: (mode: PermissionMode) => void;
  disabled?: boolean;
}) {
  const description = ALL_PERMISSION_MODES.find((item) => item.id === permission)?.description;
  const choices = [
    ...PERMISSION_MODES,
    // Turned on in Settings; shown here only for one already using it.
    ...(permission === FULL_AUTO.id ? [FULL_AUTO] : []),
  ].map((item) => {
    const Icon = MODE_ICON[item.id];
    return {
      value: item.id,
      label: item.label,
      hint: item.hint,
      icon: <Icon aria-hidden size={14} />,
      caution: item.id === FULL_AUTO.id,
    };
  });
  return (
    <MenuButton
      label="How the agent may act"
      value={permission}
      choices={choices}
      onChange={(next) => {
        if (next !== permission) onChange(next);
      }}
      align="end"
      disabled={disabled}
      title={
        disabled
          ? `${description ?? ""} Change it when this run ends, or stop the run first.`.trim()
          : description
      }
      className={`posture-picker posture-${permission}`}
    />
  );
}

export function TopBar(props: Props) {
  // Only a coding conversation uses the workspace, so only it gets the folder
  // picker. The mode is not badged here: the sidebar's switch says it.
  const usesWorkspace = props.mode !== "work" && props.mode !== "research";
  const coding = appModeOf(props.mode) === "coding";
  /** "Task" in Work, "Session" in Code. */
  const itemLabel = coding ? "Session" : "Task";
  const untitled = coding ? "New session" : "New task";

  return (
    <header className={usesWorkspace ? "topbar topbar-with-workspace" : "topbar"}>
      {/* Always reachable, also when the sidebar (and its switcher) is hidden. */}
      {props.showSidebarToggle && props.mode !== "skeleton" && (
        <ModeSwitcher current={appModeOf(props.mode)} />
      )}
      {props.showSidebarToggle && (
        <Tip label="Open sidebar">
          <button
            className="icon-button"
            onClick={props.onToggleSidebar}
            aria-label="Open sidebar"
            data-sidebar-toggle
          >
            <PanelLeftOpen aria-hidden size={17} />
          </button>
        </Tip>
      )}

      {usesWorkspace && (
        <Popover.Root>
          <Popover.Trigger asChild>
            {/* The name says what the button shows, then what it does: a label
                of its own would hide the folder from a screen reader. */}
            <button
              className="topbar-workspace"
              aria-label={`${props.workspace?.name ?? "No workspace"}, ${props.branch ?? "no git"}. Switch workspace`}
            >
              <strong>{props.workspace?.name ?? "No workspace"}</strong>
              <span>
                <GitBranch aria-hidden size={11} />
                {props.branch ?? "no git"}
              </span>
              <ChevronDown aria-hidden size={13} />
            </button>
          </Popover.Trigger>
          <Popover.Portal>
            <Popover.Content className="workspace-menu" align="start" sideOffset={6}>
              <p>Workspaces</p>
              {byRecentUse(props.workspaces).map((item) => (
                <button
                  key={item.id}
                  className={item.id === props.workspace?.id ? "active" : ""}
                  onClick={() => props.onSelectWorkspace(item.id)}
                >
                  <FolderKanban aria-hidden size={14} />
                  <span>
                    <strong>{item.name}</strong>
                    <small>{item.path}</small>
                  </span>
                  {item.id === props.workspace?.id && <Check aria-hidden size={14} />}
                </button>
              ))}
              {!props.workspaces.length && (
                <p className="empty-sidebar">No workspaces registered yet.</p>
              )}
              <button onClick={props.onManageWorkspaces}>
                <FolderKanban aria-hidden size={14} />
                <span>
                  <strong>Add or manage folders…</strong>
                </span>
              </button>
            </Popover.Content>
          </Popover.Portal>
        </Popover.Root>
      )}

      {/* The new-task screen has no title here: its greeting is the page's heading. */}
      {props.project ? (
        <ProjectCrumbs
          project={props.project}
          conversationTitle={props.conversationTitle}
          untitled={untitled}
          projectPageOpen={props.projectPageOpen}
          onOpenProject={props.onOpenProject}
        />
      ) : props.conversationTitle === null ? null : (
        // The task's own name, as the window title would give it.
        <h1 className="topbar-title" title={props.conversationTitle?.trim() || untitled}>
          {props.mode === "research" && (
            <FlaskConical aria-label="Research" className="topbar-research-mark" size={14} />
          )}
          <span>{props.conversationTitle?.trim() || untitled}</span>
        </h1>
      )}

      <div className="topbar-meta">
        <button
          className="palette-hint"
          onClick={props.onOpenPalette}
          aria-label="Search: open the command palette"
        >
          <Search aria-hidden size={13} />
          <span>Search</span>
          <kbd>{props.paletteShortcut}</kbd>
        </button>
        {props.mode === "coding" && (
          <SandboxBadge onManage={props.onManageCommands ?? props.onManageWorkspaces} />
        )}
        <UsingAppChip />
        {props.taskCenter}
        {props.onOpenCodeMap && (
          <Tip label="Code map: how this codebase connects">
            <button
              className="icon-button"
              onClick={props.onOpenCodeMap}
              aria-label="Open the code map"
            >
              <Network aria-hidden size={16} />
            </button>
          </Tip>
        )}
        {props.onConversationSettings && (
          <Tip label={`${itemLabel} settings and export`}>
            <button
              className="icon-button"
              onClick={props.onConversationSettings}
              aria-label={`${itemLabel} settings`}
            >
              <SlidersHorizontal aria-hidden size={16} />
            </button>
          </Tip>
        )}
        <Tip
          label={
            props.artifactOpen
              ? "Hide steps, outputs and what is in use"
              : "Show steps, outputs and what is in use"
          }
        >
          <button
            className={`icon-button ${props.artifactOpen ? "active" : ""}`}
            onClick={props.onToggleArtifact}
            aria-label="Toggle the side panel"
            aria-pressed={props.artifactOpen}
          >
            <PanelRight aria-hidden size={16} />
          </button>
        </Tip>
      </div>
    </header>
  );
}
