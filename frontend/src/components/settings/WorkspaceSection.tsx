import { useState } from "react";
import { backend } from "../../api/client";
import type { Bootstrap } from "../../api/types";
import { useConfirm } from "../ConfirmDialog";

/** Project folders open Friday knows about, and which one is active. */
export function WorkspaceSection({
  bootstrap,
  refresh,
  onSelect,
  onRuntimeChange,
}: {
  bootstrap: Bootstrap;
  refresh: () => Promise<void>;
  onSelect: (id: string) => Promise<void>;
  onRuntimeChange: () => void;
}) {
  const [status, setStatus] = useState("");
  const confirm = useConfirm();
  async function add() {
    try {
      const path = await window.openFridayDesktop?.selectWorkspace();
      if (!path) {
        setStatus(
          window.openFridayDesktop
            ? "No folder selected."
            : "The native folder picker is available in the desktop app."
        );
        return;
      }
      const parts = path.split(/[\\/]/).filter(Boolean);
      const name = parts[parts.length - 1] || "Workspace";
      const workspace = await backend.createWorkspace({
        name,
        path,
        permission_mode: "supervised",
        execution_profile: "no_exec",
        trusted: false,
        research_enabled: false,
      });
      await refresh();
      await onSelect(workspace.id);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    }
  }
  async function removeWorkspace(id: string) {
    const workspace = bootstrap.workspaces.find((item) => item.id === id);
    if (
      !(await confirm({
        title: `Remove the workspace profile “${workspace?.name ?? id}”?`,
        body: "Only the profile is removed. The project files on disk are left untouched.",
        confirmLabel: "Remove",
        tone: "danger",
      }))
    ) {
      return;
    }
    const wasSelected = bootstrap.settings.selected_workspace_id === id;
    try {
      await backend.deleteWorkspace(id);
      await refresh();
      if (wasSelected) onRuntimeChange();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    }
  }
  return (
    <div className="settings-stack">
      {bootstrap.workspaces.map((workspace) => {
        const active = bootstrap.settings.selected_workspace_id === workspace.id;
        return (
          <article
            className={`settings-card ${active ? "selected" : ""}`}
            key={workspace.id}
          >
            <div className="settings-card-main">
              <span className="provider-badge workspace">⌑</span>
              <div>
                <strong>
                  {workspace.name}
                  {active ? " · active" : ""}
                </strong>
                <code>{workspace.path}</code>
                <small>
                  {workspace.permission_mode} · {workspace.execution_profile}
                </small>
              </div>
            </div>
            <div className="card-actions">
              {!active && (
                <button onClick={() => void onSelect(workspace.id)}>Use</button>
              )}
              <button
                className="danger-link"
                onClick={() => void removeWorkspace(workspace.id)}
              >
                Remove
              </button>
            </div>
          </article>
        );
      })}
      <button className="add-card" onClick={() => void add()}>
        ＋ Select another folder
      </button>
      {status && <p className="inline-status">{status}</p>}
    </div>
  );
}
