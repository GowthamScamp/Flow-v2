import { useState } from "react";
import type { SessionSummary } from "../api/types";
import { backend } from "../api/client";
import { toast } from "../store/toasts";
import { forgetTaskDrafts } from "../store/unsavedDrafts";
import { useConfirm } from "./ConfirmDialog";
import { appModeOf, ITEM_NOUN } from "../lib/modeMemory";

/** "tasks", "sessions", or both when a selection spans Work and Code. */
function itemsNoun(sessions: readonly SessionSummary[]): string {
  const modes = new Set(sessions.map((item) => appModeOf(item.mode)));
  if (modes.size !== 1) return "tasks and sessions";
  return ITEM_NOUN[modes.has("coding") ? "coding" : "work"].many;
}

/**
 * Rename and delete for a conversation, shared by every surface that lists one.
 *
 * Conversations are listed in more than one place — the sidebar's Recents and
 * All tasks — and each used to carry its own idea of what managing one meant.
 * Some carried none at all, so a conversation could only be renamed or deleted
 * from one of them.
 *
 * Deleting takes stored messages, runs, artifacts and vector memory with it once
 * its undo window passes, so the undo offer lives here rather than at each call
 * site: a surface that forgets it is a surface that silently destroys data.
 *
 * `onChanged` reloads whatever list the caller renders. It is awaited, so a
 * caller can rely on the list being current when the promise resolves.
 * `onDeleted` hears which ones went, for a screen that may be showing one.
 */
export function useSessionActions(
  onChanged: () => void | Promise<void>,
  onDeleted?: (ids: string[]) => void,
) {
  const confirm = useConfirm();
  const [error, setError] = useState("");

  async function rename(session: SessionSummary, title: string): Promise<boolean> {
    const next = title.trim();
    // An empty title is a cancelled edit, not a request to blank the name.
    if (!next || next === session.title) return false;
    try {
      await backend.updateSession(session.id, { title: next });
      setError("");
      await onChanged();
      return true;
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
      return false;
    }
  }

  /** Offer the way back for conversations deleted a moment ago. */
  function offerUndo(sessions: SessionSummary[]) {
    toast({
      level: "info",
      title:
        sessions.length === 1
          ? `Deleted “${sessions[0].title}”`
          : `Deleted ${sessions.length} ${itemsNoun(sessions)}`,
      message: "You can undo this for the next few minutes.",
      timeoutMs: 10_000,
      action: {
        label: "Undo",
        run: () => {
          void Promise.allSettled(sessions.map((item) => backend.restoreSession(item.id))).then(
            async (results) => {
              const failed = results.filter((result) => result.status === "rejected").length;
              setError(failed ? `${failed} of them could not be restored.` : "");
              await onChanged();
            },
          );
        },
      },
    });
  }

  /**
   * Delete one conversation. It disappears at once and an Undo toast offers it
   * back: asking first, every time, trains the answer out of people, while an
   * undo window catches the mistakes that actually happen.
   */
  async function remove(session: SessionSummary): Promise<boolean> {
    try {
      await backend.deleteSession(session.id, { undoable: true });
      forgetTaskDrafts(session.id);
      setError("");
      onDeleted?.([session.id]);
      await onChanged();
      offerUndo([session]);
      return true;
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
      return false;
    }
  }

  async function togglePin(session: SessionSummary): Promise<boolean> {
    try {
      await backend.updateSession(session.id, { pinned: !session.pinned });
      setError("");
      await onChanged();
      return true;
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
      return false;
    }
  }

  /**
   * Delete several conversations after a single confirmation.
   *
   * Asking once per conversation would train the answer out of anyone clearing
   * a backlog, which is exactly when a mistaken selection is most likely — so
   * the one question names the count, and the summary afterwards names what
   * actually went. Failures are collected rather than thrown: one unreadable
   * row must not leave the rest of a confirmed batch undone and unreported.
   */
  async function removeMany(sessions: SessionSummary[]): Promise<number> {
    if (!sessions.length) return 0;
    const confirmed = await confirm({
      title:
        sessions.length === 1
          ? `Delete “${sessions[0].title}”?`
          : `Delete ${sessions.length} ${itemsNoun(sessions)}?`,
      // Every delete here is undoable for a few minutes (`offerUndo` below), so
      // the question must not say otherwise.
      body: "Their messages, runs, outputs and memory go with them. You can undo this for the next few minutes.",
      confirmLabel: sessions.length === 1 ? "Delete" : `Delete ${sessions.length}`,
      tone: "danger",
    });
    if (!confirmed) return 0;

    const results = await Promise.allSettled(
      sessions.map((session) => backend.deleteSession(session.id, { undoable: true })),
    );
    const failed = results.filter((result) => result.status === "rejected").length;
    setError(
      failed ? `${failed} of ${sessions.length} could not be deleted. The rest were removed.` : "",
    );
    const deleted = sessions.filter((_session, index) => results[index].status === "fulfilled");
    for (const session of deleted) forgetTaskDrafts(session.id);
    if (deleted.length) onDeleted?.(deleted.map((item) => item.id));
    await onChanged();
    if (deleted.length) offerUndo(deleted);
    return sessions.length - failed;
  }

  return { rename, remove, removeMany, togglePin, error, setError };
}
