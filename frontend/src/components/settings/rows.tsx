import { useEffect, useId, useState, type KeyboardEvent, type ReactNode } from "react";
import type { AppSettings } from "../../api/types";

/** Every section that edits the settings draft takes this pair. */
export interface DraftProps {
  draft: AppSettings;
  setDraft: (settings: AppSettings) => void;
}

/** What is wrong with a field, or what it is waiting for, under the field. */
function FieldNote({ id, tone, children }: { id: string; tone?: "error"; children: ReactNode }) {
  return (
    <p id={id} className={`setting-note ${tone ?? ""}`}>
      {children}
    </p>
  );
}

/**
 * A text field. With `check`, text the backend would refuse is held here and
 * says what is wrong instead of being passed on: every section is saved
 * together, so one half-typed address would stop all of them saving.
 */
export function TextRow({
  label,
  value,
  onChange,
  mono,
  secret,
  readOnly,
  maxLength,
  check,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  mono?: boolean;
  secret?: boolean;
  readOnly?: boolean;
  maxLength?: number;
  /** What is wrong with this text, or null when it can be saved. */
  check?: (value: string) => string | null;
}) {
  const [held, setHeld] = useState<string | null>(null);
  const noteId = useId();
  // A new value from outside replaces what was held.
  useEffect(() => setHeld(null), [value]);
  const problem = held === null ? null : (check?.(held) ?? null);

  return (
    <>
      <label className="setting-row">
        <span>{label}</span>
        <input
          className={mono ? "mono" : ""}
          type={secret ? "password" : "text"}
          autoComplete={secret ? "new-password" : undefined}
          value={held ?? value}
          readOnly={readOnly}
          maxLength={maxLength}
          aria-invalid={problem ? true : undefined}
          aria-describedby={problem ? noteId : undefined}
          onChange={(event) => {
            const next = event.target.value;
            if (check?.(next)) {
              setHeld(next);
              return;
            }
            setHeld(null);
            onChange(next);
          }}
          onBlur={() => setHeld(null)}
        />
      </label>
      {problem && (
        <FieldNote id={noteId} tone="error">
          {problem}
        </FieldNote>
      )}
    </>
  );
}

const plain = new Intl.NumberFormat("en", { maximumFractionDigits: 6 });

/** Why `raw` cannot be this setting, in words, or null when it can. */
function numberProblem(
  raw: string,
  { step, min, max }: { step: number; min?: number; max?: number },
): string | null {
  const next = Number(raw);
  const whole = Number.isInteger(step);
  if (
    raw.trim() !== "" &&
    Number.isFinite(next) &&
    (min === undefined || next >= min) &&
    (max === undefined || next <= max) &&
    (!whole || Number.isInteger(next))
  ) {
    return null;
  }
  const kind = whole ? "a whole number" : "a number";
  if (min !== undefined && max !== undefined) {
    return `Enter ${kind} from ${plain.format(min)} to ${plain.format(max)}.`;
  }
  if (min !== undefined) return `Enter ${kind}, ${plain.format(min)} or more.`;
  if (max !== undefined) return `Enter ${kind}, ${plain.format(max)} or less.`;
  return `Enter ${kind}.`;
}

/**
 * A number, passed on only while it is one this setting can hold.
 *
 * The field keeps its own text while it is being edited. Driving it straight
 * from `value` made clearing it impossible, and passing every keystroke on
 * wrote numbers nobody meant: "0" on the way to "0.9" scaled the interface to
 * nothing, and "abc", which a browser reports as an empty string, became 0.
 *
 * `commit="blur"` waits for Enter or for the field to be left. It is for a
 * setting that acts as soon as it is saved: with 3 saved on the way to 30,
 * a retention limit deletes history. There, `onChange` may return false (or a
 * promise of it) to refuse the number, and the old one comes back.
 */
export function NumberRow({
  label,
  value,
  onChange,
  step = 1,
  min,
  max,
  commit = "change",
}: {
  label: string;
  value: number;
  onChange: (value: number) => void | boolean | Promise<void | boolean>;
  step?: number;
  min?: number;
  max?: number;
  commit?: "change" | "blur";
}) {
  const [text, setText] = useState(String(value));
  const noteId = useId();
  useEffect(
    // "1.50" is already 1.5: leave it as typed.
    () =>
      setText((current) =>
        current.trim() !== "" && Number(current) === value ? current : String(value),
      ),
    [value],
  );

  const problem = numberProblem(text, { step, min, max });
  const waiting = commit === "blur" && !problem && Number(text) !== value;
  const note = problem ?? (waiting ? "Press Enter to apply." : null);

  async function settle() {
    if (problem || !waiting) {
      setText(String(value));
      return;
    }
    if ((await onChange(Number(text))) === false) setText(String(value));
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key !== "Enter" || commit !== "blur") return;
    event.preventDefault();
    // Leaving the field is what applies it; one path for both.
    event.currentTarget.blur();
  }

  return (
    <>
      <label className="setting-row">
        <span>{label}</span>
        <input
          type="number"
          step={step}
          min={min}
          max={max}
          value={text}
          aria-invalid={problem ? true : undefined}
          aria-describedby={note ? noteId : undefined}
          onChange={(event) => {
            const raw = event.target.value;
            setText(raw);
            if (commit === "change" && !numberProblem(raw, { step, min, max })) {
              void onChange(Number(raw));
            }
          }}
          onKeyDown={onKeyDown}
          onBlur={() => void settle()}
          // Scrolling the page with the pointer over a focused number field
          // steps the number. Let go of it instead.
          onWheel={(event) => event.currentTarget.blur()}
        />
      </label>
      {note && (
        <FieldNote id={noteId} tone={problem ? "error" : undefined}>
          {note}
        </FieldNote>
      )}
    </>
  );
}

/** The entries in a one-per-line box: trimmed, without the blank lines. */
export function linesOf(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

/**
 * A list, one entry per line. The box keeps exactly what is typed and passes
 * on the entries in it: rebuilding the text from the entries at each keystroke
 * took out every space and new line as it was typed, so "npm test" could only
 * be pasted.
 */
export function LinesRow({
  label,
  lines,
  onChange,
  rows = 3,
  maxLines,
  maxLength,
  placeholder,
  hint,
}: {
  label: string;
  lines: readonly string[];
  onChange: (lines: string[]) => void;
  rows?: number;
  /** How many entries, and how many characters in one, can be saved. */
  maxLines: number;
  maxLength: number;
  placeholder?: string;
  hint?: ReactNode;
}) {
  const saved = lines.join("\n");
  const [text, setText] = useState(saved);
  const noteId = useId();
  useEffect(
    () => setText((current) => (linesOf(current).join("\n") === saved ? current : saved)),
    [saved],
  );

  function problemIn(entries: readonly string[]): string | null {
    if (entries.length > maxLines) {
      return `Keep this to ${maxLines} lines. The last ${entries.length - maxLines} cannot be saved.`;
    }
    const long = entries.find((entry) => entry.length > maxLength);
    return long
      ? `“${long.slice(0, 24)}…” is longer than ${maxLength} characters and cannot be saved.`
      : null;
  }
  const problem = problemIn(linesOf(text));

  return (
    <>
      <label className="setting-row setting-row-stacked">
        <span>{label}</span>
        <textarea
          rows={rows}
          className="mono"
          spellCheck={false}
          placeholder={placeholder}
          value={text}
          aria-invalid={problem ? true : undefined}
          aria-describedby={problem ? noteId : undefined}
          onChange={(event) => {
            setText(event.target.value);
            const entries = linesOf(event.target.value);
            if (!problemIn(entries) && entries.join("\n") !== saved) onChange(entries);
          }}
        />
        {hint && <small>{hint}</small>}
      </label>
      {problem && (
        <FieldNote id={noteId} tone="error">
          {problem}
        </FieldNote>
      )}
    </>
  );
}

/**
 * `onChange` may return `false` to reject the new value.
 *
 * The <select> has already moved by the time a handler asks the user to
 * confirm, and rejecting changes no state, so nothing re-renders to put it
 * back and the control would sit there displaying a setting that was never
 * applied. Restoring it by hand is the only way back.
 */
export function SelectRow({
  label,
  value,
  onChange,
  options,
  labels,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void | boolean | Promise<void | boolean>;
  options: readonly string[];
  /** Display names for stored values; defaults to the value, de-underscored. */
  labels?: Record<string, string>;
}) {
  return (
    <label className="setting-row">
      <span>{label}</span>
      <select
        value={value}
        onChange={(event) => {
          const element = event.currentTarget;
          const previous = value;
          void Promise.resolve(onChange(element.value)).then((accepted) => {
            if (accepted === false) element.value = previous;
          });
        }}
      >
        {options.map((option) => (
          <option value={option} key={option}>
            {labels?.[option] ?? option.replaceAll("_", " ")}
          </option>
        ))}
      </select>
    </label>
  );
}

export function ToggleRow({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (value: boolean) => void;
}) {
  return (
    <label className="toggle-row">
      <span>{label}</span>
      <input
        type="checkbox"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
      />
    </label>
  );
}
