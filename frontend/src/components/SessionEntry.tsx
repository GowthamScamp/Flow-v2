import { useRef, useState } from "react";
import { isPlaceholderTitle } from "../lib/sessionTitle";
import { ArrowRight, Check, Pencil, Trash2, X } from "lucide-react";
import type { SessionSummary } from "../api/types";
import { afterRowGoes, useFocusOnceDrawn } from "./rowFocus";
import { useSessionActions } from "./useSessionActions";
import { useFocusOnMount } from "../hooks/useFocusOnMount";

/**
 * One conversation in a list, with the actions that manage it.
 *
 * The mode home and the launch screen used to render a conversation as a single
 * `<button>` wrapping the whole row, which left opening it as the only thing you
 * could do — and made rename and delete impossible to add, because a button
 * cannot contain buttons. The row is a wrapper here, and the open target is one
 * control inside it alongside the others.
 */
export function SessionEntry({
  session,
  subtitle,
  onOpen,
  onChanged,
  onDeleted,
  selected,
  onToggleSelected,
}: {
  session: SessionSummary;
  subtitle: React.ReactNode;
  onOpen: () => void;
  onChanged: () => void | Promise<void>;
  onDeleted?: (ids: string[]) => void;
  /** Omit both to render a list with no selection column at all. */
  selected?: boolean;
  onToggleSelected?: () => void;
}) {
  const { rename, remove, error } = useSessionActions(onChanged, onDeleted);
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState("");
  const focusRename = useFocusOnMount<HTMLInputElement>();
  const renameButton = useRef<HTMLButtonElement>(null);
  const focusOnceDrawn = useFocusOnceDrawn();

  function beginRename() {
    setTitle(isPlaceholderTitle(session.title) ? "" : session.title);
    setEditing(true);
  }

  /** Close the field, and go back to the button that opened it. */
  function endRename() {
    setEditing(false);
    focusOnceDrawn(() => renameButton.current);
  }

  async function removeThis(button: HTMLElement) {
    const moveOn = afterRowGoes(button);
    if (await remove(session)) moveOn();
  }

  if (editing) {
    return (
      <div className="session-entry" data-row tabIndex={-1} role="group" aria-label={session.title}>
        <form
          className="session-rename"
          onSubmit={(event) => {
            event.preventDefault();
            void rename(session, title).then((saved) => {
              if (saved) endRename();
            });
          }}
        >
          <input
            ref={focusRename}
            maxLength={200}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            onKeyDown={(event) => {
              // Left alone, Escape would stop the run behind this page.
              if (event.key !== "Escape") return;
              event.preventDefault();
              endRename();
            }}
            aria-label="Title"
          />
          <button type="submit" disabled={!title.trim()} aria-label="Save title">
            <Check aria-hidden size={12} />
          </button>
          <button type="button" onClick={endRename} aria-label="Cancel rename">
            <X aria-hidden size={12} />
          </button>
        </form>
      </div>
    );
  }

  return (
    <div
      className={`session-entry ${selected ? "selected" : ""}`}
      data-row
      tabIndex={-1}
      role="group"
      aria-label={session.title}
    >
      {onToggleSelected && (
        <input
          type="checkbox"
          className="session-entry-select"
          checked={Boolean(selected)}
          onChange={onToggleSelected}
          aria-label={`Select ${session.title}`}
        />
      )}
      <button className="session-entry-open" onClick={onOpen} title={session.title}>
        <span className="session-entry-text">
          <strong>{session.title}</strong>
          <small>{subtitle}</small>
        </span>
        <ArrowRight aria-hidden size={14} />
      </button>
      <div className="session-actions">
        <button
          ref={renameButton}
          data-row-action="rename"
          onClick={beginRename}
          aria-label={`Rename ${session.title}`}
        >
          <Pencil aria-hidden size={11} />
        </button>
        <button
          data-row-action="delete"
          onClick={(event) => void removeThis(event.currentTarget)}
          aria-label={`Delete ${session.title}`}
        >
          <Trash2 aria-hidden size={11} />
        </button>
      </div>
      {error && (
        <p className="session-entry-error" role="status">
          {error}
        </p>
      )}
    </div>
  );
}
