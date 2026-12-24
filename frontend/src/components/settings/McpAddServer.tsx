import { useState, type FormEvent } from "react";
import { Plus, X } from "lucide-react";
import { backend } from "../../api/client";
import type { McpServer, McpServerCreateInput } from "../../api/types";

/** "NAME=value" lines as a map; the first bad line, by number, when one is wrong. */
export function parseEnvLines(text: string): Record<string, string> | { error: string } {
  const env: Record<string, string> = {};
  const lines = text.split(/\r?\n/);
  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index].trim();
    if (!line) continue;
    const match = /^([A-Za-z_][A-Za-z0-9_]*)=(.*)$/.exec(line);
    if (!match) return { error: `Line ${index + 1}: write each one as NAME=value.` };
    env[match[1]] = match[2];
  }
  return env;
}

/** One argument per line, so an argument may contain spaces. */
export function parseArgs(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
}

/** https, or an address on this computer, as the backend has it. */
export function isServerAddress(url: URL): boolean {
  if (url.protocol === "https:") return true;
  return url.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
}

interface SecretRow {
  name: string;
  value: string;
}

/**
 * Add an MCP server: a program Flow starts (stdio) or one at an address
 * (https, or http on this computer: some apps run a server of their own).
 * Nothing runs yet; a stdio server's exact command line is shown for you to
 * read before its tools are checked.
 */
export function McpAddServer({
  onAdded,
  onCancel,
}: {
  onAdded: (server: McpServer) => void;
  onCancel: () => void;
}) {
  const [transport, setTransport] = useState<"stdio" | "http">("stdio");
  const [name, setName] = useState("");
  const [command, setCommand] = useState("");
  const [args, setArgs] = useState("");
  const [env, setEnv] = useState("");
  const [secrets, setSecrets] = useState<SecretRow[]>([]);
  const [url, setUrl] = useState("");
  const [clientId, setClientId] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    if (!name.trim()) return setError("Give the server a name.");
    let value: McpServerCreateInput;
    if (transport === "stdio") {
      if (!command.trim()) return setError("Say which program to run.");
      const parsedEnv = parseEnvLines(env);
      if ("error" in parsedEnv) return setError(`Environment: ${parsedEnv.error}`);
      const secretEnv: Record<string, string> = {};
      for (const row of secrets) {
        if (!row.name.trim() && !row.value) continue;
        if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(row.name.trim())) {
          return setError("A secret value needs a name made of letters, digits and _.");
        }
        secretEnv[row.name.trim()] = row.value;
      }
      value = {
        name: name.trim(),
        transport,
        command: command.trim(),
        args: parseArgs(args),
        env: parsedEnv,
        secret_env: secretEnv,
      };
    } else {
      let parsed: URL | null;
      try {
        parsed = new URL(url.trim());
      } catch {
        parsed = null;
      }
      if (!parsed || !isServerAddress(parsed)) {
        return setError(
          "The address starts with https://. A server on this computer may use http://localhost or http://127.0.0.1.",
        );
      }
      value = {
        name: name.trim(),
        transport,
        url: parsed.toString(),
        client_id: clientId.trim() || null,
      };
    }
    setBusy(true);
    try {
      onAdded(await backend.addMcpServer(value));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="settings-card form-card mcp-add" onSubmit={(event) => void submit(event)}>
      <fieldset className="mcp-transport">
        <legend>Where it runs</legend>
        <label>
          <input
            type="radio"
            name="mcp-transport"
            checked={transport === "stdio"}
            onChange={() => setTransport("stdio")}
          />
          On this computer (a program Flow starts)
        </label>
        <label>
          <input
            type="radio"
            name="mcp-transport"
            checked={transport === "http"}
            onChange={() => setTransport("http")}
          />
          At an address (https, or http on this computer)
        </label>
      </fieldset>
      <label className="setting-row">
        <span>Name</span>
        <input value={name} onChange={(event) => setName(event.target.value)} />
      </label>
      {transport === "stdio" ? (
        <>
          <label className="setting-row">
            <span>Program</span>
            <input
              className="mono"
              value={command}
              placeholder="npx"
              onChange={(event) => setCommand(event.target.value)}
            />
          </label>
          <label className="setting-row setting-row-stacked">
            <span>Arguments, one per line</span>
            <textarea
              className="mono"
              rows={3}
              value={args}
              onChange={(event) => setArgs(event.target.value)}
            />
          </label>
          <label className="setting-row setting-row-stacked">
            <span>Environment, NAME=value per line</span>
            <textarea
              className="mono"
              rows={2}
              value={env}
              onChange={(event) => setEnv(event.target.value)}
            />
          </label>
          <div className="mcp-secrets">
            <strong>Secret values</strong>
            <small>
              Kept in Windows Credential Manager and given to the program as environment values.
              Flow never shows them again.
            </small>
            {secrets.map((row, index) => (
              <div className="mcp-secret-row" key={index}>
                <input
                  className="mono"
                  aria-label={`Secret ${index + 1} name`}
                  placeholder="API_KEY"
                  value={row.name}
                  onChange={(event) =>
                    setSecrets(
                      secrets.map((item, at) =>
                        at === index ? { ...item, name: event.target.value } : item,
                      ),
                    )
                  }
                />
                <input
                  type="password"
                  autoComplete="new-password"
                  aria-label={`Secret ${index + 1} value`}
                  value={row.value}
                  onChange={(event) =>
                    setSecrets(
                      secrets.map((item, at) =>
                        at === index ? { ...item, value: event.target.value } : item,
                      ),
                    )
                  }
                />
                <button
                  type="button"
                  className="icon-button"
                  aria-label={`Remove secret ${index + 1}`}
                  onClick={() => setSecrets(secrets.filter((_, at) => at !== index))}
                >
                  <X aria-hidden size={14} />
                </button>
              </div>
            ))}
            <button
              type="button"
              className="quiet-action"
              onClick={() => setSecrets([...secrets, { name: "", value: "" }])}
            >
              <Plus aria-hidden size={12} />
              Add a secret value
            </button>
          </div>
        </>
      ) : (
        <>
          <label className="setting-row">
            <span>Address</span>
            <input
              className="mono"
              value={url}
              placeholder="https://"
              onChange={(event) => setUrl(event.target.value)}
            />
          </label>
          <label className="setting-row">
            <span>Sign-in client ID (optional)</span>
            <input
              className="mono"
              value={clientId}
              onChange={(event) => setClientId(event.target.value)}
            />
          </label>
        </>
      )}
      {error && (
        <p className="inline-status" role="alert">
          {error}
        </p>
      )}
      <div className="card-actions">
        <button type="button" className="quiet-action" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
        <button type="submit" className="primary-action" disabled={busy}>
          {busy ? "Adding…" : "Add"}
        </button>
      </div>
    </form>
  );
}
