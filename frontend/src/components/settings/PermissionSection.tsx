import { useEffect, useState } from "react";
import { backend } from "../../api/client";
import type {
  Bootstrap,
  PermissionCapability,
  PermissionDecision,
  PermissionSettings,
  ToolPermissionMap,
} from "../../api/types";
import { appModeOf, ITEM_NOUN, type AppMode } from "../../lib/modeMemory";
import { ALL_PERMISSION_MODES, EXECUTION_PROFILE_LABEL } from "../../lib/permissionModes";
import { useSession } from "../../store/session";
import { useConfirm } from "../ConfirmDialog";
import { LinesRow, NumberRow, SelectRow, ToggleRow, type DraftProps } from "./rows";

function errorText(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}

/** Most entries, and most characters in one, the backend keeps in each list. */
const COMMANDS = { maxLines: 200, maxLength: 200 };
const CHECKS = { maxLines: 10, maxLength: 500 };

/**
 * What the agent may do without asking, everywhere and in each folder.
 *
 * The general rules are part of the settings and save with them. A folder's
 * mode, where it runs commands and its own rules belong to the folder, and
 * save on it as they are chosen.
 */
export function PermissionSection({
  bootstrap,
  refresh,
  draft,
  setDraft,
}: DraftProps & {
  bootstrap: Bootstrap;
  refresh: () => Promise<void>;
}) {
  const confirm = useConfirm();
  const permissions = draft.permissions;
  const patch = (next: Partial<PermissionSettings>) =>
    setDraft({ ...draft, permissions: { ...permissions, ...next } });
  /** What saving one folder came to, said in that folder's card. */
  const [folderStatus, setFolderStatus] = useState<Record<string, { ok: boolean; text: string }>>(
    {},
  );

  const defaultMode =
    ALL_PERMISSION_MODES.find((item) => item.id === draft.default_permission_mode)?.label ?? "Edit";

  async function saveFolder(id: string, work: () => Promise<unknown>) {
    let result: { ok: boolean; text: string };
    try {
      await work();
      result = { ok: true, text: "Saved. It applies from the next time a session opens here." };
    } catch (cause) {
      result = { ok: false, text: `Not saved: ${errorText(cause)}` };
    }
    setFolderStatus((current) => ({ ...current, [id]: result }));
    // Also after a failure: the controls go back to what is really saved.
    await refresh();
  }

  async function changeMode(
    workspace: Bootstrap["workspaces"][number],
    permission_mode: string,
  ): Promise<boolean> {
    if (
      permission_mode === "full" &&
      workspace.permission_mode !== "full" &&
      !(await confirm({
        title: `Turn on Full auto for “${workspace.name}”?`,
        body: "Flow stops asking about most actions in this folder. It still asks about secrets, the network, anything outside the project and changes to Windows, but it cannot see into a script it writes and runs. Only Docker truly isolates commands.",
        confirmLabel: "Turn on Full auto",
        tone: "danger",
      }))
    ) {
      return false;
    }
    void saveFolder(workspace.id, () => backend.updateWorkspace(workspace.id, { permission_mode }));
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
        title: `Run commands from “${workspace.name}” on this computer?`,
        body: "Approved commands run directly on this computer, outside Docker. Only do this for a project you control.",
        confirmLabel: "Trust this folder",
        tone: "danger",
      }))
    ) {
      return false;
    }
    void saveFolder(workspace.id, () =>
      backend.updateWorkspace(workspace.id, {
        execution_profile,
        trusted: execution_profile === "trusted_host",
      }),
    );
    return true;
  }

  return (
    <div className="settings-stack">
      <div className="safety-callout">
        <strong>What Flow may do</strong>
        <p>
          Every action is allowed, asked about, or denied by the rules here. A folder&apos;s own
          rules come before the general ones. Protected files, credentials and dangerous commands
          stay blocked whatever you choose.
        </p>
      </div>

      <article className="settings-card vertical">
        <header className="permission-card-head">
          <div>
            <strong>General rules</strong>
            <small>
              For tasks in Work, and for Code in a folder on the {defaultMode} mode. A folder on
              another mode follows that mode instead.
            </small>
          </div>
        </header>
        <div className="permission-grid">
          {GENERAL_CAPABILITIES.map((capability) => (
            <DecisionRow
              key={capability}
              label={CAPABILITY_LABELS[capability]}
              choices={choicesFor(capability)}
              value={shownDecision(capability, permissions.defaults[capability])}
              onChange={(decision) =>
                patch({ defaults: { ...permissions.defaults, [capability]: decision } })
              }
            />
          ))}
        </div>
        <p className="settings-hint">
          The browser, connected apps and the apps on this computer always ask, except for what you
          allowed with “Always”. Choose Deny to switch one off.
        </p>
      </article>

      <article className="settings-card vertical">
        <strong>Automatic checks and Full auto</strong>
        <ToggleRow
          label="Run the project's checks after the agent edits files, and let it fix failures"
          checked={permissions.auto_verify ?? true}
          onChange={(auto_verify) => patch({ auto_verify })}
        />
        <NumberRow
          label="Fix-and-recheck rounds per turn"
          value={permissions.auto_verify_rounds ?? 2}
          min={0}
          max={5}
          onChange={(auto_verify_rounds) => patch({ auto_verify_rounds })}
        />
        <LinesRow
          label="Full auto command allowlist (one command prefix per line)"
          rows={4}
          {...COMMANDS}
          placeholder={"npm test\npytest\ngit status"}
          lines={permissions.command_allowlist ?? []}
          onChange={(command_allowlist) => patch({ command_allowlist })}
          hint="Empty: Full auto runs the project's commands without asking. Secrets, the network, anything outside the project and changes to Windows still ask, and a few commands (disk and boot tools, downloads piped into a shell) are always refused. With entries: anything not listed asks first."
        />
      </article>

      <article className="settings-card vertical">
        <strong>Single tools</strong>
        <p className="settings-hint">
          Decide for one tool instead of a whole kind of action. The folder&apos;s rule comes before
          this one, and an open task or session&apos;s own comes before both. Deny always wins.
        </p>
        <ToolRules
          summary="Rules for single tools, everywhere"
          values={permissions.tool_overrides ?? {}}
          onChange={(tool_overrides) => patch({ tool_overrides })}
        />
        <NumberRow
          label="Timeout for tools other than commands (seconds)"
          value={permissions.tool_timeout_seconds ?? 60}
          min={1}
          max={600}
          onChange={(tool_timeout_seconds) => patch({ tool_timeout_seconds })}
        />
        <NumberRow
          label="Approval timeout (seconds)"
          value={permissions.approval_timeout_seconds ?? 600}
          min={10}
          max={3600}
          onChange={(approval_timeout_seconds) => patch({ approval_timeout_seconds })}
        />
        <p className="settings-hint">
          An approval you do not answer in this time is skipped, and the agent is told.
        </p>
      </article>

      <OpenItemRules />

      {bootstrap.workspaces.map((workspace) => {
        const mode = ALL_PERMISSION_MODES.find((item) => item.id === workspace.permission_mode);
        const status = folderStatus[workspace.id];
        return (
          <article className="settings-card vertical" key={workspace.id}>
            <header className="permission-card-head">
              <div>
                <strong>{workspace.name}</strong>
                <small>{workspace.path}</small>
              </div>
            </header>
            <SelectRow
              label="Permission mode"
              value={workspace.permission_mode}
              options={ALL_PERMISSION_MODES.map((item) => item.id)}
              labels={Object.fromEntries(ALL_PERMISSION_MODES.map((item) => [item.id, item.label]))}
              onChange={(permission_mode) => changeMode(workspace, permission_mode)}
            />
            <p className="permission-mode-help">{mode?.description}</p>
            <SelectRow
              label="Where commands run"
              value={workspace.execution_profile}
              options={["no_exec", "docker", "trusted_host"]}
              labels={EXECUTION_PROFILE_LABEL}
              onChange={(execution_profile) => changeExecution(workspace, execution_profile)}
            />
            {status && (
              <p className={`inline-status ${status.ok ? "" : "error"}`} role="status">
                {status.text}
              </p>
            )}
            <LinesRow
              label="Checks to run after the agent edits (one command per line)"
              {...CHECKS}
              placeholder="Detected automatically from package.json, pyproject.toml, Makefile…"
              lines={permissions.verify_commands?.[workspace.id] ?? []}
              onChange={(lines) =>
                patch({
                  verify_commands: withLines(permissions.verify_commands, workspace.id, lines),
                })
              }
              hint="Leave empty to use the detected checks."
            />
            <LinesRow
              label="Commands that run without asking (one prefix per line)"
              {...COMMANDS}
              placeholder="Added when you choose Always allow in a review"
              lines={permissions.workspace_commands?.[workspace.id] ?? []}
              onChange={(lines) =>
                patch({
                  workspace_commands: withLines(
                    permissions.workspace_commands,
                    workspace.id,
                    lines,
                  ),
                })
              }
              hint="Applies in Edit and Auto, from the next time a session opens. Destructive commands and secrets still ask."
            />
            <ToolRules
              summary="Rules for single tools in this folder"
              mode="coding"
              values={permissions.workspace_tools?.[workspace.id] ?? {}}
              onChange={(overrides) =>
                patch({
                  workspace_tools: { ...permissions.workspace_tools, [workspace.id]: overrides },
                })
              }
            />
            <details className="permission-overrides">
              <summary>Rules for kinds of action in this folder</summary>
              <p>Follow the mode uses what the permission mode above says.</p>
              <div className="permission-grid">
                {FOLDER_CAPABILITIES.map((capability) => {
                  const own = workspace.permission_overrides[capability];
                  return (
                    <DecisionRow
                      key={capability}
                      label={CAPABILITY_LABELS[capability]}
                      choices={choicesFor(capability)}
                      inherit="Follow the mode"
                      value={own ? shownDecision(capability, own) : null}
                      onChange={(decision) => {
                        const overrides = { ...workspace.permission_overrides };
                        if (decision === null) delete overrides[capability];
                        else overrides[capability] = decision;
                        void saveFolder(workspace.id, () =>
                          backend.saveWorkspacePermissions(workspace.id, overrides),
                        );
                      }}
                    />
                  );
                })}
              </div>
            </details>
          </article>
        );
      })}
    </div>
  );
}

/** One folder's list in a map of them, dropped when it is empty. */
function withLines(
  map: Record<string, string[]> | undefined,
  id: string,
  lines: string[],
): Record<string, string[]> {
  const next = { ...map };
  if (lines.length) next[id] = lines;
  else delete next[id];
  return next;
}

/** The open task or session's own rules. They apply when it reconnects. */
function OpenItemRules() {
  const sessionId = useSession((state) => state.sessionId);
  const mode = useSession((state) => state.mode);
  const busy = useSession((state) => state.busy);
  const [rules, setRules] = useState<ToolPermissionMap>({});
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState<{ ok: boolean; text: string } | null>(null);
  const appMode = appModeOf(mode);
  const noun = ITEM_NOUN[appMode].one;

  useEffect(() => {
    if (!sessionId) return;
    let active = true;
    setStatus(null);
    void backend
      .session(sessionId)
      .then((session) => {
        if (active) setRules(session.permission?.session_tools ?? {});
      })
      .catch((cause: unknown) => {
        if (active) setStatus({ ok: false, text: errorText(cause) });
      });
    return () => {
      active = false;
    };
  }, [sessionId]);

  if (!sessionId) return null;

  async function save(next: ToolPermissionMap) {
    if (!sessionId) return;
    const before = rules;
    setRules(next);
    setSaving(true);
    try {
      await backend.updateSession(sessionId, { tool_permissions: next });
      setStatus({ ok: true, text: `Saved for this ${noun}.` });
      // Its rules are read when it connects.
      if (useSession.getState().sessionId === sessionId) {
        useSession.getState().resumeSession(sessionId);
      }
    } catch (cause) {
      setRules(before);
      setStatus({ ok: false, text: `Not saved: ${errorText(cause)}` });
    } finally {
      setSaving(false);
    }
  }

  return (
    <article className="settings-card vertical">
      <strong>The open {noun}</strong>
      <ToolRules
        summary={`Rules for single tools in this ${noun}`}
        mode={appMode}
        disabled={busy || saving}
        values={rules}
        onChange={(next) => void save(next)}
      />
      {busy && <p className="settings-hint">Stop the current run to change these.</p>}
      {status && (
        <p className={`inline-status ${status.ok ? "" : "error"}`} role="status">
          {status.text}
        </p>
      )}
    </article>
  );
}

const DECISION_LABEL: Record<PermissionDecision, string> = {
  allow: "Allow",
  ask: "Ask",
  deny: "Deny",
};
const ALL_DECISIONS: readonly PermissionDecision[] = ["allow", "ask", "deny"];

/** Allow, Ask or Deny for one thing; with `inherit`, also "leave it to the rule above". */
function DecisionRow({
  label,
  value,
  choices = ALL_DECISIONS,
  inherit,
  disabled = false,
  onChange,
}: {
  label: string;
  value: PermissionDecision | null;
  choices?: readonly PermissionDecision[];
  inherit?: string;
  disabled?: boolean;
  onChange: (value: PermissionDecision | null) => void;
}) {
  return (
    <label className="permission-row">
      <span>{label}</span>
      <select
        disabled={disabled}
        value={value ?? ""}
        onChange={(event) => onChange((event.target.value || null) as PermissionDecision | null)}
      >
        {inherit && <option value="">{inherit}</option>}
        {choices.map((choice) => (
          <option key={choice} value={choice}>
            {DECISION_LABEL[choice]}
          </option>
        ))}
      </select>
    </label>
  );
}

const CAPABILITY_LABELS: Record<PermissionCapability, string> = {
  filesystem_read: "Read files",
  filesystem_write: "Create and change files",
  filesystem_delete: "Delete or move files",
  shell_commands: "Run commands",
  code_execution: "Run the project's tests",
  package_installation: "Install packages",
  git_read: "Read Git status and history",
  git_write: "Commit and branch in Git",
  git_remote: "Push and pull with Git",
  external_apis: "Search and read the web",
  browser_automation: "Use Flow's browser",
  mcp_servers: "Use connected apps",
  computer_use: "Use the apps on this computer",
  terminal_access: "Your own Shell in Code",
  local_models: "Use local models",
};

/**
 * The kinds of action the general rules decide. Each is enforced: by the tool
 * registry, by the command rules for deletes, installs and Git remotes, or, for
 * the person's own Shell, by the terminal (terminal.py). `local_models` is left
 * out because a choice here would do nothing: no tool asks for it.
 */
const GENERAL_CAPABILITIES: readonly PermissionCapability[] = [
  "filesystem_read",
  "filesystem_write",
  "filesystem_delete",
  "shell_commands",
  "code_execution",
  "package_installation",
  "git_read",
  "git_write",
  "git_remote",
  "external_apis",
  "browser_automation",
  "mcp_servers",
  "computer_use",
  "terminal_access",
];

/** Work's own tools (the browser, connected and computer apps) are not in Code. */
const FOLDER_CAPABILITIES: readonly PermissionCapability[] = GENERAL_CAPABILITIES.filter(
  (item) => item !== "browser_automation" && item !== "mcp_servers" && item !== "computer_use",
);

/** These ask in their own way (each site, app or send), so Allow would promise more than it does. */
const ALWAYS_ASK = new Set<PermissionCapability>([
  "browser_automation",
  "mcp_servers",
  "computer_use",
]);

function choicesFor(capability: PermissionCapability): readonly PermissionDecision[] {
  if (ALWAYS_ASK.has(capability)) return ["ask", "deny"];
  // You type in the Shell yourself: it is there or it is not.
  if (capability === "terminal_access") return ["allow", "deny"];
  return ALL_DECISIONS;
}

/** A saved decision as one of the choices offered for it. */
function shownDecision(
  capability: PermissionCapability,
  decision: PermissionDecision,
): PermissionDecision {
  if (decision === "deny") return "deny";
  if (ALWAYS_ASK.has(capability)) return "ask";
  if (capability === "terminal_access") return "allow";
  return decision;
}

interface ToolInfo {
  name: string;
  label: string;
  /** A former name a saved rule may still use. */
  formerly?: string;
}

/** Every tool the agent has, by what it is for, and the modes that offer it. */
const TOOL_GROUPS: readonly { title: string; modes: readonly AppMode[]; tools: ToolInfo[] }[] = [
  {
    title: "Files and code",
    modes: ["coding"],
    tools: [
      { name: "list_dir", label: "List a folder" },
      { name: "read_file", label: "Read a file" },
      { name: "glob", label: "Find files by name" },
      { name: "grep", label: "Search inside files", formerly: "search_code" },
      { name: "graph_query", label: "Ask the code graph", formerly: "code_graph" },
      { name: "write_file", label: "Write a file" },
      { name: "edit_file", label: "Edit a file" },
      { name: "git", label: "Git" },
      { name: "run_command", label: "Run a command" },
      { name: "command_status", label: "Check on a running command" },
      { name: "run_tests", label: "Run tests" },
      { name: "plan", label: "Update the plan", formerly: "todo" },
    ],
  },
  {
    title: "Web",
    modes: ["coding", "work"],
    tools: [
      { name: "web_search", label: "Search the web" },
      { name: "fetch_page", label: "Read a web page" },
    ],
  },
  {
    title: "Documents and memory",
    modes: ["work"],
    tools: [
      { name: "search_documents", label: "Search your library" },
      { name: "recall_memory", label: "Search earlier tasks and sessions" },
      { name: "office_read", label: "Read an Office or PDF file" },
      { name: "office_write", label: "Write an Office file" },
      { name: "office_edit", label: "Edit a Word file" },
      { name: "use_skill", label: "Use a skill" },
      { name: "read_skill_file", label: "Read a skill's file" },
    ],
  },
  {
    title: "Browser and apps",
    modes: ["work"],
    tools: [
      { name: "browser_open", label: "Open a page in Flow's browser" },
      { name: "browser_look", label: "Look at the page" },
      { name: "browser_act", label: "Click and type on the page" },
      { name: "find_tools", label: "Find a connected app's tools" },
      { name: "use_tool", label: "Use a connected app" },
      { name: "computer_apps", label: "List the open windows" },
      { name: "computer_look", label: "Look at a window" },
      { name: "computer_act", label: "Click and type in a window" },
    ],
  },
];

function ruleFor(values: ToolPermissionMap, tool: ToolInfo): PermissionDecision | null {
  return values[tool.name] ?? (tool.formerly ? values[tool.formerly] : undefined) ?? null;
}

/** Rules for single tools, folded away: most people never need one. */
function ToolRules({
  summary,
  values,
  onChange,
  mode,
  disabled = false,
}: {
  summary: string;
  values: ToolPermissionMap;
  onChange: (value: ToolPermissionMap) => void;
  /** Only the tools this mode has. */
  mode?: AppMode;
  disabled?: boolean;
}) {
  const groups = TOOL_GROUPS.filter((group) => !mode || group.modes.includes(mode));
  const count = groups
    .flatMap((group) => group.tools)
    .filter((tool) => ruleFor(values, tool) !== null).length;

  return (
    <details className="permission-overrides">
      <summary>
        {summary}
        {count > 0 ? ` · ${count} set` : ""}
      </summary>
      {groups.map((group) => (
        <fieldset className="permission-group" key={group.title}>
          <legend>{group.title}</legend>
          <div className="permission-grid">
            {group.tools.map((tool) => (
              <DecisionRow
                key={tool.name}
                label={tool.label}
                inherit="No rule"
                disabled={disabled}
                value={ruleFor(values, tool)}
                onChange={(decision) => {
                  const next = { ...values };
                  // One name from now on, so an old rule cannot linger.
                  if (tool.formerly) delete next[tool.formerly];
                  if (decision === null) delete next[tool.name];
                  else next[tool.name] = decision;
                  onChange(next);
                }}
              />
            ))}
          </div>
        </fieldset>
      ))}
    </details>
  );
}
