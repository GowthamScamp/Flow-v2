import { useEffect } from "react";
import { ListOrdered, Pencil, X } from "lucide-react";
import { NO_QUEUE, useFollowups } from "../store/followups";
import { useSession } from "../store/session";

/**
 * Messages queued to run after the current task (Alt+Enter while the agent
 * works, or a message that reached it too late to steer it). Each runs as its
 * own prompt when the task before it completes; after a Stop or a failure the
 * queue waits for "Send next" (docs/v3/UX.md §4.2).
 */
export function FollowupQueue({ onEdit }: { onEdit: (text: string) => void }) {
  const sessionId = useSession((s) => s.sessionId);
  const busy = useSession((s) => s.busy);
  const sendNextQueued = useSession((s) => s.sendNextQueued);
  const hydrate = useFollowups((s) => s.hydrate);
  const queue = useFollowups((s) => (sessionId ? (s.queues[sessionId] ?? NO_QUEUE) : NO_QUEUE));
  const paused = useFollowups((s) => (sessionId ? Boolean(s.paused[sessionId]) : false));
  const remove = useFollowups((s) => s.remove);

  useEffect(() => {
    if (sessionId) hydrate(sessionId);
  }, [hydrate, sessionId]);

  if (!sessionId || !queue.length) return null;
  return (
    <div className="followup-queue" role="region" aria-label="Queued messages">
      <div className="followup-queue-head">
        <ListOrdered aria-hidden size={13} />
        <span>
          {paused
            ? "Queued: waiting for you (the last run did not finish)"
            : busy
              ? "Queued: runs after this task"
              : "Queued"}
        </span>
        {paused && !busy && (
          <button type="button" onClick={() => void sendNextQueued()}>
            Send next
          </button>
        )}
      </div>
      <ol>
        {queue.map((item) => (
          <li key={item.id}>
            <span className="followup-queue-text" title={item.text}>
              {item.text}
            </span>
            <button
              type="button"
              aria-label={`Edit queued message: ${item.text}`}
              title="Edit: move it back into the box"
              onClick={() => {
                remove(sessionId, item.id);
                onEdit(item.text);
              }}
            >
              <Pencil aria-hidden size={12} />
            </button>
            <button
              type="button"
              aria-label={`Remove queued message: ${item.text}`}
              title="Remove from the queue"
              onClick={() => remove(sessionId, item.id)}
            >
              <X aria-hidden size={12} />
            </button>
          </li>
        ))}
      </ol>
    </div>
  );
}
