import { useEffect, useState } from "react";
import type { AppSettings } from "../../api/types";

/** Every section that edits the settings draft takes this pair. */
export interface DraftProps {
  draft: AppSettings;
  setDraft: (settings: AppSettings) => void;
}

export function TextRow({
  label,
  value,
  onChange,
  mono,
  secret,
  readOnly,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  mono?: boolean;
  secret?: boolean;
  readOnly?: boolean;
}) {
  return (
    <label className="setting-row">
      <span>{label}</span>
      <input
        className={mono ? "mono" : ""}
        type={secret ? "password" : "text"}
        autoComplete={secret ? "new-password" : undefined}
        value={value}
        readOnly={readOnly}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}

export function NumberRow({
  label,
  value,
  onChange,
  step = 1,
  min,
  max,
}: {
  label: string;
  value: number;
  onChange: (value: number) => void;
  step?: number;
  min?: number;
  max?: number;
}) {
  // The field keeps its own text while it is being edited.
  //
  // Driving it straight from `value` made clearing it impossible -- the
  // re-render put the old number back on the next keystroke -- and the guard
  // that was meant to reject junk did not: a browser reports an unparseable
  // entry in a number input as the empty string, and `Number("")` is 0, which
  // is finite. So typing "abc" into "Maximum agent turns" silently wrote 0,
  // below the field's own minimum, and the failure only surfaced later as a
  // validation error from the backend.
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);

  return (
    <label className="setting-row">
      <span>{label}</span>
      <input
        type="number"
        step={step}
        min={min}
        max={max}
        value={text}
        onChange={(event) => {
          const raw = event.target.value;
          setText(raw);
          if (raw.trim() === "") return;
          const next = Number(raw);
          if (Number.isFinite(next)) onChange(next);
        }}
        onBlur={() => setText(String(value))}
      />
    </label>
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
  options: string[];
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
