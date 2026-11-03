import { useEffect, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { backend } from "../api/client";
import { rollbackSummary } from "../lib/rollback";
import { useReturnFocus } from "../lib/returnFocus";
import { useSession } from "../store/session";

type Preview = Awaited<ReturnType<typeof backend.previewRewind>>;

/**
 * Going back to a prompt. Files and conversation are separate choices: undoing a bad
 * edit should not lose the discussion, and retrying a question should not lose work.
 * It says what would change first, led by what the user stands to lose.
 */
export function RewindDialog({ seq, onClose }: { seq: number; onClose: () => void }) {
  const sessionId = useSession((state) => state.sessionId);
  const rewind = useSession((state) => state.rewind);
  const returnFocus = useReturnFocus();
  const cancelRef = useRef<HTMLButtonElement>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (!sessionId) return;
    let current = true;
    backend
      .previewRewind(sessionId, seq)
      .then((result) => {
        if (current) setPreview(result);
      })
      .catch((error: unknown) => {
        if (current) setProblem(error instanceof Error ? error.message : String(error));
      });
    return () => {
      current = false;
    };
  }, [sessionId, seq]);

  const filesChanged = preview !== null && preview.restore.length + preview.remove.length > 0;

  function choose(code: boolean, conversation: boolean) {
    if (rewind(seq, { code, conversation })) onClose();
    else setProblem("Could not reach the server. Try again in a moment.");
  }

  return (
    <Dialog.Root open modal onOpenChange={(open) => !open && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="approval-backdrop" />
        <Dialog.Content
          className="rewind-dialog"
          aria-describedby="rewind-summary"
          onCloseAutoFocus={returnFocus.onCloseAutoFocus}
          onOpenAutoFocus={(event) => {
            returnFocus.onOpenAutoFocus(event);
            event.preventDefault();
            cancelRef.current?.focus();
          }}
        >
          <Dialog.Title className="rewind-title">Rewind to this message?</Dialog.Title>
          <p id="rewind-summary" className="rewind-summary" role="status">
            {problem ??
              (preview === null
                ? "Checking what would change…"
                : filesChanged
                  ? rollbackSummary(preview)
                  : "No file has changed since this message, so only the conversation goes back.")}
          </p>
          <footer>
            <button ref={cancelRef} type="button" className="quiet-action" onClick={onClose}>
              Cancel
            </button>
            {filesChanged && (
              <button
                type="button"
                className="secondary-action"
                onClick={() => choose(true, false)}
              >
                Code only
              </button>
            )}
            <button
              type="button"
              className={filesChanged ? "secondary-action" : "primary-action"}
              disabled={preview === null && problem === null}
              onClick={() => choose(false, true)}
            >
              Conversation only
            </button>
            {filesChanged && (
              <button type="button" className="primary-action" onClick={() => choose(true, true)}>
                Code and conversation
              </button>
            )}
          </footer>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
