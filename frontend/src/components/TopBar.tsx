import * as Popover from "@radix-ui/react-popover";
import { Tip } from "./Tip";
import {
  ArrowLeft,
  Check,
  ChevronDown,
  FolderKanban,
  GitBranch,
  Menu,
  PanelRight,
  Search,
} from "lucide-react";
import type { Bootstrap } from "../api/types";

type WorkspaceProfile = Bootstrap["workspaces"][number];

interface Props {
  workspaces: WorkspaceProfile[];
  workspace: WorkspaceProfile | undefined;
  branch: string | null;
  onSelectWorkspace: (id: string) => void;
  onManageWorkspaces: () => void;
  mode: string;
  provider: string;
  healthy: boolean;
  connected: boolean;
  permission: string;
  usage: { context: number; budget: number } | null;
  paletteShortcut: string;
  onOpenPalette: () => void;
  onToggleSidebar: () => void;
  showSidebarToggle: boolean;
  artifactOpen: boolean;
  onToggleArtifact: () => void;
  onBack: () => void;
}

/**
 * The single row of run context: which folder, which conversation kind, which
 * model, and how much of the budget is gone. Everything here is either status
 * or a picker — no destructive control lives in the topbar.
 */
export function TopBar(props: Props) {
  const contextPercent = props.usage?.budget
    ? Math.min(100, Math.round((props.usage.context / props.usage.budget) * 100))
    : 0;
  // Three modes, not two. Collapsing "not research" to code badged every chat
  // conversation "code" and described it as exploring and editing a repository.
  const badge =
    props.mode === "research"
      ? { label: "research", hint: "This conversation searches, reads, and cites sources." }
      : props.mode === "chat"
        ? { label: "chat", hint: "This conversation has no workspace or tools." }
        : { label: "code", hint: "This conversation explores, edits, runs, and verifies code." };

  return (
    <header className="topbar">
      <Tip label="Back to workspaces">
        <button className="icon-button" onClick={props.onBack} aria-label="Back to mode home">
          <ArrowLeft aria-hidden size={17} />
        </button>
      </Tip>
      {props.showSidebarToggle && (
        <Tip label="Toggle sidebar">
          <button className="icon-button" onClick={props.onToggleSidebar} aria-label="Toggle sidebar">
            <Menu aria-hidden size={17} />
          </button>
        </Tip>
      )}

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
            {props.workspaces.map((item) => (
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

      {/* Read-only: mode is fixed when the conversation is created. */}
      <span className={`mode-badge ${badge.label}`} title={badge.hint}>
        {badge.label}
      </span>

      <div className="topbar-meta">
        <button className="palette-hint" onClick={props.onOpenPalette} aria-label="Open command palette">
          <Search aria-hidden size={13} />
          <span>Search</span>
          <kbd>{props.paletteShortcut}</kbd>
        </button>
        <span className={`health-dot ${props.connected && props.healthy ? "ok" : ""}`} />
        <span className="provider-label">{props.provider}</span>
        {props.usage && (
          <span
            className="context-meter"
            title={`${props.usage.context.toLocaleString()} of ${props.usage.budget.toLocaleString()} context tokens`}
          >
            <i style={{ width: `${contextPercent}%` }} />
            {contextPercent}%
          </span>
        )}
        <span className={`posture posture-${props.permission}`}>{props.permission}</span>
        <Tip label={props.artifactOpen ? "Hide artifact panel" : "Show artifact panel"}>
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
