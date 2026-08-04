import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Paperclip, Send, Square } from "lucide-react";
import { useSession } from "../store/session";
import { useComposer } from "../store/composer";

interface Attachment {
  name: string;
  content: string;
  truncated: boolean;
}

const MAX_ATTACHMENTS = 4;
const MAX_ATTACHMENT_BYTES = 1_048_576;
const MAX_ATTACHMENT_CHARS = 12_000;
const MAX_ATTACHMENT_TOTAL_CHARS = 40_000;

/** Tallest the prompt box may grow before it scrolls its own content. */
const MAX_COMPOSER_HEIGHT = 216;

/**
 * Grow the prompt box to fit what has been typed, and no further.
 *
 * A `<textarea rows={1}>` keeps its one-line intrinsic height forever and
 * scrolls its own content, so a two-line prompt was read through a slot barely
 * taller than the caret. The height has to be measured and assigned; there is
 * no CSS-only equivalent.
 *
 * The reset before measuring is `0px`, not `auto`. `scrollHeight` never reports
 * less than the element's own padding box, so it can only be trusted once that
 * box has been collapsed — and `auto` does not collapse it: it resolves through
 * `rows`, `min-height`, and intrinsic sizing, any one of which can hold the box
 * open and make an *empty* textarea measure its way straight to the ceiling.
 * That is what happened here. From `0px` the reading is content plus padding
 * and nothing else, and the bounds are applied in JS rather than left to CSS,
 * so the height is decided in one place that a test can pin.
 */
function useAutoGrow(
  ref: React.RefObject<HTMLTextAreaElement | null>,
  value: string
): void {
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;

    const apply = () => {
      element.style.height = "0px";
      const content = element.scrollHeight;
      element.style.height = `${Math.min(content, MAX_COMPOSER_HEIGHT)}px`;
      // Only scroll once there is genuinely more text than fits, so a short
      // prompt never shows a scrollbar it does not need.
      element.style.overflowY = content > MAX_COMPOSER_HEIGHT ? "auto" : "hidden";
    };

    apply();

    // One pass is not enough. At mount the composer is measured before the
    // resizable panels have taken their stored sizes and before the webfont has
    // swapped in, and a reading taken then can be wildly too large — it landed
    // on the ceiling and stayed there, because the only trigger to re-measure
    // was the text changing and an untouched prompt never changes. Re-measure
    // once the frame has settled, and again whenever the window resizes, since
    // a narrower composer rewraps the same text onto more lines.
    const frame = requestAnimationFrame(apply);
    window.addEventListener("resize", apply);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", apply);
    };
  }, [ref, value]);
}

/** The prompt input at the bottom of the conversation. Enter sends; Shift+Enter newlines. */
export function Composer() {
  const text = useComposer((state) => state.draft);
  const setText = useComposer((state) => state.setDraft);
  const clearDraft = useComposer((state) => state.clearDraft);
  const setDraftContext = useComposer((state) => state.setContext);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [attachmentStatus, setAttachmentStatus] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const busy = useSession((s) => s.busy);
  const stopping = useSession((s) => s.stopping);
  const connected = useSession((s) => s.connected);
  const sessionId = useSession((s) => s.sessionId);
  const transportEnabled = useSession((s) => s.transportEnabled);
  const mode = useSession((s) => s.mode);
  const sendPrompt = useSession((s) => s.sendPrompt);
  const stop = useSession((s) => s.stop);
  const showCommands = text.trimStart().startsWith("/") && !text.includes(" ");
  useAutoGrow(inputRef, text);
  const draftContext = useMemo(
    () => (sessionId ? `session:${sessionId}` : `draft:${mode}`),
    [mode, sessionId]
  );

  useEffect(() => {
    setDraftContext(draftContext);
    setAttachments([]);
    setAttachmentStatus("");
  }, [draftContext, setDraftContext]);

  async function submit() {
    if ((!text.trim() && !attachments.length) || busy) return;
    const expanded = text.trim()
      ? expandSlashCommand(text.trim())
      : "Review the attached files and help with their contents.";
    const attachmentBlock = attachments.length
      ? `\n\n${attachments.map((item) => (
          `[BEGIN USER ATTACHMENT: ${item.name}${item.truncated ? " (truncated)" : ""}]\n` +
          `${item.content}\n[END USER ATTACHMENT: ${item.name}]`
        )).join("\n\n")}`
      : "";
    if (!(await sendPrompt(expanded + attachmentBlock))) {
      setAttachmentStatus("The connection changed before the prompt was sent. Your draft is preserved.");
      return;
    }
    clearDraft();
    setAttachments([]);
    setAttachmentStatus("");
  }

  async function attach(files: FileList | null) {
    const selected = Array.from(files ?? []).slice(0, MAX_ATTACHMENTS);
    if (!selected.length) return;
    let remaining = MAX_ATTACHMENT_TOTAL_CHARS;
    const next: Attachment[] = [];
    for (const file of selected) {
      if (remaining <= 0) break;
      try {
        // Never materialize an arbitrarily large user-selected file in renderer
        // memory. Workspace files should be referenced with @file instead.
        const raw = await file.slice(0, MAX_ATTACHMENT_BYTES).text();
        if (raw.includes("\0")) {
          setAttachmentStatus(`${file.name} looks binary and was not attached.`);
          continue;
        }
        const limit = Math.min(MAX_ATTACHMENT_CHARS, remaining);
        const content = raw.slice(0, limit);
        next.push({
          name: safeAttachmentName(file.name),
          content,
          truncated: file.size > MAX_ATTACHMENT_BYTES || raw.length > limit,
        });
        remaining -= content.length;
      } catch {
        setAttachmentStatus(`Could not read ${file.name}.`);
      }
    }
    setAttachments(next);
    if (selected.length > MAX_ATTACHMENTS || next.some((item) => item.truncated)) {
      setAttachmentStatus("Attachments were bounded to keep the prompt within the 64 KiB limit.");
    } else if (next.length) {
      setAttachmentStatus(`${next.length} local text attachment${next.length === 1 ? "" : "s"} ready.`);
    }
  }

  return (
    <div className="composer">
      {showCommands && (
        <div className="slash-menu" role="listbox" aria-label="Slash commands">
          {[
            ["/plan", "Create or update the run plan"],
            ["/research", "Request sourced research"],
            ["/test", "Run configured repository checks"],
          ].map(([command, detail]) => (
            <button key={command} onClick={() => setText(`${command} `)}>
              <code>{command}</code>
              <span>{detail}</span>
            </button>
          ))}
        </div>
      )}

      {(attachments.length > 0 || attachmentStatus) && (
        <div className="attachment-strip" aria-live="polite">
          {attachments.map((item, index) => (
            <span key={`${item.name}:${index}`}>
              <code>{item.name}</code>
              {item.truncated && <em>trimmed</em>}
              <button
                onClick={() =>
                  setAttachments((items) => items.filter((_, itemIndex) => itemIndex !== index))
                }
                aria-label={`Remove ${item.name}`}
              >
                ×
              </button>
            </span>
          ))}
          {attachmentStatus && <small>{attachmentStatus}</small>}
        </div>
      )}

      <div className="composer-row">
        <input
          ref={fileRef}
          type="file"
          multiple
          className="sr-only"
          onChange={(event) => {
            void attach(event.target.files);
            event.target.value = "";
          }}
        />
        <textarea
          ref={inputRef}
          className="composer-input"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.nativeEvent.isComposing) return;
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void submit();
            }
          }}
          rows={1}
          placeholder={
            connected || (transportEnabled && !sessionId)
              ? mode === "research"
                ? "Ask a research question, or use /commands…"
                : "Ask, @file, or use /commands…"
              : transportEnabled
                ? "Reconnecting…"
                : "Connect a model in Settings to start"
          }
        />
        {/* Controls sit inside the same rounded field as the text, so the
            composer reads as one object and the field keeps the full width for
            the prompt itself. */}
        <div className="composer-actions">
          <button
            className="composer-tool"
            onClick={() => fileRef.current?.click()}
            title="Attach file context"
            aria-label="Attach file context"
          >
            <Paperclip aria-hidden size={16} />
          </button>
          <span className="composer-actions-spacer" />
          {/* While a turn runs, Send becomes Stop — always reachable, never
              hidden behind a menu, so a runaway loop is one click from
              halting. */}
          {busy ? (
            <button
              className="composer-stop"
              onClick={stop}
              disabled={stopping}
              title="Stop the current turn"
            >
              <Square aria-hidden size={13} />
              {stopping ? "Stopping…" : "Stop"}
            </button>
          ) : (
            <button
              className="composer-send"
              onClick={() => void submit()}
              disabled={
                (!transportEnabled && !connected) ||
                busy ||
                (!text.trim() && !attachments.length)
              }
            >
              <Send aria-hidden size={14} />
              Send
            </button>
          )}
        </div>
      </div>
      {/* Enter-sends is not a safe thing to discover by accident when a half
          written prompt is on screen. The hint occupies its line at all times
          and only fades in on focus, so revealing it cannot shift the
          transcript underneath. */}
      <p className="composer-hint" aria-hidden>
        <kbd>Enter</kbd> to send · <kbd>Shift</kbd>+<kbd>Enter</kbd> for a new line
      </p>
    </div>
  );
}

function safeAttachmentName(name: string): string {
  return name.replace(/[\r\n\[\]]/g, "_").slice(0, 180) || "attachment.txt";
}

function expandSlashCommand(value: string): string {
  const [command, ...rest] = value.split(/\s+/);
  const request = rest.join(" ").trim();
  if (command === "/plan") return `Create and maintain a concrete execution plan${request ? ` for: ${request}` : " for this task"}.`;
  if (command === "/research") return `Research this question using fetched, cited sources: ${request || "Ask me for the research question."}`;
  if (command === "/test") return `Run the appropriate repository tests${request ? ` for ${request}` : ""}, diagnose failures, and report the exact results.`;
  return value;
}
