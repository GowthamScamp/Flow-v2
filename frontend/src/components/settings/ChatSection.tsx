import { useRef, useState } from "react";
import { Plus, Trash2, Upload } from "lucide-react";
import { backend } from "../../api/client";
import type { ConversationEffort, ConversationPreset } from "../../api/types";
import { toast } from "../../store/toasts";
import { ToggleRow, type DraftProps } from "./rows";

export const EFFORT_OPTIONS: { value: ConversationEffort | ""; label: string }[] = [
  { value: "", label: "Model default" },
  { value: "low", label: "Low" },
  { value: "medium", label: "Medium" },
  { value: "high", label: "High" },
];

function newPresetId(): string {
  return `preset-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
}

/**
 * Standing instructions, reusable conversation presets, automatic titles, and
 * importing a conversation exported from another install (4.6, 4.8).
 */
export function ChatSection({ draft, setDraft }: DraftProps) {
  const chat = draft.chat;
  const patch = (next: Partial<typeof chat>) => setDraft({ ...draft, chat: { ...chat, ...next } });
  const patchPreset = (id: string, next: Partial<ConversationPreset>) =>
    patch({
      presets: chat.presets.map((preset) => (preset.id === id ? { ...preset, ...next } : preset)),
    });
  const fileRef = useRef<HTMLInputElement>(null);
  const [importing, setImporting] = useState(false);

  async function importConversation(file: File | undefined) {
    if (!file) return;
    setImporting(true);
    try {
      const parsed: unknown = JSON.parse(await file.text());
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error("This file is not a conversation export.");
      }
      const result = await backend.importSession(parsed as Record<string, unknown>);
      toast({
        level: "info",
        title: "Conversation imported",
        message: `“${result.title}” is now in your ${result.mode === "coding" ? "Code" : result.mode === "research" ? "Research" : "Chat"} history.`,
      });
    } catch (cause) {
      toast({
        level: "error",
        title: "Could not import the conversation",
        message: cause instanceof Error ? cause.message : String(cause),
      });
    } finally {
      setImporting(false);
    }
  }

  return (
    <div className="settings-stack">
      <label className="setting-row setting-row-stacked">
        <span>Custom instructions</span>
        <textarea
          rows={5}
          maxLength={8000}
          value={chat.custom_instructions}
          placeholder="For example: I work in TypeScript and Python. Keep answers short; show code before prose."
          onChange={(event) => patch({ custom_instructions: event.target.value })}
        />
        <small>Added to every conversation in every mode, after the mode's own instructions.</small>
      </label>

      <ToggleRow
        label="Name new conversations with the model after the first answer"
        checked={chat.auto_titles}
        onChange={(auto_titles) => patch({ auto_titles })}
      />

      <section className="settings-subsection" aria-labelledby="presets-heading">
        <header>
          <h3 id="presets-heading">Presets</h3>
          <button
            className="secondary-action"
            disabled={chat.presets.length >= 50}
            onClick={() =>
              patch({
                presets: [
                  ...chat.presets,
                  { id: newPresetId(), name: "New preset", system_prompt: "", effort: null },
                ],
              })
            }
          >
            <Plus aria-hidden size={13} />
            Add preset
          </button>
        </header>
        <p>
          A preset sets a conversation's instructions, model and effort in one step. Choose one from
          a conversation's settings.
        </p>
        {!chat.presets.length && <p className="settings-empty">No presets yet.</p>}
        {chat.presets.map((preset) => (
          <article className="settings-card preset-card" key={preset.id}>
            <label className="setting-row">
              <span>Name</span>
              <input
                value={preset.name}
                maxLength={80}
                onChange={(event) => patchPreset(preset.id, { name: event.target.value })}
              />
            </label>
            <label className="setting-row">
              <span>Model</span>
              <input
                className="mono"
                value={preset.model ?? ""}
                placeholder="Provider default"
                maxLength={200}
                onChange={(event) => patchPreset(preset.id, { model: event.target.value || null })}
              />
            </label>
            <label className="setting-row">
              <span>Effort</span>
              <select
                value={preset.effort ?? ""}
                onChange={(event) =>
                  patchPreset(preset.id, {
                    effort: (event.target.value || null) as ConversationEffort | null,
                  })
                }
              >
                {EFFORT_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="setting-row setting-row-stacked">
              <span>Instructions</span>
              <textarea
                rows={3}
                maxLength={16000}
                value={preset.system_prompt ?? ""}
                onChange={(event) => patchPreset(preset.id, { system_prompt: event.target.value })}
              />
            </label>
            <button
              className="quiet-action"
              onClick={() =>
                patch({ presets: chat.presets.filter((item) => item.id !== preset.id) })
              }
            >
              <Trash2 aria-hidden size={13} />
              Remove preset
            </button>
          </article>
        ))}
      </section>

      <section className="settings-subsection" aria-labelledby="import-heading">
        <header>
          <h3 id="import-heading">Import a conversation</h3>
        </header>
        <p>
          Bring in a conversation exported as JSON from open Friday, with all of its branches.
          Attached files are listed by name; their contents are not part of an export.
        </p>
        <input
          ref={fileRef}
          type="file"
          accept="application/json,.json"
          className="sr-only"
          tabIndex={-1}
          aria-label="Import a conversation file"
          onChange={(event) => {
            void importConversation(event.target.files?.[0]);
            event.target.value = "";
          }}
        />
        <button
          className="secondary-action"
          disabled={importing}
          onClick={() => fileRef.current?.click()}
        >
          <Upload aria-hidden size={13} />
          {importing ? "Importing…" : "Import JSON…"}
        </button>
      </section>
    </div>
  );
}
