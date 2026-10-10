import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { AlertTriangle } from "lucide-react";
import { useReturnFocus } from "../lib/returnFocus";

export interface ConfirmRequest {
  /** The decision, phrased as a question. Shown as the dialog's accessible name. */
  title: string;
  /** What actually happens, including anything irreversible. */
  body: string;
  confirmLabel?: string;
  cancelLabel?: string;
  /** `danger` for anything that destroys data or lowers a security posture. */
  tone?: "default" | "danger";
}

type Confirm = (request: ConfirmRequest) => Promise<boolean>;

const ConfirmContext = createContext<Confirm | null>(null);

/**
 * Ask the user to confirm, and resolve to their answer.
 *
 * This replaces `window.confirm`, which in a packaged Electron app draws an
 * unstyled OS dialog carrying the executable's name, ignores the theme, and
 * blocks the renderer synchronously. Call sites keep the same shape:
 *
 * ```ts
 * if (!(await confirm({ title, body, tone: "danger" }))) return;
 * ```
 */
export function useConfirm(): Confirm {
  const confirm = useContext(ConfirmContext);
  if (!confirm) {
    throw new Error("useConfirm() requires <ConfirmProvider> above it in the tree.");
  }
  return confirm;
}

interface Pending {
  request: ConfirmRequest;
  resolve: (answer: boolean) => void;
}

export function ConfirmProvider({ children }: { children: React.ReactNode }) {
  const [pending, setPending] = useState<Pending | null>(null);
  // Every unresolved promise has a caller awaiting it. Unmounting without
  // answering would hang that caller forever, so keep a ref the cleanup can
  // reach — `pending` itself is stale inside an unmount-only effect.
  const live = useRef<Pending | null>(null);
  live.current = pending;
  const returnFocus = useReturnFocus();

  useEffect(
    () => () => {
      live.current?.resolve(false);
      live.current = null;
    },
    [],
  );

  const confirm = useCallback<Confirm>(
    (request) =>
      new Promise<boolean>((resolve) => {
        setPending((previous) => {
          // Two overlapping confirms should not be possible from a modal
          // surface, but if one ever arrives the earlier question is moot.
          // Answering it "no" is both safe and better than leaking a promise.
          previous?.resolve(false);
          return { request, resolve };
        });
      }),
    [],
  );

  function settle(answer: boolean) {
    pending?.resolve(answer);
    setPending(null);
  }

  const request = pending?.request;
  const danger = request?.tone === "danger";

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      <Dialog.Root open={pending !== null}>
        <Dialog.Portal>
          <Dialog.Overlay className="approval-backdrop" />
          <Dialog.Content
            // `alertdialog`, not `dialog`: this interrupts to ask a question
            // rather than presenting a surface to work in.
            role="alertdialog"
            className="confirm-dialog"
            aria-describedby="confirm-body"
            {...returnFocus}
            // A misclick outside must not answer a destructive question, so
            // only the two explicit buttons and Escape can settle it.
            onPointerDownOutside={(event) => event.preventDefault()}
            onEscapeKeyDown={(event) => {
              event.preventDefault();
              settle(false);
            }}
          >
            <header>
              {danger && (
                <p className="confirm-kind">
                  <AlertTriangle aria-hidden size={15} />
                  Confirm
                </p>
              )}
              <Dialog.Title className="confirm-title">{request?.title}</Dialog.Title>
              <p className="confirm-body" id="confirm-body">
                {request?.body}
              </p>
            </header>
            <footer>
              <button
                className="quiet-action"
                onClick={() => settle(false)}
                // Focus lands on the safe choice, so Enter on an unread dialog
                // cancels rather than confirming.
              >
                {request?.cancelLabel ?? "Cancel"}
              </button>
              <button
                className={danger ? "confirm-danger" : "primary-action"}
                onClick={() => settle(true)}
              >
                {request?.confirmLabel ?? "Confirm"}
              </button>
            </footer>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </ConfirmContext.Provider>
  );
}
