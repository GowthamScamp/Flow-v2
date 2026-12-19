import { useState } from "react";
import { backend } from "../../api/client";
import { NumberRow, SelectRow, TextRow, ToggleRow, type DraftProps } from "./rows";

/**
 * History and audit retention, plus the semantic-memory store.
 *
 * "Privacy & retention" and "Vector memory" both rendered all of this, so the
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
  const [apiKey, setApiKey] = useState("");
  const [memoryStatus, setMemoryStatus] = useState("");
  // The embedded store runs Qdrant against a directory under the app's own data
  // folder. There is no server to reach, so a URL and an API key are not merely
  // optional there — they are never read, and asking for them implies the
  // feature is waiting on them.
  const local = draft.memory.backend === "local";

  const patchPrivacy = (next: Partial<typeof draft.privacy>) =>
    setDraft({ ...draft, privacy: { ...draft.privacy, ...next } });
  const patchMemory = (next: Partial<typeof draft.memory>) =>
    setDraft({ ...draft, memory: { ...draft.memory, ...next } });

  async function saveKey(clear = false) {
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
    setMemoryStatus(
      local ? "Opening the embedded store and loading FastEmbed…" : "Testing Qdrant and FastEmbed…",
    );
    try {
      const result = await backend.testMemory();
      setMemoryStatus(
        result.healthy
          ? `Ready at ${result.url ?? (local ? "the embedded store" : "Qdrant")}.`
          : (result.error ?? "Semantic memory is unavailable."),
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
          <NumberRow
            label="History retention (days)"
            value={draft.privacy.history_retention_days}
            min={1}
            max={3650}
            onChange={(history_retention_days) => patchPrivacy({ history_retention_days })}
          />
          <ToggleRow
            label="Write security audit"
            checked={draft.privacy.audit_enabled}
            onChange={(audit_enabled) => patchPrivacy({ audit_enabled })}
          />
          <NumberRow
            label="Tool output retention (days)"
            value={draft.privacy.tool_output_retention_days ?? 7}
            min={1}
            max={90}
            onChange={(tool_output_retention_days) => patchPrivacy({ tool_output_retention_days })}
          />
          <NumberRow
            label="Audit retention (days)"
            value={draft.privacy.audit_retention_days}
            min={1}
            max={3650}
            onChange={(audit_retention_days) => patchPrivacy({ audit_retention_days })}
          />
        </>
      )}

      {showMemory && (
        <div className="settings-subsection">
          <div className="settings-subsection-heading">
            <div>
              <strong>Semantic memory</strong>
              <p>
                Qdrant is the only vector database, and it powers both recall and Work's document
                library. Tasks and sessions are stored in SQLite.
              </p>
            </div>
            <ToggleRow
              label="Enabled"
              checked={draft.memory.enabled}
              onChange={(enabled) => patchMemory({ enabled })}
            />
          </div>
          <SelectRow
            label="Vector storage"
            value={draft.memory.backend}
            options={["local", "server"]}
            onChange={(backend) => patchMemory({ backend: backend as "local" | "server" })}
          />
          <p className="settings-hint">
            {local
              ? "Embedded: vectors live under the app's data directory and no server runs. Indexing the first document downloads the FastEmbed model (~130 MB)."
              : "Server: vectors live in the Qdrant instance below. Embedding still runs locally through FastEmbed."}
          </p>
          {!local && (
            <TextRow
              label="Qdrant URL"
              value={draft.memory.url}
              onChange={(url) => patchMemory({ url })}
              mono
            />
          )}
          <TextRow
            label="Collection prefix"
            value={draft.memory.collection_prefix}
            onChange={(collection_prefix) => patchMemory({ collection_prefix })}
            mono
          />
          <TextRow
            label="FastEmbed model"
            value={draft.memory.embedding_model}
            onChange={(embedding_model) => patchMemory({ embedding_model })}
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
          )}
          <div className="card-actions">
            {!local && (
              <>
                <button disabled={!apiKey.trim()} onClick={() => void saveKey(false)}>
                  Store key
                </button>
                {draft.memory.api_key_configured && (
                  <button onClick={() => void saveKey(true)}>Remove key</button>
                )}
              </>
            )}
            <button disabled={!draft.memory.enabled} onClick={() => void testConnection()}>
              {local ? "Test embedded store" : "Test Qdrant"}
            </button>
          </div>
          {memoryStatus && (
            <p className="inline-status" role="status">
              {memoryStatus}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
