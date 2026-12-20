import { lazy, Suspense, useEffect, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { AlertTriangle, FastForward, PencilLine, ShieldCheck, X } from "lucide-react";
import { useSession } from "../store/session";
import { DiffView } from "./DiffView";
import { useReturnFocus } from "../lib/returnFocus";
import { AppApprovalCard, isAppApproval } from "./AppApprovalCard";

// CodeMirror's merge view loads with the first reviewable edit.
const DiffReview = lazy(() => import("./DiffReview"));

/**
 * What "Allow for this session" covers, as one sentence. The backend sends a
 * phrase ("This exact change", "write_file requests"); shown bare before, it
 * read as a fragment.
 */
export function sessionScopeSentence(scope: string): string {
  const phrase = scope.replace(/_/g, " ").replace(/\.$/, "");
  const covered = phrase.charAt(0).toLowerCase() + phrase.slice(1);
  return `Allowing for this session covers ${covered}, until the session closes.`;
}

/**
 * The human-in-the-loop review gate.
 *
 * A file write/edit arrives with a unified diff and the full proposed content, so
 * the user gets three real choices: **Approve** it as proposed, **Reject** it (the
 * agent gets a "not approved" observation and can try something else), or **Edit**
 * the content by hand and approve *that* instead. Destructive commands arrive
 * without proposed content and offer only approve/reject.
 *
 * A fourth choice appears only on file writes: approve this one and the rest of
 * the same turn. A turn that touches five files otherwise means five dialogs
 * over one decision the user already made when they read the plan. It expires
 * with the turn, is cleared when another conversation is opened, and never
 * covers a command. Research's web searches and page reads get the same
 * turn-scoped choice, covering web requests only.
 *
 * Flow's hands on an app (computer use, the browser) get their own card in
 * the same dialog: AppApprovalCard, with risk tags, a preview, app grants and
 * Take over. Nothing about those is ever approved for the rest of the turn.
 */
export function ApprovalDialog() {
  const approval = useSession((s) => s.approval);
  const answer = useSession((s) => s.answerApproval);
  const returnFocus = useReturnFocus();
  const autoApproveWrites = useSession((s) => s.autoApproveWrites);
  const approveRemaining = useSession((s) => s.approveRemainingWrites);
  const autoApproveWeb = useSession((s) => s.autoApproveWeb);
  const approveRemainingWeb = useSession((s) => s.approveRemainingWeb);

  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  // What hunk-by-hunk review leaves; equals the proposal until a hunk is rejected.
  const [reviewed, setReviewed] = useState<string | null>(null);
  // Sent with a rejection, so the agent hears what to do instead.
  const [note, setNote] = useState("");
  const rejectRef = useRef<HTMLButtonElement>(null);

  // Reset the editor whenever a new review opens.
  useEffect(() => {
    setEditing(false);
    setDraft(approval?.proposedContent ?? "");
    setReviewed(approval?.proposedContent ?? null);
    setNote("");
  }, [approval?.id, approval?.proposedContent]);

  const isWrite = approval !== null && approval.proposedContent !== null;
  // A lockfile, a secret, or settings that can run commands: "approve the rest of
  // this turn" does not reach these, which is why the backend asks at all.
  const autoWrite = autoApproveWrites && isWrite && approval.kind !== "protected_write";
  const appApproval = approval !== null && isAppApproval(approval);
  // A web search or page read: research's own network access. An action in
  // an app or the browser is never one, even when it reaches the network.
  const isWeb =
    approval !== null &&
    !isWrite &&
    !appApproval &&
    approval.kind.toLowerCase() === "external_apis";

  // Once the turn's remaining writes are approved, later write requests are
  // answered without ever being shown. A command still opens the dialog: it
  // arrives with no proposed content, so `isWrite` is false and this skips it.
  // Web access works the same way, and only for web requests.
  useEffect(() => {
    if (approval && (autoWrite || (isWeb && autoApproveWeb))) {
      answer(true);
    }
  }, [approval, autoWrite, isWeb, autoApproveWeb, answer]);

  if (!approval) return null;
  if (autoWrite) return null;
  if (isWeb && autoApproveWeb) return null;

  if (appApproval) {
    return (
      <Dialog.Root open modal>
        <Dialog.Portal>
          <Dialog.Overlay className="approval-backdrop" />
          <Dialog.Content
            className="approval-dialog"
            aria-labelledby="approval-summary"
            aria-describedby={undefined}
            onEscapeKeyDown={(event) => event.preventDefault()}
            onPointerDownOutside={(event) => event.preventDefault()}
            onCloseAutoFocus={returnFocus.onCloseAutoFocus}
            onOpenAutoFocus={(event) => {
              returnFocus.onOpenAutoFocus(event);
              event.preventDefault();
              rejectRef.current?.focus();
            }}
          >
            <Dialog.Title className="sr-only">Flow needs you</Dialog.Title>
            <AppApprovalCard
              key={approval.id}
              approval={approval}
              denyRef={rejectRef}
              onAnswer={(approved, reply) =>
                answer(approved, undefined, undefined, {
                  message: reply.message,
                  grant: reply.grant,
                  takeOver: reply.takeOver,
                })
              }
            />
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    );
  }

  const looksLikeDiff = approval.detail.startsWith("---") || approval.detail.includes("@@");
  const kind = approval.kind.toLowerCase();
  const risk = isWeb
    ? "This sends a request outside your machine: the query to your search service, or a request to the site being read."
    : kind === "secret_read"
      ? "This file's contents go to the model and stay in its history. A cloud model sends them off this machine."
      : kind.includes("network")
        ? "This action can send data outside your machine."
        : kind.includes("command") || kind.includes("shell") || kind.includes("process")
          ? "This command can change files or system state. Review the exact command before allowing it."
          : isWrite
            ? "Only the reviewed content below will be applied. Flow will reject the write if the file changed meanwhile."
            : "Review the requested action and its scope before allowing it.";

  return (
    <Dialog.Root open modal>
      <Dialog.Portal>
        <Dialog.Overlay className="approval-backdrop" />
        <Dialog.Content
          className="approval-dialog"
          aria-label="Review the agent's proposed change"
          aria-describedby="approval-risk"
          onEscapeKeyDown={(event) => event.preventDefault()}
          onPointerDownOutside={(event) => event.preventDefault()}
          onCloseAutoFocus={returnFocus.onCloseAutoFocus}
          onOpenAutoFocus={(event) => {
            returnFocus.onOpenAutoFocus(event);
            event.preventDefault();
            rejectRef.current?.focus();
          }}
        >
          <header>
            <p className="approval-kind">
              <AlertTriangle aria-hidden size={15} />
              Review needed · {isWeb ? "web access" : approval.kind.replace(/_/g, " ")}
            </p>
            <Dialog.Title className="approval-summary" id="approval-summary">
              {approval.summary}
            </Dialog.Title>
            <p className="approval-risk" id="approval-risk">
              {risk}
            </p>
            {approval.scopeDescription && <p>{sessionScopeSentence(approval.scopeDescription)}</p>}
            {approval.expiresAt && (
              <p>
                Automatically rejected at {new Date(approval.expiresAt * 1000).toLocaleTimeString()}
                .
              </p>
            )}
          </header>

          <div className="approval-body">
            {editing ? (
              <>
                <label htmlFor="edited-content" className="approval-label">
                  Edit the file content, then approve
                </label>
                <textarea
                  id="edited-content"
                  className="approval-editor"
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  spellCheck={false}
                />
              </>
            ) : isWrite &&
              typeof approval.originalContent === "string" &&
              approval.proposedContent !== null ? (
              <Suspense fallback={<DiffView diff={approval.detail} />}>
                <DiffReview
                  original={approval.originalContent}
                  proposed={approval.proposedContent}
                  onChange={setReviewed}
                />
              </Suspense>
            ) : approval.detail && looksLikeDiff ? (
              <DiffView diff={approval.detail} />
            ) : approval.detail ? (
              <pre className="approval-preview">{approval.detail}</pre>
            ) : (
              <p className="approval-risk">No preview available.</p>
            )}
          </div>

          <label className="approval-note">
            <span>If you reject, tell the agent what to do instead (optional)</span>
            <input
              type="text"
              value={note}
              maxLength={2000}
              placeholder="For example: use the existing helper in utils"
              onChange={(event) => setNote(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && note.trim()) {
                  event.preventDefault();
                  answer(false, undefined, undefined, { message: note });
                }
              }}
            />
          </label>

          <footer>
            {isWrite && !editing && (
              <button className="approval-secondary" onClick={() => setEditing(true)}>
                <PencilLine aria-hidden size={13} />
                Edit…
              </button>
            )}
            {editing && (
              <button className="approval-secondary quiet" onClick={() => setEditing(false)}>
                ← Back to diff
              </button>
            )}
            <button
              className="approval-reject"
              onClick={() => answer(false, undefined, undefined, { message: note })}
              ref={rejectRef}
            >
              <X aria-hidden size={14} />
              Reject
            </button>
            {isWrite && approval.kind !== "protected_write" && !editing && (
              <button
                className="approval-secondary"
                onClick={approveRemaining}
                title="Apply this edit and the rest of this turn's edits without asking again"
              >
                <FastForward aria-hidden size={13} />
                Approve this turn
              </button>
            )}
            {isWeb && (
              <button
                className="approval-secondary"
                onClick={approveRemainingWeb}
                title="Allow this and the rest of this turn's web searches and page reads"
              >
                <FastForward aria-hidden size={13} />
                Allow web access this turn
              </button>
            )}
            <button
              className="approval-approve"
              onClick={() =>
                answer(
                  true,
                  editing
                    ? draft
                    : reviewed !== null && reviewed !== approval.proposedContent
                      ? reviewed
                      : undefined,
                )
              }
            >
              <ShieldCheck aria-hidden size={14} />
              {editing
                ? "Apply my version"
                : reviewed !== null && reviewed !== approval.proposedContent
                  ? "Apply kept changes"
                  : "Approve"}
            </button>
            {!editing && approval.toolName && (
              <button className="approval-secondary" onClick={() => answer(true, undefined, true)}>
                Allow for this session
              </button>
            )}
            {!editing && approval.allowPrefix && (
              <button
                className="approval-secondary"
                title="Also run this kind of command without asking in this folder. You can remove it in Settings > Permissions."
                onClick={() => answer(true, undefined, undefined, { alwaysAllow: true })}
              >
                Always allow <code>{approval.allowPrefix}</code>
              </button>
            )}
          </footer>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
