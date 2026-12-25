import { useState } from "react";
import type { SessionSummary } from "../api/types";
import { backend } from "../api/client";
import { restoreUnsent, takeUnsent } from "../store/composer";
import { useFollowups } from "../store/followups";
import { useSession } from "../store/session";
import { useTaskLists } from "../store/taskLists";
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

/** How long the way back from a delete is offered; both texts say "a minute". */
const UNDO_MS = 60_000;

/**
 * Two presses of Delete closer together than this are one. The row goes and the
 * next one moves up under the pointer, so the second half of a double-click
 * deleted a task nobody chose.
 */
export const ONE_DELETE_MS = 500;

/**
 * Take what was typed for a deleted task off this computer: its unsent message
 * and its queue. Returns the way to put it back, held only by the Undo.
 */
function forgetTyped(id: string): () => void {
  forgetTaskDrafts(id);
  const unsent = takeUnsent(id);
  const followups = useFollowups.getState();
  const queue = followups.hydrate(id);
  followups.clear(id);
  return () => {
    restoreUnsent(id, unsent);
    for (const item of [...queue].reverse()) useFollowups.getState().putBack(id, item);
  };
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
 * `reloadList` reloads whatever list the caller renders. It is awaited, so a
 * caller can rely on the list being current when the promise resolves. The
 * other lists hear of it through `useTaskLists`.
 * `onDeleted` hears which ones went, for a screen that may be showing one.
 */
export function useSessionActions(
  reloadList: () => void | Promise<void>,
  onDeleted?: (ids: string[]) => void,
) {
  const confirm = useConfirm();
  const noteTitleOf = useSession((state) => state.noteTitleOf);
  const [error, setError] = useState("");
  const onChanged = async () => {
    // This list first, so that it is current when the caller goes on.
    await reloadList();
    useTaskLists.getState().changed();
  };

  async function rename(session: SessionSummary, title: string): Promise<boolean> {
    const next = title.trim();
    // An empty title is a cancelled edit, not a request to blank the name.
    if (!next) return false;
    // Already its name: there is nothing to save, and the field may close.
    if (next === session.title) return true;
    try {
      await backend.updateSession(session.id, { title: next });
      setError("");
      // On screen now: the top bar and the window's title name it too.
      noteTitleOf(session.id, next);
      await onChanged();
      return true;
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
      return false;
    }
  }

  /** Offer the way back for conversations deleted a moment ago. */
  function offerUndo(sessions: SessionSummary[], typed: Map<string, () => void>) {
    toast({
      level: "info",
      title:
        sessions.length === 1
          ? `Deleted “${sessions[0].title}”`
          : `Deleted ${sessions.length} ${itemsNoun(sessions)}`,
      message: "You can undo this here for a minute.",
      timeoutMs: UNDO_MS,
      action: {
        label: "Undo",
        run: () => {
          void Promise.allSettled(sessions.map((item) => backend.restoreSession(item.id))).then(
            async (results) => {
              sessions.forEach((item, index) => {
                if (results[index].status === "fulfilled") typed.get(item.id)?.();
              });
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
    if (!useTaskLists.getState().claimDelete(ONE_DELETE_MS)) return false;
    try {
      await backend.deleteSession(session.id, { undoable: true });
      const typed = new Map([[session.id, forgetTyped(session.id)]]);
      setError("");
      onDeleted?.([session.id]);
      await onChanged();
      offerUndo([session], typed);
      return true;
    } catch (cause) {
      // Nothing went, so pressing it again at once means it.
      useTaskLists.setState({ lastDeleteAt: null });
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
      // Every delete here is undoable for a minute (`offerUndo` below), so the
      // question must not say otherwise.
      body: "Their messages, runs, outputs and memory go with them. You can undo this for a minute.",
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
    const typed = new Map(deleted.map((session) => [session.id, forgetTyped(session.id)]));
    if (deleted.length) onDeleted?.(deleted.map((item) => item.id));
    await onChanged();
    if (deleted.length) offerUndo(deleted, typed);
    return sessions.length - failed;
  }

  return { rename, remove, removeMany, togglePin, error, setError };
}
