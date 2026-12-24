import { useRef, useState } from "react";
import { Plus, Trash2, Upload } from "lucide-react";
import { backend } from "../../api/client";
import type { ConversationEffort, ConversationPreset } from "../../api/types";
import { useProjects } from "../../store/projects";
import { toast } from "../../store/toasts";
import { useConfirm } from "../ConfirmDialog";
import { TextRow, ToggleRow, type DraftProps } from "./rows";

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
  const confirm = useConfirm();
  const fileRef = useRef<HTMLInputElement>(null);
  const [importing, setImporting] = useState(false);

  async function removePreset(preset: ConversationPreset) {
    // An untouched one has nothing to lose.
    if (
      (preset.system_prompt?.trim() || preset.model || preset.effort) &&
      !(await confirm({
        title: `Remove the preset “${preset.name}”?`,
        body: "Its instructions are deleted. Tasks and sessions that already use it keep what it set.",
        confirmLabel: "Remove",
        tone: "danger",
      }))
    ) {
      return;
    }
    patch({ presets: chat.presets.filter((item) => item.id !== preset.id) });
  }

  async function importConversation(file: File | undefined) {
    if (!file) return;
    setImporting(true);
    try {
      let parsed: unknown = null;
      try {
        parsed = JSON.parse(await file.text());
      } catch {
        // Not JSON at all: the same answer as JSON that is something else.
      }
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error("This file is not a Flow export. Choose a JSON file Flow exported.");
      }
      const result = await backend.importSession(parsed as Record<string, unknown>);
      toast({
        level: "info",
        title: result.mode === "coding" ? "Session imported" : "Task imported",
        message: `“${result.title}” is now in your ${result.mode === "coding" ? "Code" : "Work"} history.`,
      });
      // The sidebar's list reads it from now on, not from the next run.
      await useProjects.getState().changed();
    } catch (cause) {
      toast({
        level: "error",
        title: "Could not import the file",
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
        <small>Added to every task and session, after the mode's own instructions.</small>
      </label>

      <ToggleRow
        label="Name new tasks and sessions with the model after the first answer"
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
          A preset sets the instructions, model and effort of a task or session in one step. Choose
          one from its settings.
        </p>
        {!chat.presets.length && <p className="settings-empty">No presets yet.</p>}
        {chat.presets.map((preset) => (
          <article className="settings-card preset-card" key={preset.id}>
            <TextRow
              label="Name"
              value={preset.name}
              maxLength={80}
              onChange={(name) => patchPreset(preset.id, { name })}
              check={(name) => (name.trim() ? null : "A preset needs a name.")}
            />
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
            <button className="quiet-action" onClick={() => void removePreset(preset)}>
              <Trash2 aria-hidden size={13} />
              Remove preset
            </button>
          </article>
        ))}
      </section>

      <section className="settings-subsection" aria-labelledby="import-heading">
        <header>
          <h3 id="import-heading">Import a task or session</h3>
        </header>
        <p>
          Bring in a task or session exported as JSON from Flow, with all of its branches. Attached
          files are listed by name; their contents are not part of an export.
        </p>
        <input
          ref={fileRef}
          type="file"
          accept="application/json,.json"
          className="sr-only"
          tabIndex={-1}
          aria-label="Import a task or session file"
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
