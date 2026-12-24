import { useState } from "react";
import { backend } from "../../api/client";
import { useConfirm } from "../ConfirmDialog";
import { NumberRow, SelectRow, TextRow, ToggleRow, type DraftProps } from "./rows";

/** An address the backend can use; it checks the rest and says what it refused. */
function urlProblem(value: string): string | null {
  try {
    const { protocol } = new URL(value.trim());
    if (protocol === "http:" || protocol === "https:") return null;
  } catch {
    // Not an address yet: said below.
  }
  return "Enter a full address, such as http://127.0.0.1:6333.";
}

function prefixProblem(value: string): string | null {
  return /^[A-Za-z0-9_-]{1,100}$/.test(value.trim())
    ? null
    : "Use 1 to 100 letters, digits, _ or -.";
}

function modelProblem(value: string): string | null {
  return /^[A-Za-z0-9][A-Za-z0-9._/-]{0,299}$/.test(value.trim())
    ? null
    : "Enter a model name, such as BAAI/bge-small-en-v1.5.";
}

/**
 * History and audit retention, plus Memory.
 *
 * "Privacy & retention" and "Memory" both rendered all of this, so the
 * memory page opened on four retention rows and the switch it was named for
 * sat below them. `view` picks the part each entry is about; omitted, both.
 */
export function PrivacySection({
  draft,
  setDraft,
  view,
}: DraftProps & { view?: "privacy" | "memory" }) {
  const showPrivacy = view !== "memory";
  const showMemory = view !== "privacy";
  const confirm = useConfirm();
  const [apiKey, setApiKey] = useState("");
  const [memoryStatus, setMemoryStatus] = useState("");
  // The embedded store runs Qdrant against a directory under the app's own data
  // folder. There is no server to reach, so a URL and an API key are not merely
  // optional there — they are never read, and asking for them implies the
  // feature is waiting on them.
  const local = draft.memory.backend === "local";
  // Decided once: a server's address is why someone comes back here, and the
  // group must not close under the hand that switches it back to this computer.
  const [advancedOpen] = useState(!local);

  const patchPrivacy = (next: Partial<typeof draft.privacy>) =>
    setDraft({ ...draft, privacy: { ...draft.privacy, ...next } });
  const patchMemory = (next: Partial<typeof draft.memory>) =>
    setDraft({ ...draft, memory: { ...draft.memory, ...next } });

  /**
   * Older history is deleted the next time Flow loads after this is saved, so
   * a shorter limit is a deletion and asks like one.
   */
  async function changeHistoryLimit(history_retention_days: number): Promise<boolean> {
    if (
      history_retention_days < draft.privacy.history_retention_days &&
      !(await confirm({
        title: `Delete tasks and sessions older than ${history_retention_days} ${history_retention_days === 1 ? "day" : "days"}?`,
        body: "Anything not used for that long is deleted with its messages and outputs, now and from here on. Pinned ones are kept. This cannot be undone.",
        confirmLabel: "Delete older history",
        tone: "danger",
      }))
    ) {
      return false;
    }
    patchPrivacy({ history_retention_days });
    return true;
  }

  async function saveKey(clear = false) {
    if (
      clear &&
      !(await confirm({
        title: "Remove the Qdrant API key?",
        body: "Flow deletes its copy. Memory stops working until you store a key again, if the server needs one.",
        confirmLabel: "Remove key",
        tone: "danger",
      }))
    ) {
      return;
    }
    try {
      const settings = await backend.saveMemorySecret(apiKey.trim(), clear);
      setApiKey("");
      patchMemory({ api_key_configured: settings.memory.api_key_configured });
      setMemoryStatus(clear ? "Qdrant API key removed." : "Qdrant API key stored.");
    } catch (error) {
      setMemoryStatus(error instanceof Error ? error.message : String(error));
    }
  }

  async function testConnection() {
    setMemoryStatus("Testing… The first time, this also downloads the search model.");
    try {
      const result = await backend.testMemory();
      setMemoryStatus(
        result.healthy
          ? local
            ? "Memory works."
            : `Memory works, on ${result.url ?? "the Qdrant server"}.`
          : (result.error ?? "Memory is unavailable."),
      );
    } catch (error) {
      setMemoryStatus(error instanceof Error ? error.message : String(error));
    }
  }

  return (
    <div className="settings-stack">
      {showPrivacy && (
        <>
          <ToggleRow
            label="Keep task and session history"
            checked={draft.privacy.retain_history}
            onChange={(retain_history) => patchPrivacy({ retain_history })}
          />
          <p className="settings-hint">
            With this off, what you write and what Flow answers is not kept: a new task is gone when
            you leave it. Tasks you already have stay.
          </p>
          <NumberRow
            label="Delete tasks and sessions not used for (days)"
            value={draft.privacy.history_retention_days}
            min={1}
            max={3650}
            commit="blur"
            onChange={changeHistoryLimit}
          />
          <p className="settings-hint">Pinned tasks and sessions are kept until you delete them.</p>
          <ToggleRow
            label="Keep an audit log of what the agent does"
            checked={draft.privacy.audit_enabled}
            onChange={(audit_enabled) => patchPrivacy({ audit_enabled })}
          />
          <NumberRow
            label="Keep full tool output for (days)"
            value={draft.privacy.tool_output_retention_days ?? 7}
            min={1}
            max={90}
            commit="blur"
            onChange={(tool_output_retention_days) => patchPrivacy({ tool_output_retention_days })}
          />
          <NumberRow
            label="Keep the audit log for (days)"
            value={draft.privacy.audit_retention_days}
            min={1}
            max={3650}
            commit="blur"
            onChange={(audit_retention_days) => patchPrivacy({ audit_retention_days })}
          />
        </>
      )}

      {showMemory && (
        <div className="settings-subsection">
          <div className="settings-subsection-heading">
            <div>
              <strong>Memory</strong>
              <p>
                Lets Flow look up what was said in earlier tasks, and search the documents in your
                library. What it finds goes to the model that task uses.
              </p>
            </div>
            <ToggleRow
              label="Enabled"
              checked={draft.memory.enabled}
              onChange={(enabled) => patchMemory({ enabled })}
            />
          </div>
          <p className="settings-hint">
            {local
              ? "Kept on this computer. The first use downloads a small search model (about 130 MB)."
              : "Kept on the Qdrant server set under Advanced."}
          </p>
          <div className="card-actions">
            <button disabled={!draft.memory.enabled} onClick={() => void testConnection()}>
              Test memory
            </button>
          </div>
          {memoryStatus && (
            <p className="inline-status" role="status">
              {memoryStatus}
            </p>
          )}
          <details className="permission-overrides" open={advancedOpen}>
            <summary>Advanced</summary>
            <SelectRow
              label="Where memory is kept"
              value={draft.memory.backend}
              options={["local", "server"]}
              labels={{ local: "On this computer", server: "On a Qdrant server" }}
              onChange={(backend) => patchMemory({ backend: backend as "local" | "server" })}
            />
            {!local && (
              <TextRow
                label="Qdrant URL"
                value={draft.memory.url}
                onChange={(url) => patchMemory({ url })}
                check={urlProblem}
                mono
              />
            )}
            <TextRow
              label="Collection prefix"
              value={draft.memory.collection_prefix}
              onChange={(collection_prefix) => patchMemory({ collection_prefix })}
              check={prefixProblem}
              mono
            />
            <TextRow
              label="FastEmbed model"
              value={draft.memory.embedding_model}
              onChange={(embedding_model) => patchMemory({ embedding_model })}
              check={modelProblem}
              mono
            />
            <NumberRow
              label="Request timeout (seconds)"
              value={draft.memory.timeout_seconds}
              min={1}
              max={120}
              onChange={(timeout_seconds) => patchMemory({ timeout_seconds })}
            />
            {!local && (
              <>
                <label className="setting-row">
                  <span>
                    Qdrant API key {draft.memory.api_key_configured ? "· stored" : "· optional"}
                  </span>
                  <input
                    type="password"
                    autoComplete="new-password"
                    value={apiKey}
                    onChange={(event) => setApiKey(event.target.value)}
                  />
                </label>
                <div className="card-actions">
                  <button disabled={!apiKey.trim()} onClick={() => void saveKey(false)}>
                    Store key
                  </button>
                  {draft.memory.api_key_configured && (
                    <button onClick={() => void saveKey(true)}>Remove key</button>
                  )}
                </div>
              </>
            )}
          </details>
        </div>
      )}
    </div>
  );
}
