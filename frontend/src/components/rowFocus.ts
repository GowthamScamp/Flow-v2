import { useCallback, useEffect, useState } from "react";

/**
 * Keeps the keyboard's place when the control it was on leaves the page: a row
 * that is deleted, a field that closes. The browser then puts the focus on the
 * page itself, and the next Tab starts again from the top.
 *
 * A list marks itself with `data-row-list` (and `tabIndex={-1}`, so it can take
 * the focus when no row is left), its rows with `data-row`, and the controls
 * every row has with `data-row-action="delete"` and the like.
 */

/** The focus is on nothing, or still on the control that is about to go. */
function adrift(leaving?: Element): boolean {
  const active = document.activeElement;
  return !active || active === document.body || active === leaving;
}

/**
 * Where to go once this control's row is gone: the same control in the next
 * row, or in the one before when this was the last, or else the list. Ask while
 * the row is still there, and call the answer when it has gone. It moves
 * nothing when the user has put the focus somewhere else meanwhile.
 */
export function afterRowGoes(control: HTMLElement): () => void {
  const list = control.closest<HTMLElement>("[data-row-list]");
  const rows = [...(list?.querySelectorAll<HTMLElement>("[data-row]") ?? [])];
  const at = rows.findIndex((row) => row.contains(control));
  const same = `button[data-row-action="${control.dataset.rowAction ?? ""}"]`;
  const nearby = [rows[at + 1], rows[at - 1]].map((row) =>
    row?.querySelector<HTMLButtonElement>(same),
  );
  return () => {
    if (!adrift(control)) return;
    (nearby.find((button) => button?.isConnected && !button.disabled) ?? list)?.focus();
  };
}

type Find = () => HTMLElement | null | undefined;

/**
 * Focus a control that the change being made now is about to draw, such as the
 * button a field was opened with. Call it together with that change.
 */
export function useFocusOnceDrawn(): (find: Find) => void {
  const [wanted, setWanted] = useState<{ find: Find } | null>(null);
  useEffect(() => {
    if (wanted && adrift()) wanted.find()?.focus();
  }, [wanted]);
  return useCallback((find: Find) => setWanted({ find }), []);
}
