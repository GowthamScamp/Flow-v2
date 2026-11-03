import { useEffect, useRef, useState } from "react";
import { backend } from "../../api/client";
import type {
  Bootstrap,
  PermissionCapability,
  PermissionDecision,
  PermissionMap,
  ToolPermissionMap,
  PermissionSettings,
} from "../../api/types";
import { ALL_PERMISSION_MODES } from "../../lib/permissionModes";
import { useConfirm } from "../ConfirmDialog";
import { NumberRow, SelectRow, ToggleRow } from "./rows";
import { useSession } from "../../store/session";

export function PermissionSection({
  bootstrap,
  refresh,
}: {
  bootstrap: Bootstrap;
  refresh: () => Promise<void>;
}) {
  const [status, setStatus] = useState("");
  const confirm = useConfirm();
  const [defaults, setDefaults] = useState<PermissionMap>(bootstrap.settings.permissions.defaults);
  const [saving, setSaving] = useState(false);
  const [tools, setTools] = useState<Omit<PermissionSettings, "defaults">>(
    bootstrap.settings.permissions,
  );
  const sessionId = useSession((state) => state.sessionId);
  const busy = useSession((state) => state.busy);
  const [sessionTools, setSessionTools] = useState<ToolPermissionMap>({});

  const settingsRef = useRef(bootstrap.settings);
  settingsRef.current = bootstrap.settings;

  useEffect(() => {
    setDefaults(settingsRef.current.permissions.defaults);
    setTools(settingsRef.current.permissions);
  }, [bootstrap.settings.updated_at]);

  useEffect(() => {
    let active = true;
    if (sessionId) {
      void backend
        .session(sessionId)
        .then((session) => {
          if (active) setSessionTools(session.permission?.session_tools ?? {});
        })
        .catch((error: unknown) => {
          if (active) setStatus(error instanceof Error ? error.message : String(error));
        });
    }
    return () => {
      active = false;
    };
  }, [sessionId]);

  async function saveDefaults() {
    setSaving(true);
    try {
      await backend.savePermissionSettings(defaults, tools);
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
    permission_mode: string,
  ): Promise<boolean> {
    if (
      permission_mode === "full" &&
      workspace.permission_mode !== "full" &&
      !(await confirm({
        title: `Turn on Full auto for “${workspace.name}”?`,
        body: "Flow stops asking for approval on most actions in this workspace. The built-in block list and any command allowlist stay active.",
        confirmLabel: "Turn on Full auto",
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
    execution_profile: string,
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
          Every agent action resolves to allow, ask, or deny. Workspace overrides take precedence
          over these global defaults, while hard security rules remain enforced.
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
              onChange={(decision) => setDefaults({ ...defaults, [capability]: decision })}
            />
          ))}
        </div>
      </article>

      <article className="settings-card vertical">
        <strong>Automatic checks and Full auto</strong>
        <ToggleRow
          label="Run the project's checks after the agent edits files, and let it fix failures"
          checked={tools.auto_verify ?? true}
          onChange={(auto_verify) => setTools({ ...tools, auto_verify })}
        />
        <NumberRow
          label="Fix-and-recheck rounds per turn"
          value={tools.auto_verify_rounds ?? 2}
          min={0}
          max={5}
          onChange={(auto_verify_rounds) => setTools({ ...tools, auto_verify_rounds })}
        />
        <label className="setting-row setting-row-stacked">
          <span>Full auto command allowlist (one command prefix per line)</span>
          <textarea
            rows={4}
            placeholder={"npm test\npytest\ngit status"}
            value={(tools.command_allowlist ?? []).join("\n")}
            onChange={(event) =>
              setTools({
                ...tools,
                command_allowlist: event.target.value
                  .split("\n")
                  .map((line) => line.trim())
                  .filter(Boolean)
                  .slice(0, 200),
              })
            }
          />
          <small>
            Empty: Full auto runs every command except the built-in block list (disk and boot tools,
            registry deletes, credential stores, downloads piped into a shell, recursive deletes
            outside the workspace). With entries: anything not listed asks first.
          </small>
        </label>
      </article>

      <article className="settings-card vertical">
        <strong>Tool permissions</strong>
        <p>
          Global → workspace → session. Denied capabilities and command policy remain enforced. Save
          defaults applies these edits.
        </p>
        <ToolPermissionRows
          values={tools.tool_overrides ?? {}}
          onChange={(tool_overrides) => setTools({ ...tools, tool_overrides })}
        />
        <NumberRow
          label="Timeout for tools other than commands (seconds)"
          value={tools.tool_timeout_seconds ?? 60}
          min={1}
          max={600}
          onChange={(tool_timeout_seconds) => setTools({ ...tools, tool_timeout_seconds })}
        />
        <NumberRow
          label="Approval timeout (seconds)"
          value={tools.approval_timeout_seconds ?? 600}
          min={10}
          max={3600}
          onChange={(approval_timeout_seconds) => setTools({ ...tools, approval_timeout_seconds })}
        />
      </article>

      {sessionId && (
        <article className="settings-card vertical">
          <strong>Current session tool overrides</strong>
          <ToolPermissionRows
            disabled={busy || saving}
            values={sessionTools}
            onChange={setSessionTools}
          />
          <button
            disabled={busy || saving}
            onClick={() => {
              setSaving(true);
              void backend
                .updateSession(sessionId, { tool_permissions: sessionTools })
                .then(async () => {
                  setStatus("Session overrides saved.");
                  useSession.getState().resumeSession(sessionId);
                  await refresh();
                })
                .catch((error: unknown) =>
                  setStatus(error instanceof Error ? error.message : String(error)),
                )
                .finally(() => setSaving(false));
            }}
          >
            Save session overrides
          </button>
          {busy && <p>Stop the active run before changing its permissions.</p>}
        </article>
      )}

      {bootstrap.workspaces.map((workspace) => (
        <article className="settings-card vertical" key={workspace.id}>
          <header className="permission-card-head">
            <div>
              <strong>{workspace.name}</strong>
              <small>Preset and advanced workspace overrides.</small>
            </div>
          </header>
          <SelectRow
            label="Permission mode"
            value={workspace.permission_mode}
            options={ALL_PERMISSION_MODES.map((item) => item.id)}
            labels={Object.fromEntries(ALL_PERMISSION_MODES.map((item) => [item.id, item.label]))}
            onChange={(permission_mode) => changePermission(workspace, permission_mode)}
          />
          <p className="permission-mode-help">
            {
              ALL_PERMISSION_MODES.find((item) => item.id === workspace.permission_mode)
                ?.description
            }
          </p>
          <label className="setting-row setting-row-stacked">
            <span>Checks to run after the agent edits (one command per line)</span>
            <textarea
              rows={3}
              placeholder="Detected automatically from package.json, pyproject.toml, Makefile…"
              value={(tools.verify_commands?.[workspace.id] ?? []).join("\n")}
              onChange={(event) => {
                const commands = event.target.value
                  .split("\n")
                  .map((line) => line.trim())
                  .filter(Boolean)
                  .slice(0, 10);
                const next = { ...tools.verify_commands };
                if (commands.length) next[workspace.id] = commands;
                else delete next[workspace.id];
                setTools({ ...tools, verify_commands: next });
              }}
            />
            <small>Save defaults applies these. Leave empty to use the detected checks.</small>
          </label>
          <label className="setting-row setting-row-stacked">
            <span>Commands that run without asking (one prefix per line)</span>
            <textarea
              rows={3}
              placeholder="Added when you choose Always allow in a review"
              value={(tools.workspace_commands?.[workspace.id] ?? []).join("\n")}
              onChange={(event) => {
                const commands = event.target.value
                  .split("\n")
                  .map((line) => line.trim())
                  .filter(Boolean)
                  .slice(0, 200);
                const next = { ...tools.workspace_commands };
                if (commands.length) next[workspace.id] = commands;
                else delete next[workspace.id];
                setTools({ ...tools, workspace_commands: next });
              }}
            />
            <small>
              Applies in Edit and Auto, from the next time a conversation opens. Destructive
              commands and secrets still ask. Save defaults applies these.
            </small>
          </label>
          <SelectRow
            label="Execution profile"
            value={workspace.execution_profile}
            options={["no_exec", "docker", "trusted_host"]}
            onChange={(execution_profile) => changeExecution(workspace, execution_profile)}
          />
          <ToggleRow
            label="Research tools in coding mode"
            checked={workspace.research_enabled}
            onChange={(research_enabled) => void update(workspace.id, { research_enabled })}
          />
          <details className="permission-overrides">
            <summary>Per-tool workspace overrides</summary>
            <ToolPermissionRows
              values={tools.workspace_tools?.[workspace.id] ?? {}}
              onChange={(overrides) =>
                setTools({
                  ...tools,
                  workspace_tools: { ...tools.workspace_tools, [workspace.id]: overrides },
                })
              }
            />
          </details>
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
                        permission_overrides[capability] = event.target.value as PermissionDecision;
                      }
                      void backend
                        .saveWorkspacePermissions(workspace.id, permission_overrides)
                        .then(async () => {
                          setStatus(
                            "Workspace override saved. Active runs keep their existing snapshot.",
                          );
                          await refresh();
                        })
                        .catch((error) =>
                          setStatus(error instanceof Error ? error.message : String(error)),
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
      <span>
        {label}
        {unavailable ? " · unavailable" : ""}
      </span>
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

const TOOL_NAMES = [
  "list_dir",
  "read_file",
  "search_code",
  "write_file",
  "edit_file",
  "run_command",
  "run_tests",
  "graph_query",
  "web_search",
  "fetch_page",
  "save_note",
  "synthesize",
  "search_documents",
  "recall_memory",
  "plan",
];

function ToolPermissionRows({
  values,
  onChange,
  disabled = false,
}: {
  values: ToolPermissionMap;
  onChange: (value: ToolPermissionMap) => void;
  disabled?: boolean;
}) {
  return (
    <div className="permission-grid">
      {TOOL_NAMES.map((name) => (
        <label className="permission-row" key={name}>
          <span>{name.replaceAll("_", " ")}</span>
          <select
            disabled={disabled}
            value={values[name] ?? "inherit"}
            onChange={(event) => {
              const next = { ...values };
              if (event.target.value === "inherit") delete next[name];
              else next[name] = event.target.value as PermissionDecision;
              onChange(next);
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
  );
}
