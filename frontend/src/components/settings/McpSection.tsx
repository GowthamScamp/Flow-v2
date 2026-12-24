import { useCallback, useEffect, useRef, useState } from "react";
import { Globe, LogIn, Plug, RefreshCw, TerminalSquare } from "lucide-react";
import { backend } from "../../api/client";
import type { McpDiscovery, McpPermission, McpServer } from "../../api/types";
import { useConfirm } from "../ConfirmDialog";
import { EmptyState, ErrorState, Skeleton } from "../ui/StateViews";
import { ConnectorsList } from "./ConnectorsList";
import { McpAddServer } from "./McpAddServer";
import { McpReview } from "./McpReview";
import { ToggleRow, type DraftProps } from "./rows";
import { SkillsList } from "./SkillsList";

function errorText(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}

/**
 * Settings → Extensions → Apps & connectors (MCP): the master switch, each
 * server the user added with its tools, adding one, the connectors built into
 * Flow (Outlook, Teams), which are listed on their own, and the skills.
 */
export function McpSection({ draft, setDraft }: DraftProps) {
  const [servers, setServers] = useState<McpServer[] | null>(null);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(false);
  const [fresh, setFresh] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError("");
    try {
      // Built-in connectors are set up in their own list below.
      setServers((await backend.mcpServers()).filter((server) => server.transport !== "builtin"));
    } catch (cause) {
      setError(errorText(cause));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const replace = (server: McpServer) =>
    setServers((list) => list?.map((item) => (item.id === server.id ? server : item)) ?? null);

  return (
    <div className="settings-stack">
      <ToggleRow
        label="Use apps and connectors (MCP)"
        checked={draft.apps.mcp}
        onChange={(mcp) => setDraft({ ...draft, apps: { ...draft.apps, mcp } })}
      />
      <p className="settings-hint">
        Each server below adds tools Flow can use in Work. Turning this off stops every server at
        once. A server starts only when a task needs one of its tools.
      </p>

      {error ? (
        <ErrorState title="Could not load the servers" detail={error} onRetry={() => void load()} />
      ) : servers === null ? (
        <Skeleton rows={2} label="Loading the servers" />
      ) : servers.length === 0 && !adding ? (
        <EmptyState
          title="No servers yet"
          detail="Add one to give Flow more tools: a program on this computer, or a remote server."
        />
      ) : (
        servers.map((server) => (
          <McpServerCard
            key={server.id}
            server={server}
            confirmFirst={server.id === fresh}
            onChanged={replace}
            onRemoved={() => {
              setServers((list) => list?.filter((item) => item.id !== server.id) ?? null);
            }}
          />
        ))
      )}

      {adding ? (
        <McpAddServer
          onCancel={() => setAdding(false)}
          onAdded={(server) => {
            setAdding(false);
            setServers((list) => [...(list ?? []), server]);
            setFresh(server.id);
          }}
        />
      ) : (
        <button type="button" className="add-card" onClick={() => setAdding(true)}>
          ＋ Add a server
        </button>
      )}

      <ConnectorsList />
      <SkillsList />
    </div>
  );
}

type Phase =
  | { kind: "idle" }
  | { kind: "confirm" }
  | { kind: "checking" }
  | { kind: "signing-in" }
  | { kind: "result"; discovery: McpDiscovery }
  | { kind: "failed"; message: string };

const TRANSPORT_LABEL: Record<McpServer["transport"], string> = {
  stdio: "Runs on this computer",
  http: "Remote",
  builtin: "Built in",
};

/** Why a check failed; the lines after the first are the program's own. */
function Reason({ message }: { message: string }) {
  const [reason, ...said] = message.split("\n");
  return (
    <>
      {reason}
      {said.map((line, index) => (
        <code key={index}>{line}</code>
      ))}
    </>
  );
}

/** One server: its switches, its tools, and checking them again. */
export function McpServerCard({
  server,
  confirmFirst = false,
  onChanged,
  onRemoved,
}: {
  server: McpServer;
  /** Just added: show the command line to confirm before the first check. */
  confirmFirst?: boolean;
  onChanged: (server: McpServer) => void;
  onRemoved: () => void;
}) {
  const confirm = useConfirm();
  const stdio = server.transport === "stdio";
  const [phase, setPhase] = useState<Phase>(
    confirmFirst && stdio ? { kind: "confirm" } : { kind: "idle" },
  );
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState("");
  const attempt = useRef(0);

  async function check() {
    setStatus("");
    setPhase({ kind: "checking" });
    try {
      const discovery = await backend.discoverMcpServer(server.id);
      if (discovery.sign_in_required || discovery.ok) setPhase({ kind: "result", discovery });
      else setPhase({ kind: "failed", message: discovery.message || "The check failed." });
    } catch (cause) {
      setPhase({ kind: "failed", message: errorText(cause) });
    }
  }

  async function signIn() {
    // Started again, only the newest sign-in's answer counts: Flow ended the
    // one before it.
    const mine = ++attempt.current;
    setPhase({ kind: "signing-in" });
    try {
      const result = await backend.signInMcpServer(server.id);
      if (mine !== attempt.current) return;
      if (!result.ok) {
        setPhase({ kind: "failed", message: result.message || "Signing in did not finish." });
        return;
      }
      // Signed in: look again, now that the server will answer.
      await check();
    } catch (cause) {
      if (mine !== attempt.current) return;
      setPhase({ kind: "failed", message: errorText(cause) });
    }
  }

  async function accept(discovery: McpDiscovery, permissions: Record<string, McpPermission>) {
    setSaving(true);
    try {
      const updated = await backend.reviewMcpServer(server.id, {
        pins: discovery.pins ?? {},
        permissions,
      });
      onChanged(updated);
      setPhase({ kind: "idle" });
      setStatus("Saved. Flow uses these tools from the next task.");
    } catch (cause) {
      setStatus(`Could not save: ${errorText(cause)}`);
    } finally {
      setSaving(false);
    }
  }

  async function update(value: Parameters<typeof backend.updateMcpServer>[1]) {
    setSaving(true);
    setStatus("");
    try {
      onChanged(await backend.updateMcpServer(server.id, value));
    } catch (cause) {
      setStatus(`Could not save: ${errorText(cause)}`);
    } finally {
      setSaving(false);
    }
  }

  async function remove() {
    if (
      !(await confirm({
        title: `Remove “${server.name}”?`,
        body: "Flow stops using its tools and forgets its secret values. You can add it again later.",
        confirmLabel: "Remove",
        tone: "danger",
      }))
    ) {
      return;
    }
    try {
      await backend.deleteMcpServer(server.id);
      onRemoved();
    } catch (cause) {
      setStatus(`Could not remove it: ${errorText(cause)}`);
    }
  }

  const startCheck = () => (stdio ? setPhase({ kind: "confirm" }) : void check());
  const busy = phase.kind === "checking" || phase.kind === "signing-in" || saving;
  const Icon =
    server.transport === "http" ? Globe : server.transport === "stdio" ? TerminalSquare : Plug;

  return (
    <article className="settings-card vertical mcp-server" aria-labelledby={`mcp-${server.id}`}>
      <div className="settings-card-main">
        <span className="provider-badge">
          <Icon aria-hidden size={14} />
        </span>
        <div>
          <strong id={`mcp-${server.id}`}>{server.name}</strong>
          <small>
            {TRANSPORT_LABEL[server.transport]}
            {server.transport === "http" && server.url ? ` · ${server.url}` : ""} ·{" "}
            {server.tools.length} tool{server.tools.length === 1 ? "" : "s"}
            {server.checked_at ? "" : " · not checked yet"}
            {server.enabled ? "" : " · off"}
          </small>
          {stdio && <code>{server.command_line}</code>}
        </div>
      </div>

      <div className="mcp-switches">
        <ToggleRow
          label="Use this server"
          checked={server.enabled}
          onChange={(enabled) => void update({ enabled })}
        />
        <ToggleRow
          label="Sending"
          checked={server.sending}
          onChange={(sending) => void update({ sending })}
        />
        <p className="settings-hint">
          Sending lets its tools that send or change things outside Flow run at all. Each one still
          asks you first.
        </p>
      </div>

      {server.review_needed && phase.kind === "idle" && (
        <p className="mcp-attention" role="status">
          This server changed since you approved it. Its tools are paused until you review them.
        </p>
      )}

      {phase.kind === "confirm" && (
        <div className="mcp-confirm" role="group" aria-label="Confirm the command">
          <strong>Flow will run exactly this:</strong>
          <code>{server.command_line}</code>
          <small>Check only a program you trust: it runs with your permissions.</small>
          <div className="card-actions">
            <button
              type="button"
              className="quiet-action"
              onClick={() => setPhase({ kind: "idle" })}
            >
              Not now
            </button>
            <button type="button" className="primary-action" onClick={() => void check()}>
              Run it and check its tools
            </button>
          </div>
        </div>
      )}

      {phase.kind === "checking" && (
        <p className="inline-status" role="status">
          Checking its tools…{stdio && " A first start can take more than a minute."}
        </p>
      )}

      {phase.kind === "signing-in" && (
        <>
          <p className="inline-status" role="status">
            Finish signing in in your browser… Flow waits up to five minutes.
          </p>
          <div className="card-actions">
            <button type="button" onClick={() => void signIn()}>
              <LogIn aria-hidden size={13} />
              Start again
            </button>
          </div>
        </>
      )}

      {phase.kind === "failed" && (
        <ErrorState
          title="The check did not finish"
          detail={<Reason message={phase.message} />}
          onRetry={startCheck}
        />
      )}

      {phase.kind === "result" && phase.discovery.sign_in_required && (
        <div className="mcp-confirm" role="group" aria-label="Sign in">
          <strong>{server.name} needs you to sign in.</strong>
          <small>
            {phase.discovery.message ||
              "Flow opens the sign-in page in your browser and keeps the result in Windows Credential Manager."}
          </small>
          <div className="card-actions">
            <button type="button" className="primary-action" onClick={() => void signIn()}>
              <LogIn aria-hidden size={13} />
              Sign in
            </button>
          </div>
        </div>
      )}

      {phase.kind === "result" && !phase.discovery.sign_in_required && (
        <McpReview
          discovery={phase.discovery}
          busy={saving}
          onCancel={() => setPhase({ kind: "idle" })}
          onAccept={(permissions) => void accept(phase.discovery, permissions)}
        />
      )}

      {phase.kind === "idle" && server.tools.length > 0 && (
        <ul className="mcp-tools">
          {server.tools.map((tool) => (
            <li key={tool.name} className="mcp-tool">
              <div className="mcp-tool-text">
                <strong>
                  {tool.title || tool.name}
                  {tool.acts_outward && <span className="mcp-outward">Sends or changes</span>}
                </strong>
                <small>{tool.description || "No description."}</small>
              </div>
              <label className="mcp-permission">
                <span className="sr-only">What {tool.title || tool.name} may do</span>
                <select
                  value={tool.permission}
                  disabled={saving}
                  onChange={(event) =>
                    void update({
                      permissions: { [tool.name]: event.target.value as McpPermission },
                    })
                  }
                >
                  <option value="always">Always</option>
                  <option value="ask">Ask</option>
                  <option value="block">Block</option>
                </select>
              </label>
            </li>
          ))}
        </ul>
      )}

      <div className="card-actions">
        {phase.kind === "idle" && (
          <button type="button" disabled={busy} onClick={startCheck}>
            <RefreshCw aria-hidden size={12} />
            {server.review_needed ? "Review changes" : "Check its tools"}
          </button>
        )}
        {server.transport !== "builtin" && (
          <button
            type="button"
            className="danger-link"
            disabled={busy}
            onClick={() => void remove()}
          >
            Remove
          </button>
        )}
      </div>
      {status && (
        <p className="inline-status" role="status">
          {status}
        </p>
      )}
    </article>
  );
}
