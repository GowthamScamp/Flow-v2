import { useEffect, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Download, X } from "lucide-react";
import { backend } from "../api/client";
import type {
  ConversationEffort,
  ConversationSettings,
  ProjectSummary,
  SessionSummary,
  UsageTotals,
} from "../api/types";
import { useApp } from "../store/app";
import { useSession } from "../store/session";
import { toast } from "../store/toasts";
import { EFFORT_OPTIONS } from "./settings/ChatSection";
import { usageLabel } from "./UsageDetails";
import { useReturnFocus } from "../lib/returnFocus";

function download(name: string, content: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
}

function fileName(title: string, extension: string): string {
  const base =
    title
      .replace(/[^\w\- ]+/g, "")
      .trim()
      .slice(0, 60) || "conversation";
  return `${base}.${extension}`;
}

/**
 * One conversation's own settings (4.6), its usage and cost (4.7), export
 * (4.8) and project (4.12). Changes apply from the next message: the
 * conversation reconnects so its model and instructions take effect.
 */
export function ConversationSettingsDialog({
  open,
  onOpenChange,
  sessionId,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  sessionId: string;
}) {
  const presets = useApp((state) => state.bootstrap?.settings.chat.presets ?? []);
  const busy = useSession((state) => state.busy);
  const returnFocus = useReturnFocus();
  const resume = useSession((state) => state.resumeSession);
  const [session, setSession] = useState<SessionSummary | null>(null);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [totals, setTotals] = useState<UsageTotals | null>(null);
  const [settings, setSettings] = useState<ConversationSettings>({});
  const [projectId, setProjectId] = useState<string>("");
  const [newProject, setNewProject] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    let current = true;
    setError("");
    void Promise.all([
      backend.session(sessionId),
      backend.projects().catch(() => []),
      backend.sessionUsage(sessionId).catch(() => null),
    ])
      .then(([row, projectRows, usage]) => {
        if (!current) return;
        setSession(row);
        setSettings(row.settings ?? {});
        setProjectId(row.project_id ?? "");
        setProjects(projectRows);
        setTotals(usage?.totals ?? null);
      })
      .catch((cause: unknown) => {
        if (current) setError(cause instanceof Error ? cause.message : String(cause));
      });
    return () => {
      current = false;
    };
  }, [open, sessionId]);

  function applyPreset(id: string) {
    const preset = presets.find((item) => item.id === id);
    if (!preset) {
      setSettings({ ...settings, preset_id: null });
      return;
    }
    setSettings({
      model: preset.model ?? null,
      effort: preset.effort ?? null,
      system_prompt: preset.system_prompt ?? null,
      preset_id: preset.id,
    });
  }

  async function save() {
    setSaving(true);
    setError("");
    try {
      let project = projectId || null;
      if (projectId === "__new__") {
        const name = newProject.trim();
        if (!name) throw new Error("Name the new project.");
        project = (await backend.createProject({ name })).id;
      }
      const cleaned: ConversationSettings = {
        model: settings.model?.trim() || null,
        effort: settings.effort ?? null,
        thinking: settings.thinking ?? null,
        system_prompt: settings.system_prompt?.trim() || null,
        preset_id: settings.preset_id ?? null,
      };
      await backend.updateSession(sessionId, { settings: cleaned, project_id: project });
      onOpenChange(false);
      // Model and instructions are fixed when the conversation connects.
      if (!busy) resume(sessionId);
      toast({ level: "info", title: "Conversation settings saved" });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSaving(false);
    }
  }

  async function exportAs(format: "md" | "json") {
    try {
      const title = session?.title ?? "conversation";
      if (format === "md") {
        download(
          fileName(title, "md"),
          await backend.exportSessionMarkdown(sessionId),
          "text/markdown",
        );
      } else {
        download(
          fileName(title, "json"),
          JSON.stringify(await backend.exportSessionJson(sessionId), null, 2),
          "application/json",
        );
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  }

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="palette-backdrop" />
        <Dialog.Content
          className="conversation-settings"
          aria-describedby={undefined}
          {...returnFocus}
        >
          <header>
            <Dialog.Title>Conversation settings</Dialog.Title>
            <Dialog.Close className="icon-button" aria-label="Close conversation settings">
              <X aria-hidden size={15} />
            </Dialog.Close>
          </header>
          {!session && !error && <p role="status">Loading…</p>}
          {session && (
            <div className="settings-stack">
              {presets.length > 0 && (
                <label className="setting-row">
                  <span>Preset</span>
                  <select
                    value={settings.preset_id ?? ""}
                    onChange={(event) => applyPreset(event.target.value)}
                  >
                    <option value="">None</option>
                    {presets.map((preset) => (
                      <option key={preset.id} value={preset.id}>
                        {preset.name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <label className="setting-row">
                <span>Model</span>
                <input
                  className="mono"
                  maxLength={200}
                  value={settings.model ?? ""}
                  placeholder={
                    typeof session.provider?.model === "string"
                      ? `${session.provider.model} (default)`
                      : "Provider default"
                  }
                  onChange={(event) => setSettings({ ...settings, model: event.target.value })}
                />
              </label>
              <label className="setting-row">
                <span>Reasoning effort</span>
                <select
                  value={settings.effort ?? ""}
                  onChange={(event) =>
                    setSettings({
                      ...settings,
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
                <span>Instructions for this conversation</span>
                <textarea
                  rows={4}
                  maxLength={16000}
                  value={settings.system_prompt ?? ""}
                  onChange={(event) =>
                    setSettings({ ...settings, system_prompt: event.target.value })
                  }
                />
              </label>
              <label className="setting-row">
                <span>Project</span>
                <select value={projectId} onChange={(event) => setProjectId(event.target.value)}>
                  <option value="">No project</option>
                  {projects.map((project) => (
                    <option key={project.id} value={project.id}>
                      {project.name}
                    </option>
                  ))}
                  <option value="__new__">New project…</option>
                </select>
              </label>
              {projectId === "__new__" && (
                <label className="setting-row">
                  <span>Project name</span>
                  <input
                    maxLength={120}
                    value={newProject}
                    onChange={(event) => setNewProject(event.target.value)}
                  />
                </label>
              )}
              <p className="conversation-usage">
                {totals && totals.calls > 0
                  ? `This conversation so far: ${usageLabel(totals)}`
                  : "No model usage recorded for this conversation yet."}
              </p>
              <div className="conversation-export">
                <button className="secondary-action" onClick={() => void exportAs("md")}>
                  <Download aria-hidden size={13} />
                  Export Markdown
                </button>
                <button className="secondary-action" onClick={() => void exportAs("json")}>
                  <Download aria-hidden size={13} />
                  Export JSON
                </button>
              </div>
            </div>
          )}
          {error && (
            <p className="inline-status error" role="alert">
              {error}
            </p>
          )}
          <footer>
            {busy && <small>Changes apply after the current reply finishes.</small>}
            <Dialog.Close className="secondary-action">Cancel</Dialog.Close>
            <button
              className="primary-action"
              disabled={!session || saving}
              onClick={() => void save()}
            >
              {saving ? "Saving…" : "Save"}
            </button>
          </footer>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
