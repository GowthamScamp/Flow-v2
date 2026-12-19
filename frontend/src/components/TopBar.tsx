import * as Popover from "@radix-ui/react-popover";
import { sandboxTier } from "../lib/sandboxTier";
import { useSession } from "../store/session";
import { Tip } from "./Tip";
import {
  ArrowLeft,
  Check,
  ChevronDown,
  FolderClosed,
  FolderKanban,
  GitBranch,
  Network,
  PanelLeftOpen,
  PanelRight,
  Search,
  SlidersHorizontal,
} from "lucide-react";
import type { Bootstrap, PermissionMode } from "../api/types";
import { appModeOf } from "../lib/modeMemory";
import {
  ALL_PERMISSION_MODES,
  FULL_AUTO,
  PERMISSION_MODES,
  permissionLabel,
} from "../lib/permissionModes";
import { byRecentUse } from "../lib/recentWorkspaces";
import { ModeSwitcher } from "./ModeSwitcher";
import { UsingAppChip } from "./UsingAppChip";

type WorkspaceProfile = Bootstrap["workspaces"][number];

interface Props {
  workspaces: WorkspaceProfile[];
  workspace: WorkspaceProfile | undefined;
  branch: string | null;
  onSelectWorkspace: (id: string) => void;
  onManageWorkspaces: () => void;
  mode: string;
  permission: string;
  paletteShortcut: string;
  onOpenPalette: () => void;
  onToggleSidebar: () => void;
  showSidebarToggle: boolean;
  artifactOpen: boolean;
  onToggleArtifact: () => void;
  onBack: () => void;
  /** The Task Center's toolbar trigger, when the workbench mounts it here. */
  taskCenter?: React.ReactNode;
  /** Opens this conversation's own settings, once it exists. */
  onConversationSettings?: () => void;
  /** Switch this conversation's permission mode (coding conversations). */
  onPermissionChange?: (mode: PermissionMode) => void;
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
        aria-label={`${tier.label}: ${tier.detail} Open workspace settings.`}
        onClick={onManage}
      >
        {tier.label}
      </button>
    </Tip>
  );
}

export function TopBar(props: Props) {
  // Three kinds, not two. Collapsing "not research" to code badged every Work
  // task "code" and described it as exploring and editing a repository.
  const badge =
    props.mode === "research"
      ? { label: "research", hint: "This task searches, reads, and cites sources." }
      : props.mode === "work"
        ? {
            label: "work",
            hint: "A task: no workspace, commands, or file edits. It can search your document library.",
          }
        : { label: "code", hint: "This session explores, edits, runs, and verifies code." };
  // Only a coding conversation uses the workspace, so only it gets the folder
  // picker. A plain Work task also has no side-effecting tools, so its approval
  // posture described a setting that did nothing; research keeps it, since it
  // governs research's web access.
  const chat = props.mode === "work";
  const usesWorkspace = props.mode !== "work" && props.mode !== "research";
  /** "Task" in Work, "Session" in Code. */
  const itemLabel = appModeOf(props.mode) === "coding" ? "Session" : "Task";

  return (
    <header className={usesWorkspace ? "topbar topbar-with-workspace" : "topbar"}>
      <Tip label="Back to this mode's home">
        <button className="icon-button" onClick={props.onBack} aria-label="Back to mode home">
          <ArrowLeft aria-hidden size={17} />
        </button>
      </Tip>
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
            <button className="topbar-workspace" aria-label="Switch workspace">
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

      {props.project && (
        <ProjectCrumbs
          project={props.project}
          conversationTitle={props.conversationTitle}
          untitled={appModeOf(props.mode) === "coding" ? "New session" : "New task"}
          projectPageOpen={props.projectPageOpen}
          onOpenProject={props.onOpenProject}
        />
      )}

      {/* Read-only: mode is fixed when the conversation is created. */}
      <span className={`mode-badge ${badge.label}`} title={badge.hint}>
        {badge.label}
      </span>

      <div className="topbar-meta">
        <button
          className="palette-hint"
          onClick={props.onOpenPalette}
          aria-label="Open command palette"
        >
          <Search aria-hidden size={13} />
          <span>Search</span>
          <kbd>{props.paletteShortcut}</kbd>
        </button>
        {props.mode === "coding" && <SandboxBadge onManage={props.onManageWorkspaces} />}
        {!chat &&
          (props.onPermissionChange ? (
            <label className={`posture-picker posture-${props.permission}`}>
              <span className="sr-only">How the agent may act</span>
              <select
                value={props.permission}
                title={
                  ALL_PERMISSION_MODES.find((item) => item.id === props.permission)?.description
                }
                onChange={(event) =>
                  props.onPermissionChange?.(event.target.value as PermissionMode)
                }
              >
                {[
                  ...PERMISSION_MODES,
                  // Turned on in Settings; shown here only for one already using it.
                  ...(props.permission === FULL_AUTO.id ? [FULL_AUTO] : []),
                ].map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <span className={`posture posture-${props.permission}`}>
              {permissionLabel(props.permission)}
            </span>
          ))}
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
            chat
              ? props.artifactOpen
                ? "Hide document library"
                : "Show document library"
              : props.artifactOpen
                ? "Hide artifact panel"
                : "Show artifact panel"
          }
        >
          <button
            className={`icon-button ${props.artifactOpen ? "active" : ""}`}
            onClick={props.onToggleArtifact}
            aria-label="Toggle artifact panel"
            aria-pressed={props.artifactOpen}
          >
            <PanelRight aria-hidden size={16} />
          </button>
        </Tip>
      </div>
    </header>
  );
}
