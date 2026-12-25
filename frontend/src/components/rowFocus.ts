import { useCallback, useEffect, useState } from "react";

/**
 * Keeps the keyboard's place when the control it was on leaves the page: a row
 * that is deleted, a field that closes. The browser then puts the focus on the
 * page itself, and the next Tab starts again from the top.
 *
 * The focus never lands on something that deletes. It once went to the next
 * row's own Delete, and the next Space, or an Enter held a moment too long,
 * deleted that row too, and the one after it.
 *
 * A list marks itself with `data-row-list` and its rows with `data-row`, both
 * with `tabIndex={-1}` so they can take the focus. The controls every row has
 * say what they do with `data-row-action`.
 */

/**
 * The last thing used was the mouse or a finger. The focus is then left alone:
 * nobody is following it, and a Space is meant to scroll.
 */
let byPointer = false;

/** Buttons a held key presses once: a row's own, and others that say so. */
const PRESSED_ONCE = "[data-row-action], [data-no-repeat]";

window.addEventListener("pointerdown", () => (byPointer = true), true);
window.addEventListener(
  "keydown",
  (event) => {
    byPointer = false;
    if (!event.repeat || (event.key !== "Enter" && event.key !== " ")) return;
    if (event.target instanceof Element && event.target.closest(PRESSED_ONCE)) {
      event.preventDefault();
    }
  },
  true,
);

/** The focus is on nothing, or still on the control that is about to go. */
function adrift(leaving?: Element): boolean {
  const active = document.activeElement;
  return !active || active === document.body || active === leaving;
}

/**
 * Where to go once this control's row is gone: the next row itself, or the one
 * before when this was the last, or else the list. Tab goes on from there, and
 * no key does anything to a row. Ask while the row is still there, and call the
 * answer when it has gone. It moves nothing after a mouse click, or when the
 * user has put the focus somewhere else meanwhile.
 */
export function afterRowGoes(control: HTMLElement): () => void {
  if (byPointer) return () => undefined;
  const list = control.closest<HTMLElement>("[data-row-list]");
  const rows = [...(list?.querySelectorAll<HTMLElement>("[data-row]") ?? [])];
  const at = rows.findIndex((row) => row.contains(control));
  const nearby = [rows[at + 1], rows[at - 1]];
  return () => {
    if (!adrift(control)) return;
    (nearby.find((row) => row?.isConnected) ?? list)?.focus();
  };
}

type Find = () => HTMLElement | null | undefined;

/**
 * Focus something the change being made now is about to draw, such as the
 * button a field was opened with. Call it together with that change, and never
 * with a control that deletes. After a mouse click it moves nothing.
 */
export function useFocusOnceDrawn(): (find: Find) => void {
  const [wanted, setWanted] = useState<{ find: Find } | null>(null);
  useEffect(() => {
    if (wanted && adrift()) wanted.find()?.focus();
  }, [wanted]);
  return useCallback((find: Find) => {
    if (!byPointer) setWanted({ find });
  }, []);
}
