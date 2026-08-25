import { useEffect, useState } from "react";
import { backend } from "../../api/client";
import type {
  Bootstrap,
  PermissionCapability,
  PermissionDecision,
  PermissionMap,
} from "../../api/types";
import { useConfirm } from "../ConfirmDialog";
import { SelectRow, ToggleRow } from "./rows";

export function PermissionSection({
  bootstrap,
  refresh,
}: {
  bootstrap: Bootstrap;
  refresh: () => Promise<void>;
}) {
  const [status, setStatus] = useState("");
  const confirm = useConfirm();
  const [defaults, setDefaults] = useState<PermissionMap>(
    bootstrap.settings.permissions.defaults
  );
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setDefaults(bootstrap.settings.permissions.defaults);
  }, [bootstrap.settings.updated_at]);

  async function saveDefaults() {
    setSaving(true);
    try {
      await backend.savePermissionSettings(defaults);
      setStatus("Global permission defaults saved. Active runs keep their existing snapshot.");
      await refresh();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      setSaving(false);
    }
  }

  async function update(id: string, value: Record<string, unknown>) {
    try {
      await backend.updateWorkspace(id, value);
      setStatus("Workspace override saved. Active runs keep their existing snapshot.");
      await refresh();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    }
  }

  async function changePermission(
    workspace: Bootstrap["workspaces"][number],
    permission_mode: string
  ): Promise<boolean> {
    if (
      permission_mode === "full" &&
      workspace.permission_mode !== "full" &&
      !(await confirm({
        title: `Enable full permissions for “${workspace.name}”?`,
        body: "open Friday stops asking for approval on most actions in this workspace. Hard policy blocks stay active.",
        confirmLabel: "Enable full permissions",
        tone: "danger",
      }))
    ) {
      return false;
    }
    void update(workspace.id, { permission_mode });
    return true;
  }

  async function changeExecution(
    workspace: Bootstrap["workspaces"][number],
    execution_profile: string
  ): Promise<boolean> {
    if (
      execution_profile === "trusted_host" &&
      workspace.execution_profile !== "trusted_host" &&
      !(await confirm({
        title: `Trust “${workspace.name}” for host execution?`,
        body: "Approved commands run directly on this computer, outside Docker. Only do this for a project you control.",
        confirmLabel: "Trust this workspace",
        tone: "danger",
      }))
    ) {
      return false;
    }
    void update(workspace.id, {
      execution_profile,
      trusted: execution_profile === "trusted_host",
    });
    return true;
  }

  return (
    <div className="settings-stack">
      <div className="safety-callout">
        <strong>Deterministic capability policy</strong>
        <p>
          Every agent action resolves to allow, ask, or deny. Workspace overrides
          take precedence over these global defaults, while hard security rules
          remain enforced.
        </p>
      </div>

      <article className="settings-card vertical">
        <header className="permission-card-head">
          <div>
            <strong>Global defaults</strong>
            <small>Used when a workspace has no explicit override.</small>
          </div>
          <button
            className="primary-action compact"
            disabled={saving}
            onClick={() => void saveDefaults()}
          >
            {saving ? "Saving…" : "Save defaults"}
          </button>
        </header>
        <div className="permission-grid">
          {CAPABILITIES.map((capability) => (
            <PermissionRow
              key={capability}
              label={CAPABILITY_LABELS[capability]}
              value={defaults[capability]}
              unavailable={UNAVAILABLE_CAPABILITIES.has(capability)}
              onChange={(decision) =>
                setDefaults({ ...defaults, [capability]: decision })
              }
            />
          ))}
        </div>
      </article>

      {bootstrap.workspaces.map((workspace) => (
        <article className="settings-card vertical" key={workspace.id}>
          <header className="permission-card-head">
            <div>
              <strong>{workspace.name}</strong>
              <small>Preset and advanced workspace overrides.</small>
            </div>
          </header>
          <SelectRow
            label="Permission preset"
            value={workspace.permission_mode}
            options={["supervised", "strict", "full"]}
            onChange={(permission_mode) =>
              changePermission(workspace, permission_mode)
            }
          />
          <SelectRow
            label="Execution profile"
            value={workspace.execution_profile}
            options={["no_exec", "docker", "trusted_host"]}
            onChange={(execution_profile) =>
              changeExecution(workspace, execution_profile)
            }
          />
          <ToggleRow
            label="Research tools in coding mode"
            checked={workspace.research_enabled}
            onChange={(research_enabled) =>
              void update(workspace.id, { research_enabled })
            }
          />
          <details className="permission-overrides">
            <summary>Advanced capability overrides</summary>
            <p>Inherit uses the global default shown above.</p>
            <div className="permission-grid">
              {CAPABILITIES.map((capability) => (
                <label className="permission-row" key={capability}>
                  <span>
                    {CAPABILITY_LABELS[capability]}
                    {UNAVAILABLE_CAPABILITIES.has(capability) ? " · unavailable" : ""}
                  </span>
                  <select
                    disabled={UNAVAILABLE_CAPABILITIES.has(capability)}
                    value={workspace.permission_overrides[capability] ?? "inherit"}
                    onChange={(event) => {
                      const permission_overrides = {
                        ...workspace.permission_overrides,
                      };
                      if (event.target.value === "inherit") {
                        delete permission_overrides[capability];
                      } else {
                        permission_overrides[capability] =
                          event.target.value as PermissionDecision;
                      }
                      void backend
                        .saveWorkspacePermissions(
                          workspace.id,
                          permission_overrides
                        )
                        .then(async () => {
                          setStatus(
                            "Workspace override saved. Active runs keep their existing snapshot."
                          );
                          await refresh();
                        })
                        .catch((error) =>
                          setStatus(
                            error instanceof Error ? error.message : String(error)
                          )
                        );
                    }}
                  >
                    <option value="inherit">Inherit</option>
                    <option value="allow">Allow</option>
                    <option value="ask">Ask</option>
                    <option value="deny">Deny</option>
                  </select>
                </label>
              ))}
            </div>
          </details>
        </article>
      ))}
      {status && <p className="inline-status">{status}</p>}
    </div>
  );
}

function PermissionRow({
  label,
  value,
  unavailable = false,
  onChange,
}: {
  label: string;
  value: PermissionDecision;
  unavailable?: boolean;
  onChange: (value: PermissionDecision) => void;
}) {
  return (
    <label className="permission-row">
      <span>{label}{unavailable ? " · unavailable" : ""}</span>
      <select
        disabled={unavailable}
        value={value}
        onChange={(event) => onChange(event.target.value as PermissionDecision)}
      >
        <option value="allow">Allow</option>
        <option value="ask">Ask</option>
        <option value="deny">Deny</option>
      </select>
    </label>
  );
}

/** Per-kind defaults for the "add search profile" form. */

const CAPABILITY_LABELS: Record<PermissionCapability, string> = {
  filesystem_read: "Read files",
  filesystem_write: "Write or create files",
  filesystem_delete: "Delete or move files",
  terminal_access: "Use terminal",
  shell_commands: "Run shell commands",
  code_execution: "Execute code and tests",
  package_installation: "Install packages",
  git_read: "Read Git status and history",
  git_write: "Change Git state",
  git_remote: "Use Git remotes or push",
  browser_automation: "Automate a browser",
  mcp_servers: "Invoke MCP servers",
  external_apis: "Access external networks",
  local_models: "Access local model runtimes",
};

const CAPABILITIES = Object.keys(CAPABILITY_LABELS) as PermissionCapability[];
const UNAVAILABLE_CAPABILITIES = new Set<PermissionCapability>([
  "terminal_access",
  "browser_automation",
  "mcp_servers",
]);
