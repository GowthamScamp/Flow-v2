import { useEffect, useId, useRef, useState, type RefObject } from "react";
import { FolderOpen, Hand, ImageIcon, MonitorSmartphone, ShieldCheck, X } from "lucide-react";
import { useAttachmentImageUrl } from "../hooks/useAttachmentImage";
import type { ApprovalGrant, PendingApproval } from "../store/session";
import { ImageLightbox } from "./ToolImages";

/**
 * The approval card for Flow's hands on an app: using one at all (the grant
 * card), and one action in it (the computer or browser action card), with
 * Take over where it is offered. A folder grant (read or edit) uses the same
 * card. Plain words throughout (UX.md §2): what Flow
 * wants to do, in which app, why it asks, and what each button does.
 */

/** Flow never does these itself; the card offers Take over instead of Allow. */
const NEVER_TAGS = new Set(["password_field", "system_keys", "blocked_app"]);

/** Each risk tag (backend/app/access/risk.py), as the card says it. */
export const RISK_TAG_LABEL: Record<string, string> = {
  sends_message: "Sends a message",
  password_field: "Password field",
  types_text: "Types text",
  consequential_control: "May not be undoable",
  system_keys: "System keys",
  blocked_app: "Blocked app",
  foreground: "Brings the window to the front",
  sign_in: "Sign-in page",
  submits_form: "Submits a form",
  read_only_mode: "Read-only mode",
  outside_grants: "Outside your folders",
  sends_or_changes: "Sends or changes something",
};

/** A tag the list above does not know yet still reads as words. */
export function riskTagLabel(tag: string): string {
  const known = RISK_TAG_LABEL[tag];
  if (known) return known;
  const words = tag.replace(/[_-]+/g, " ").trim();
  return words ? words[0].toUpperCase() + words.slice(1) : tag;
}

const GRANT_PATTERN = /^(look|act|read|edit)_(task|always)$/;

/** The grants an approval offers, in the order the card lists them. */
export function grantOffers(offers: readonly string[]): ApprovalGrant[] {
  return offers.filter((offer): offer is ApprovalGrant => GRANT_PATTERN.test(offer));
}

/** An approval about an app or the screen rather than a file or command. */
export function isAppApproval(approval: PendingApproval): boolean {
  return Boolean(
    approval.targetApp ||
    approval.previewAttachmentId ||
    approval.riskTags?.length ||
    approval.offers?.length,
  );
}

type Level = "look" | "act" | "read" | "edit";
type Scope = "task" | "always";

const LEVELS: { value: Level; label: string; hint: string }[] = [
  { value: "look", label: "Look", hint: "See its window and read what is on it" },
  { value: "act", label: "Look and act", hint: "Also click, type and press keys in it" },
  { value: "read", label: "Read", hint: "Open and read the files in it" },
  { value: "edit", label: "Read and edit", hint: "Also create, change and move files in it" },
];

/** A folder grant reads or edits; an app grant looks or acts. */
function isFolderLevel(level: string): boolean {
  return level === "read" || level === "edit";
}

const SCOPES: { value: Scope; label: string; hint: string }[] = [
  { value: "task", label: "This task", hint: "Until this task ends" },
  { value: "always", label: "Always", hint: "Until you remove it in Settings → Access → Apps" },
];

export interface AppApprovalAnswer {
  grant?: ApprovalGrant;
  takeOver?: boolean;
  message?: string;
}

/**
 * Render with `key={approval.id}`: a new request starts again from the
 * narrowest grant it offers, with no note.
 */
export function AppApprovalCard({
  approval,
  onAnswer,
  denyRef,
}: {
  approval: PendingApproval;
  onAnswer: (approved: boolean, answer: AppApprovalAnswer) => void;
  /** Where focus starts: saying no is the safe default. */
  denyRef?: RefObject<HTMLButtonElement>;
}) {
  const offers = approval.offers ?? [];
  const tags = approval.riskTags ?? [];
  const grants = grantOffers(offers);
  const levels = LEVELS.filter((level) => grants.some((grant) => grant.startsWith(level.value)));
  const canTakeOver = offers.includes("take_over");
  const never = tags.some((tag) => NEVER_TAGS.has(tag));
  const folder = grants.some((grant) => isFolderLevel(grant.split("_")[0]));
  const app = approval.targetApp?.trim() || (folder ? "this folder" : "this app");

  const [level, setLevel] = useState<Level>(levels[0]?.value ?? "look");
  const scopes = SCOPES.filter((scope) => grants.includes(`${level}_${scope.value}`));
  const [scope, setScope] = useState<Scope>("task");
  const [note, setNote] = useState("");
  const [preview, setPreview] = useState(false);
  const levelName = useId();
  const scopeName = useId();

  // A level offered only for this task (or only always) keeps a valid scope.
  const chosenScope = scopes.some((item) => item.value === scope)
    ? scope
    : (scopes[0]?.value ?? "task");
  const grant = grants.length ? (`${level}_${chosenScope}` as ApprovalGrant) : undefined;

  const allow = () => onAnswer(true, grant ? { grant } : {});
  const deny = () => onAnswer(false, note.trim() ? { message: note } : {});
  const takeOver = () => onAnswer(false, { takeOver: true });

  // Alt+A allows and Alt+D denies from anywhere in the card (UX.md §10). The
  // listener reads the latest answers through a ref, so it is added once.
  const root = useRef<HTMLDivElement>(null);
  const keys = useRef({ allow, deny, never });
  keys.current = { allow, deny, never };
  useEffect(() => {
    const element = root.current;
    if (!element) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (!event.altKey || event.ctrlKey || event.metaKey) return;
      const key = event.key.toLowerCase();
      if (key === "a" && !keys.current.never) {
        event.preventDefault();
        keys.current.allow();
      } else if (key === "d") {
        event.preventDefault();
        keys.current.deny();
      }
    };
    element.addEventListener("keydown", onKey);
    return () => element.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="app-approval" ref={root}>
      <header>
        <p className="approval-kind">
          {folder ? (
            <FolderOpen aria-hidden size={15} />
          ) : (
            <MonitorSmartphone aria-hidden size={15} />
          )}
          Needs you ·{" "}
          {approval.targetApp ? approval.targetApp : folder ? "A folder" : "Your screen"}
        </p>
        <h2 className="approval-summary app-approval-summary" id="approval-summary">
          {approval.summary}
        </h2>
        {tags.length > 0 && (
          <ul className="risk-tags" aria-label="Why Flow asks">
            {tags.map((tag) => (
              <li key={tag} className={`risk-tag ${NEVER_TAGS.has(tag) ? "never" : ""}`}>
                {riskTagLabel(tag)}
              </li>
            ))}
          </ul>
        )}
        {approval.source && (
          <p className="approval-risk">
            <strong>Suggested by:</strong> {approval.source}
          </p>
        )}
        {never && (
          <p className="approval-risk" id="approval-risk">
            Flow never does this itself.
            {canTakeOver ? " Take over to do it yourself; Flow waits until you are done." : ""}
          </p>
        )}
      </header>

      <div className="approval-body">
        {approval.previewAttachmentId && (
          <PreviewImage
            id={approval.previewAttachmentId}
            app={app}
            onOpen={() => setPreview(true)}
          />
        )}
        {preview && approval.previewAttachmentId && (
          <ImageLightbox
            images={[approval.previewAttachmentId]}
            index={0}
            what={`what Flow will act on in ${app}`}
            onClose={() => setPreview(false)}
          />
        )}
        {approval.detail && <pre className="approval-preview">{approval.detail}</pre>}

        {levels.length > 0 && (
          <fieldset className="grant-choice">
            <legend>
              What Flow may do {folder ? "with" : "in"} {app}
            </legend>
            {levels.map((item) => (
              <label key={item.value}>
                <input
                  type="radio"
                  name={levelName}
                  value={item.value}
                  checked={level === item.value}
                  onChange={() => setLevel(item.value)}
                />
                <strong>{item.label}</strong>
                <small>{item.hint}</small>
              </label>
            ))}
          </fieldset>
        )}
        {scopes.length > 0 && (
          <fieldset className="grant-choice">
            <legend>For how long</legend>
            {scopes.map((item) => (
              <label key={item.value}>
                <input
                  type="radio"
                  name={scopeName}
                  value={item.value}
                  checked={chosenScope === item.value}
                  onChange={() => setScope(item.value)}
                />
                <strong>{item.label}</strong>
                <small>{item.hint}</small>
              </label>
            ))}
          </fieldset>
        )}
      </div>

      <label className="approval-note">
        <span>If you say no, tell Flow what to do instead (optional)</span>
        <input
          type="text"
          value={note}
          maxLength={2000}
          placeholder="For example: use the File menu instead"
          onChange={(event) => setNote(event.target.value)}
          onKeyDown={(event) => {
            if (event.key !== "Enter" || event.nativeEvent.isComposing || !note.trim()) return;
            event.preventDefault();
            deny();
          }}
        />
      </label>

      <footer>
        {canTakeOver && (
          <button
            type="button"
            className="approval-secondary"
            onClick={takeOver}
            title="Do this step yourself. Flow waits, then carries on from what you did."
          >
            <Hand aria-hidden size={13} />
            Take over
          </button>
        )}
        <button
          type="button"
          className="approval-reject"
          onClick={deny}
          ref={denyRef}
          aria-keyshortcuts="Alt+D"
        >
          <X aria-hidden size={14} />
          {never ? "Skip this step" : "Deny"}
        </button>
        {!never && (
          <button
            type="button"
            className="approval-approve"
            onClick={allow}
            aria-keyshortcuts="Alt+A"
          >
            <ShieldCheck aria-hidden size={14} />
            {grant ? allowLabel(grant, app) : "Allow"}
          </button>
        )}
      </footer>
    </div>
  );
}

const ALLOW_VERB: Record<Level, string> = {
  look: "looking",
  act: "looking and acting",
  read: "reading",
  edit: "reading and editing",
};

/**
 * The Allow button says exactly what it grants: "Allow looking for this task",
 * "Allow reading this folder for this task".
 */
function allowLabel(grant: ApprovalGrant, target: string): string {
  const [level, scope] = grant.split("_") as [Level, Scope];
  const object = isFolderLevel(level) ? ` ${target}` : "";
  return `Allow ${ALLOW_VERB[level]}${object}${scope === "always" ? ", always" : " for this task"}`;
}

/** The element Flow is about to act on, as the screen shows it. */
function PreviewImage({ id, app, onOpen }: { id: string; app: string; onOpen: () => void }) {
  const url = useAttachmentImageUrl(id);
  const alt = `What Flow will act on in ${app}`;
  return (
    <button
      type="button"
      className="app-approval-preview"
      onClick={onOpen}
      aria-label={`Open ${alt}`}
    >
      {url ? <img src={url} alt={alt} /> : <ImageIcon aria-hidden size={20} />}
    </button>
  );
}
