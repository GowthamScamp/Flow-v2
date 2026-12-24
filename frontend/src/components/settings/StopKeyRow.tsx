import { useState, type KeyboardEvent } from "react";
import { CircleStop, RotateCcw } from "lucide-react";

/** The stop key Flow ships with. */
export const DEFAULT_STOP_KEY = "Control+Alt+Shift+S";

/**
 * What the backend accepts (settings/models.py `DesktopSettings.stop_key`):
 * two or three modifiers, then one letter or digit, as an Electron accelerator.
 */
export const STOP_KEY_PATTERN =
  /^(?:(?:Control|Ctrl|Alt|Shift|Super|CommandOrControl)\+){2,3}[A-Z0-9]$/;

export function isValidStopKey(value: string): boolean {
  return value.length >= 3 && value.length <= 60 && STOP_KEY_PATTERN.test(value);
}

/** A key press as an accelerator; null while only modifiers are down. */
export function acceleratorFromKey(event: {
  ctrlKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
  metaKey: boolean;
  code: string;
}): string | null {
  const key = /^Key([A-Z])$/.exec(event.code)?.[1] ?? /^Digit([0-9])$/.exec(event.code)?.[1];
  if (!key) return null;
  const modifiers = [
    event.ctrlKey && "Control",
    event.altKey && "Alt",
    event.shiftKey && "Shift",
    event.metaKey && "Super",
  ].filter((item): item is string => Boolean(item));
  return [...modifiers, key].join("+");
}

/** "Control+Alt+Shift+S" as Windows writes it: Ctrl+Alt+Shift+S. */
export function stopKeyLabel(value: string): string {
  return value
    .split("+")
    .map((part) =>
      part === "Control" || part === "CommandOrControl" ? "Ctrl" : part === "Super" ? "Win" : part,
    )
    .join("+");
}

const MODIFIER_CODES = /^(Control|Alt|Shift|Meta|OS)(Left|Right)?$/;

/**
 * Shortcuts → Stop key: one key combination that stops whatever Flow is doing,
 * from any app. A recorder rather than a text box, so what is saved is what
 * was pressed, checked against the same rule the backend uses.
 */
export function StopKeyRow({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  const [recording, setRecording] = useState(false);
  const [message, setMessage] = useState("");
  const current = value || DEFAULT_STOP_KEY;

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    if (!recording) return;
    if (event.key === "Tab") return;
    event.preventDefault();
    event.stopPropagation();
    if (event.key === "Escape" && !event.ctrlKey && !event.altKey && !event.shiftKey) {
      setRecording(false);
      setMessage("");
      return;
    }
    if (MODIFIER_CODES.test(event.code)) return;
    const pressed = acceleratorFromKey(event);
    if (!pressed || !isValidStopKey(pressed)) {
      setMessage(
        `${pressed ? stopKeyLabel(pressed) : "That key"} can't be the stop key. Hold two or three of Ctrl, Alt, Shift and Win, then press a letter or a digit.`,
      );
      return;
    }
    setRecording(false);
    setMessage(`The stop key is now ${stopKeyLabel(pressed)}.`);
    onChange(pressed);
  }

  return (
    <div className="settings-subsection">
      <div className="settings-subsection-heading">
        <div>
          <strong>Stop key</strong>
          <p>
            Stops whatever Flow is doing, from any app. Flow holds the key only while it is working,
            so your other apps keep it the rest of the time.
          </p>
        </div>
      </div>
      <div className="stop-key-row">
        <CircleStop aria-hidden size={16} />
        <kbd className="stop-key-value" aria-label={`Stop key: ${stopKeyLabel(current)}`}>
          {stopKeyLabel(current)}
        </kbd>
        <button
          type="button"
          className={recording ? "stop-key-record recording" : "stop-key-record"}
          aria-pressed={recording}
          data-keeps-escape={recording || undefined}
          onClick={() => {
            setRecording((on) => !on);
            setMessage("");
          }}
          onBlur={() => setRecording(false)}
          onKeyDown={onKeyDown}
        >
          {recording ? "Press the new keys… (Esc cancels)" : "Change"}
        </button>
        <button
          type="button"
          className="quiet-action"
          disabled={current === DEFAULT_STOP_KEY}
          onClick={() => {
            onChange(DEFAULT_STOP_KEY);
            setMessage(`The stop key is back to ${stopKeyLabel(DEFAULT_STOP_KEY)}.`);
          }}
        >
          <RotateCcw aria-hidden size={12} />
          Reset to {stopKeyLabel(DEFAULT_STOP_KEY)}
        </button>
      </div>
      <p className="field-help" role="status">
        {message}
      </p>
    </div>
  );
}
