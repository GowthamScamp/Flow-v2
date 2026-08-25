import { useState } from "react";
import { backend } from "../../api/client";
import { NumberRow, TextRow, ToggleRow, type DraftProps } from "./rows";

/** History and audit retention, plus the Qdrant semantic-memory connection. */
export function PrivacySection({ draft, setDraft }: DraftProps) {
  const [apiKey, setApiKey] = useState("");
  const [memoryStatus, setMemoryStatus] = useState("");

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
    setMemoryStatus("Testing Qdrant and FastEmbed…");
    try {
      const result = await backend.testMemory();
      setMemoryStatus(
        result.healthy
          ? `Connected to ${result.url ?? "Qdrant"}.`
          : result.error ?? "Qdrant is unavailable."
      );
    } catch (error) {
      setMemoryStatus(error instanceof Error ? error.message : String(error));
    }
  }

  return (
    <div className="settings-stack">
      <ToggleRow
        label="Retain conversation history"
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
        label="Audit retention (days)"
        value={draft.privacy.audit_retention_days}
        min={1}
        max={3650}
        onChange={(audit_retention_days) => patchPrivacy({ audit_retention_days })}
      />

      <div className="settings-subsection">
        <div className="settings-subsection-heading">
          <div>
            <strong>Qdrant semantic memory</strong>
            <p>
              Qdrant is the only vector database. Conversation storage remains in
              SQLite.
            </p>
          </div>
          <ToggleRow
            label="Enabled"
            checked={draft.memory.enabled}
            onChange={(enabled) => patchMemory({ enabled })}
          />
        </div>
        <TextRow
          label="Qdrant URL"
          value={draft.memory.url}
          onChange={(url) => patchMemory({ url })}
          mono
        />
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
          <button disabled={!draft.memory.enabled} onClick={() => void testConnection()}>
            Test Qdrant
          </button>
        </div>
        {memoryStatus && (
          <p className="inline-status" role="status">
            {memoryStatus}
          </p>
        )}
      </div>
    </div>
  );
}
