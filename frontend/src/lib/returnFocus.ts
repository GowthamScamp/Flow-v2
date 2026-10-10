import { useRef } from "react";

/**
 * Focus return for a Radix dialog that has no `Dialog.Trigger`.
 *
 * Radix's modal dialog hands focus back to its Trigger when it closes. These
 * dialogs open from shortcuts and store state instead, so there is no Trigger
 * and focus fell to `<body>`: a keyboard user lost their place (WCAG 2.4.3).
 * This remembers what had focus when the dialog opened and returns there on
 * close, unless that element is gone or something else has taken focus in the
 * meantime (a dialog an action opened, a field a navigation focused).
 *
 * Spread the result onto `Dialog.Content`.
 */
export function useReturnFocus(): {
  onOpenAutoFocus: (event: Event) => void;
  onCloseAutoFocus: (event: Event) => void;
} {
  const origin = useRef<HTMLElement | null>(null);
  return {
    onOpenAutoFocus: () => {
      // Radix calls this before it moves focus into the dialog.
      const active = document.activeElement;
      origin.current = active instanceof HTMLElement && active !== document.body ? active : null;
    },
    onCloseAutoFocus: (event) => {
      const target = origin.current;
      origin.current = null;
      if (!target?.isConnected) return;
      const active = document.activeElement;
      if (active && active !== document.body) return;
      event.preventDefault();
      target.focus();
    },
  };
}
