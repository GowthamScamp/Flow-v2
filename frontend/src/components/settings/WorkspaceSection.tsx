import { useState } from "react";
import { backend } from "../../api/client";
import type { Bootstrap } from "../../api/types";
import { folderName, sameFolder } from "../../lib/folderPath";
import { ALL_PERMISSION_MODES } from "../../lib/permissionModes";
import { useConfirm } from "../ConfirmDialog";
import { EmptyState } from "../ui/StateViews";

/** Where a folder's commands run, as part of a sentence. */
const COMMANDS_RUN: Record<Bootstrap["workspaces"][number]["execution_profile"], string> = {
  no_exec: "Commands off",
  docker: "Commands run in Docker",
  trusted_host: "Commands run on this computer",
};

/** Project folders Flow knows about, and which one is active. */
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
  const [status, setStatus] = useState<{ ok: boolean; text: string } | null>(null);
  const [adding, setAdding] = useState(false);
  const confirm = useConfirm();
  const picker = window.flowDesktop?.selectWorkspace;

  async function add() {
    if (!picker) return;
    setStatus(null);
    setAdding(true);
    try {
      const path = await picker();
      if (!path) return;
      const platform = window.flowDesktop?.platform;
      const known = bootstrap.workspaces.find((item) => sameFolder(item.path, path, platform));
      if (known) {
        // The same folder twice is refused by the backend; what was wanted is
        // to work in it.
        await onSelect(known.id);
        setStatus({ ok: true, text: `“${known.name}” was already here. It is active now.` });
        return;
      }
      const workspace = await backend.createWorkspace({
        name: freeName(folderName(path) || "Workspace", bootstrap.workspaces),
        path,
        permission_mode: "supervised",
        execution_profile: "no_exec",
        trusted: false,
        research_enabled: false,
      });
      await refresh();
      await onSelect(workspace.id);
    } catch (error) {
      setStatus({ ok: false, text: error instanceof Error ? error.message : String(error) });
    } finally {
      setAdding(false);
    }
  }
  async function removeWorkspace(id: string) {
    const workspace = bootstrap.workspaces.find((item) => item.id === id);
    if (
      !(await confirm({
        title: `Remove “${workspace?.name ?? id}” from Flow?`,
        body: "Flow forgets the folder and its permissions. The files in it are left untouched.",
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
      setStatus({ ok: false, text: error instanceof Error ? error.message : String(error) });
    }
  }
  return (
    <div className="settings-stack">
      <p className="settings-hint">
        The folders Code works in. The active one is where a new session starts. What the agent may
        do in each is in Permissions &amp; sandbox.
      </p>
      {!bootstrap.workspaces.length && (
        <EmptyState
          title="No folders yet"
          detail="Add a project folder to let Code read and change its files."
        />
      )}
      {bootstrap.workspaces.map((workspace) => {
        const active = bootstrap.settings.selected_workspace_id === workspace.id;
        return (
          <article className={`settings-card ${active ? "selected" : ""}`} key={workspace.id}>
            <div className="settings-card-main">
              <span className="provider-badge workspace">⌑</span>
              <div>
                <strong>
                  {workspace.name}
                  {active ? " · active" : ""}
                </strong>
                <code>{workspace.path}</code>
                <small>
                  {ALL_PERMISSION_MODES.find((item) => item.id === workspace.permission_mode)
                    ?.label ?? workspace.permission_mode}{" "}
                  · {COMMANDS_RUN[workspace.execution_profile]}
                </small>
              </div>
            </div>
            <div className="card-actions">
              {!active && <button onClick={() => void onSelect(workspace.id)}>Use</button>}
              <button className="danger-link" onClick={() => void removeWorkspace(workspace.id)}>
                Remove
              </button>
            </div>
          </article>
        );
      })}
      {picker ? (
        <button className="add-card" disabled={adding} onClick={() => void add()}>
          ＋ Add a folder
        </button>
      ) : (
        <p className="settings-hint">Folders are added in the Flow desktop app.</p>
      )}
      {status && (
        <p className={`inline-status ${status.ok ? "" : "error"}`} role="status">
          {status.text}
        </p>
      )}
    </div>
  );
}

/** A name no other folder has: two projects may both be called "app". */
function freeName(name: string, taken: Bootstrap["workspaces"]): string {
  const names = new Set(taken.map((item) => item.name.toLowerCase()));
  if (!names.has(name.toLowerCase())) return name;
  let number = 2;
  while (names.has(`${name} ${number}`.toLowerCase())) number += 1;
  return `${name} ${number}`;
}
