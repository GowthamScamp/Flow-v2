import { useEffect, useRef, type RefObject } from "react";

const FOCUSABLE = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  '[tabindex]:not([tabindex="-1"])',
].join(",");

/**
 * Keep keyboard focus inside ``ref`` while ``active``: Tab and Shift+Tab wrap
 * round its controls, and an Escape nothing inside used (a search box clears
 * itself first) calls ``onEscape``. Focus moves into the region when it opens
 * and goes back where it was when it closes.
 *
 * For a region shown over the page in place -- a panel grown to the whole
 * window -- where a portal-based dialog would remount what it holds.
 *
 * The listener sits on the document, not the region: React handles its own
 * ``onKeyDown`` props at its root container, above the region, so only from
 * the document can this see whether a control inside already used the key.
 */
export function useFocusTrap(
  ref: RefObject<HTMLElement | null>,
  active: boolean,
  onEscape: () => void,
) {
  const escape = useRef(onEscape);
  escape.current = onEscape;

  useEffect(() => {
    const root = ref.current;
    if (!active || !root) return;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const focusable = () =>
      [...root.querySelectorAll<HTMLElement>(FOCUSABLE)].filter(
        (element) => !element.closest("[hidden], [inert]"),
      );
    if (!root.contains(document.activeElement)) root.focus();

    const onKeyDown = (event: KeyboardEvent) => {
      // A control that unmounts under the pointer drops focus to the body;
      // the region still owns the keyboard then.
      const lost = event.target === document.body;
      if (!lost && (!(event.target instanceof Node) || !root.contains(event.target))) return;
      if (event.key === "Escape") {
        if (event.defaultPrevented) return;
        event.preventDefault();
        event.stopPropagation();
        escape.current();
        return;
      }
      if (event.key !== "Tab") return;
      const items = focusable();
      if (!items.length) {
        event.preventDefault();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const current = document.activeElement;
      if (lost) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      } else if (event.shiftKey && (current === first || current === root)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && current === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      if (previous?.isConnected) previous.focus();
    };
  }, [ref, active]);
}
