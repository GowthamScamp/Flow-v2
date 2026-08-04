import { useState } from "react";
import type { SessionSummary } from "../api/types";
import { backend } from "../api/client";
import { useConfirm } from "./ConfirmDialog";

/**
 * Rename and delete for a conversation, shared by every surface that lists one.
 *
 * Conversations are listed in three places — the workbench sidebar, each mode
 * home, and the launch screen's recent work — and each used to carry its own
 * idea of what managing one meant. Two of them carried none at all, so a
 * conversation could only be renamed or deleted from the sidebar, which is only
 * reachable once you are already inside a conversation.
 *
 * Deleting is irreversible and takes stored messages, runs, artifacts, and
 * vector memory with it, so the confirmation copy lives here rather than at each
 * call site: a surface that forgets to ask is a surface that silently destroys
 * data.
 *
 * `onChanged` reloads whatever list the caller renders. It is awaited, so a
 * caller can rely on the list being current when the promise resolves.
 */
export function useSessionActions(onChanged: () => void | Promise<void>) {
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

  async function remove(session: SessionSummary): Promise<boolean> {
    const confirmed = await confirm({
      title: `Delete “${session.title}”?`,
      body: "Its stored messages, runs, artifacts, and memory are removed. This cannot be undone.",
      confirmLabel: "Delete",
      tone: "danger",
    });
    if (!confirmed) return false;
    try {
      await backend.deleteSession(session.id);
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
          : `Delete ${sessions.length} conversations?`,
      body: "Their stored messages, runs, artifacts, and memory are removed. This cannot be undone.",
      confirmLabel: sessions.length === 1 ? "Delete" : `Delete ${sessions.length}`,
      tone: "danger",
    });
    if (!confirmed) return 0;

    const results = await Promise.allSettled(
      sessions.map((session) => backend.deleteSession(session.id))
    );
    const failed = results.filter((result) => result.status === "rejected").length;
    setError(
      failed
        ? `${failed} of ${sessions.length} could not be deleted. The rest were removed.`
        : ""
    );
    await onChanged();
    return sessions.length - failed;
  }

  return { rename, remove, removeMany, error, setError };
}
