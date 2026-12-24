import { useCallback, useEffect, useRef, useState } from "react";
import { LogIn, LogOut, Mail } from "lucide-react";
import { backend } from "../../api/client";
import type { Connector, ConnectorUpdateInput } from "../../api/types";
import { useConfirm } from "../ConfirmDialog";
import { ErrorState, Skeleton } from "../ui/StateViews";
import { ToggleRow } from "./rows";

function errorText(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}

const STATE_LABEL: Record<Connector["state"], string> = {
  needs_setup: "Needs an app id",
  signed_out: "Signed out",
  signed_in: "Signed in",
};

/**
 * The connectors built into Flow (Outlook, Teams): each one's app id, sign-in,
 * and its Use and Sending switches. They run inside Flow, so there is nothing
 * to install or check.
 */
export function ConnectorsList() {
  const [connectors, setConnectors] = useState<Connector[] | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      setConnectors(await backend.connectors());
    } catch (cause) {
      setError(errorText(cause));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const replace = (connector: Connector) =>
    setConnectors(
      (list) => list?.map((item) => (item.id === connector.id ? connector : item)) ?? null,
    );

  return (
    <section className="settings-subsection" aria-labelledby="connectors-heading">
      <div className="settings-subsection-heading">
        <div>
          <strong id="connectors-heading">Connectors</strong>
          <p>Built into Flow. Sign in once; Work uses them when a task needs your mail or chats.</p>
        </div>
      </div>
      {error ? (
        <ErrorState
          title="Could not load the connectors"
          detail={error}
          onRetry={() => void load()}
        />
      ) : connectors === null ? (
        <Skeleton rows={2} label="Loading the connectors" />
      ) : (
        connectors.map((connector) => (
          <ConnectorCard key={connector.id} connector={connector} onChanged={replace} />
        ))
      )}
    </section>
  );
}

type Busy = "idle" | "saving" | "signing-in";

export function ConnectorCard({
  connector,
  onChanged,
}: {
  connector: Connector;
  onChanged: (connector: Connector) => void;
}) {
  const confirm = useConfirm();
  const [busy, setBusy] = useState<Busy>("idle");
  const [status, setStatus] = useState("");
  const [clientId, setClientId] = useState(connector.client_id ?? "");
  const attempt = useRef(0);

  async function update(value: ConnectorUpdateInput, saved = "") {
    setBusy("saving");
    setStatus("");
    try {
      onChanged(await backend.updateConnector(connector.id, value));
      setStatus(saved);
    } catch (cause) {
      setStatus(`Could not save: ${errorText(cause)}`);
    } finally {
      setBusy("idle");
    }
  }

  async function signIn() {
    // Started again, only the newest sign-in's answer counts: Flow ended the
    // one before it.
    const mine = ++attempt.current;
    setBusy("signing-in");
    setStatus("");
    try {
      const result = await backend.signInConnector(connector.id);
      if (mine !== attempt.current) return;
      onChanged(result.connector);
      setStatus(result.ok ? result.message : result.message || "Signing in did not finish.");
    } catch (cause) {
      if (mine !== attempt.current) return;
      setStatus(`Signing in did not finish: ${errorText(cause)}`);
    } finally {
      if (mine === attempt.current) setBusy("idle");
    }
  }

  async function signOut() {
    if (
      !(await confirm({
        title: `Sign out of ${connector.name}?`,
        body: "Flow forgets its sign-in, and Work cannot use it until you sign in again.",
        confirmLabel: "Sign out",
        tone: "danger",
      }))
    ) {
      return;
    }
    setBusy("saving");
    setStatus("");
    try {
      onChanged(await backend.signOutConnector(connector.id));
    } catch (cause) {
      setStatus(`Could not sign out: ${errorText(cause)}`);
    } finally {
      setBusy("idle");
    }
  }

  const disabled = busy !== "idle";
  const trimmed = clientId.trim();
  const idChanged = trimmed !== (connector.client_id ?? "");
  const outward = connector.tools.filter((tool) => tool.acts_outward).length;

  return (
    <article
      className="settings-card vertical mcp-server"
      aria-labelledby={`connector-${connector.id}`}
    >
      <div className="settings-card-main">
        <span className="provider-badge">
          <Mail aria-hidden size={14} />
        </span>
        <div>
          <strong id={`connector-${connector.id}`}>{connector.name}</strong>
          <small>
            {connector.provider} · {STATE_LABEL[connector.state]}
            {connector.enabled ? "" : " · off"}
          </small>
          <p className="settings-hint">{connector.description}</p>
        </div>
      </div>

      {connector.message && (
        <p className={connector.state === "signed_in" ? "settings-hint" : "mcp-attention"}>
          {connector.message}
        </p>
      )}

      <details className="permission-overrides" open={connector.state === "needs_setup"}>
        <summary>App id</summary>
        <label className="setting-row">
          <span>
            {connector.provider} app (client) id, or set {connector.client_id_env} before Flow
            starts
          </span>
          <input
            value={clientId}
            disabled={disabled}
            spellCheck={false}
            autoComplete="off"
            placeholder="00000000-0000-0000-0000-000000000000"
            onChange={(event) => setClientId(event.target.value)}
          />
        </label>
        <div className="card-actions">
          <button
            type="button"
            disabled={disabled || !idChanged}
            onClick={() =>
              void update({ client_id: trimmed }, trimmed ? "App id saved." : "App id cleared.")
            }
          >
            Save app id
          </button>
        </div>
      </details>

      <div className="mcp-switches">
        <ToggleRow
          label={`Use ${connector.name} in Work`}
          checked={connector.enabled}
          onChange={(enabled) => void update({ enabled })}
        />
        <ToggleRow
          label="Sending"
          checked={connector.sending}
          onChange={(sending) => void update({ sending })}
        />
        <p className="settings-hint">
          Sending lets its tools that send, reply or change things run at all
          {outward ? ` (${outward} of ${connector.tools.length})` : ""}. Each one still asks you
          first.
        </p>
      </div>

      {busy === "signing-in" && (
        <p className="inline-status" role="status">
          Finish signing in in your browser… Flow waits up to five minutes.
        </p>
      )}

      <div className="card-actions">
        {connector.state === "signed_in" ? (
          <button type="button" disabled={disabled} onClick={() => void signOut()}>
            <LogOut aria-hidden size={12} />
            Sign out
          </button>
        ) : (
          <button
            type="button"
            className="primary-action"
            disabled={busy === "saving" || connector.state === "needs_setup"}
            onClick={() => void signIn()}
          >
            <LogIn aria-hidden size={13} />
            {busy === "signing-in" ? "Start again" : "Sign in"}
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
