import { useEffect, useState } from "react";
import {
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  FileText,
  Image as ImageIcon,
  Pencil,
  PenSquare,
  RotateCcw,
  Undo2,
} from "lucide-react";
import { authToken } from "../api/client";
import { openInCanvas } from "../lib/canvas";
import { useSession, type AssistantMessage, type UserMessage } from "../store/session";
import type { AttachmentInfo } from "../ws/events";
import { RewindDialog } from "./RewindDialog";

function CopyButton({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 1600);
    return () => window.clearTimeout(timer);
  }, [copied]);
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      // Clipboard access may be denied by the desktop shell.
    }
  }
  return (
    <button onClick={() => void copy()} aria-label={label}>
      {copied ? <Check aria-hidden size={12} /> : <Copy aria-hidden size={12} />}
      {copied ? "Copied" : "Copy"}
    </button>
  );
}

/** ‹ 2 / 3 › between the versions of one prompt. */
function BranchSwitcher({ item }: { item: UserMessage }) {
  const busy = useSession((state) => state.busy);
  const selectBranch = useSession((state) => state.selectBranch);
  const branch = item.branch;
  if (!branch || branch.count < 2) return null;
  const previous = branch.siblings[branch.index - 1];
  const next = branch.siblings[branch.index + 1];
  return (
    <span className="branch-switcher" role="group" aria-label="Versions of this message">
      <button
        aria-label="Previous version"
        disabled={busy || previous === undefined}
        onClick={() => previous !== undefined && selectBranch(previous)}
      >
        <ChevronLeft aria-hidden size={13} />
      </button>
      <span aria-live="polite">
        {branch.index + 1} / {branch.count}
      </span>
      <button
        aria-label="Next version"
        disabled={busy || next === undefined}
        onClick={() => next !== undefined && selectBranch(next)}
      >
        <ChevronRight aria-hidden size={13} />
      </button>
    </span>
  );
}

export function PromptControls({ item }: { item: UserMessage }) {
  const busy = useSession((state) => state.busy);
  const startEdit = useSession((state) => state.startEdit);
  const coding = useSession((state) => state.mode === "coding");
  const [rewinding, setRewinding] = useState(false);
  return (
    <div className="message-actions">
      <BranchSwitcher item={item} />
      <CopyButton text={item.text} label="Copy message" />
      {item.seq !== undefined && (
        <button
          onClick={() => item.seq !== undefined && startEdit(item.seq)}
          disabled={busy}
          aria-label="Edit message"
          title="Edit and resend. The current answer is kept as another version."
        >
          <Pencil aria-hidden size={12} />
          Edit
        </button>
      )}
      {coding && item.seq !== undefined && (
        <button
          onClick={() => setRewinding(true)}
          disabled={busy}
          aria-label="Rewind to this message"
          title="Go back to this message: its files, the conversation, or both."
        >
          <Undo2 aria-hidden size={12} />
          Rewind
        </button>
      )}
      {rewinding && item.seq !== undefined && (
        <RewindDialog seq={item.seq} onClose={() => setRewinding(false)} />
      )}
    </div>
  );
}

/** The prompt that started this answer's turn, for its run and regenerate. */
function usePromptBefore(answerId: string): UserMessage | null {
  return useSession((state) => {
    const index = state.timeline.findIndex((entry) => entry.id === answerId);
    for (let i = index - 1; i >= 0; i--) {
      const entry = state.timeline[i];
      if (entry.kind === "user") return entry;
    }
    return null;
  });
}

function useIsLastAnswer(answerId: string): boolean {
  return useSession((state) => {
    for (let i = state.timeline.length - 1; i >= 0; i--) {
      const entry = state.timeline[i];
      if (entry.kind === "assistant") return entry.id === answerId;
      if (entry.kind === "user") return false;
    }
    return false;
  });
}

export function AnswerControls({ item }: { item: AssistantMessage }) {
  const busy = useSession((state) => state.busy);
  const regenerate = useSession((state) => state.regenerate);
  const prompt = usePromptBefore(item.id);
  const isLast = useIsLastAnswer(item.id);
  return (
    <>
      <div className="message-actions">
        <CopyButton text={item.text} label="Copy answer" />
        <button
          onClick={() =>
            void openInCanvas({
              title: prompt?.text.split("\n")[0].slice(0, 80) || "Answer",
              content: item.text,
              language: "markdown",
            })
          }
          aria-label="Open answer in a canvas"
          title="Edit and keep versions of this answer in a canvas"
        >
          <PenSquare aria-hidden size={12} />
          Canvas
        </button>
        {isLast && prompt?.seq !== undefined && (
          <button
            onClick={() => void regenerate()}
            disabled={busy}
            aria-label="Regenerate answer"
            title="Ask again. This answer is kept as another version."
          >
            <RotateCcw aria-hidden size={12} />
            Regenerate
          </button>
        )}
      </div>
    </>
  );
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** An authenticated image thumbnail; <img src> cannot carry the bearer token. */
function useAttachmentUrl(attachment: AttachmentInfo): string | null {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (attachment.kind !== "image") return;
    let current = true;
    let objectUrl: string | null = null;
    void (async () => {
      const token = await authToken();
      const response = await fetch(
        `/api/v1/attachments/${encodeURIComponent(attachment.id)}/content`,
        { headers: token ? { authorization: `Bearer ${token}` } : {}, cache: "force-cache" },
      );
      if (!response.ok || !current) return;
      objectUrl = URL.createObjectURL(await response.blob());
      if (current) setUrl(objectUrl);
    })().catch(() => undefined);
    return () => {
      current = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [attachment.id, attachment.kind]);
  return url;
}

export function attachmentSummary(attachment: AttachmentInfo): string {
  const parts = [formatBytes(attachment.byte_size)];
  if (attachment.kind === "pdf" && attachment.pages) {
    parts.unshift(`${attachment.pages} page${attachment.pages === 1 ? "" : "s"}`);
  }
  return parts.join(" · ");
}

export function AttachmentChip({
  attachment,
  onRemove,
}: {
  attachment: AttachmentInfo;
  onRemove?: () => void;
}) {
  const url = useAttachmentUrl(attachment);
  return (
    <span className="attachment-chip" title={attachment.preview ?? attachment.filename}>
      {url ? (
        <img src={url} alt="" />
      ) : attachment.kind === "image" ? (
        <ImageIcon aria-hidden size={14} />
      ) : (
        <FileText aria-hidden size={14} />
      )}
      <span>
        <strong>{attachment.filename}</strong>
        <small>{attachmentSummary(attachment)}</small>
      </span>
      {onRemove && (
        <button onClick={onRemove} aria-label={`Remove ${attachment.filename}`}>
          ×
        </button>
      )}
    </span>
  );
}

export function AttachmentList({ attachments }: { attachments: AttachmentInfo[] }) {
  if (!attachments.length) return null;
  return (
    <div className="attachment-list" aria-label="Attached files">
      {attachments.map((attachment) => (
        <AttachmentChip key={attachment.id} attachment={attachment} />
      ))}
    </div>
  );
}
