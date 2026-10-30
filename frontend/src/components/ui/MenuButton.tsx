import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Check, ChevronDown } from "lucide-react";

export interface MenuChoice<T extends string> {
  value: T;
  label: string;
  /** One line under the label saying what the choice does. */
  hint?: string;
}

/**
 * A button that opens a list of choices, each with a one-line description and
 * the current one checked -- in place of a native select, whose list is drawn
 * by the operating system and cannot say what a choice means (the owner's
 * review, 2026-10-30).
 *
 * Keyboard: Enter, Space or an arrow opens it; arrows, Home and End move;
 * typing a letter jumps to the next choice starting with it; Enter or Space
 * picks; Escape or Tab closes and focus returns to the button.
 */
export function MenuButton<T extends string>({
  label,
  value,
  choices,
  onChange,
  icon,
  placement = "above",
  className,
}: {
  /** What is being chosen ("Mode"): the accessible name, with the value. */
  label: string;
  value: T;
  choices: readonly MenuChoice<T>[];
  onChange: (value: T) => void;
  icon?: ReactNode;
  /** Open above the button (in the composer) or below it. */
  placement?: "above" | "below";
  className?: string;
}) {
  const id = useId();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const current = choices.find((choice) => choice.value === value) ?? choices[0];

  useEffect(() => {
    if (!open) return undefined;
    const close = (event: PointerEvent) => {
      const target = event.target;
      if (!(target instanceof Node)) return;
      if (listRef.current?.contains(target) || buttonRef.current?.contains(target)) return;
      setOpen(false);
    };
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const item = listRef.current?.querySelectorAll<HTMLElement>("[role=menuitemradio]")[active];
    item?.focus();
  }, [open, active]);

  function show(at: number): void {
    setActive(Math.max(0, Math.min(choices.length - 1, at)));
    setOpen(true);
  }

  function close(): void {
    setOpen(false);
    buttonRef.current?.focus();
  }

  function pick(choice: MenuChoice<T>): void {
    onChange(choice.value);
    close();
  }

  const selected = Math.max(
    0,
    choices.findIndex((choice) => choice.value === value),
  );

  function onButtonKey(event: KeyboardEvent<HTMLButtonElement>): void {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      show(selected);
    }
  }

  function onListKey(event: KeyboardEvent<HTMLDivElement>): void {
    const last = choices.length - 1;
    if (event.key === "ArrowDown") setActive((at) => (at >= last ? 0 : at + 1));
    else if (event.key === "ArrowUp") setActive((at) => (at <= 0 ? last : at - 1));
    else if (event.key === "Home") setActive(0);
    else if (event.key === "End") setActive(last);
    else if (event.key === "Escape") close();
    else if (event.key === "Tab") {
      setOpen(false);
      return;
    } else if (event.key.length === 1 && /\S/.test(event.key)) {
      const letter = event.key.toLowerCase();
      const order = [...choices.slice(active + 1), ...choices.slice(0, active + 1)];
      const next = order.find((choice) => choice.label.toLowerCase().startsWith(letter));
      if (next) setActive(choices.indexOf(next));
    } else return;
    event.preventDefault();
  }

  return (
    <div className={["menu-button", className].filter(Boolean).join(" ")}>
      <button
        ref={buttonRef}
        type="button"
        className={`menu-button-trigger${open ? " open" : ""}`}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? `${id}-menu` : undefined}
        aria-label={`${label}: ${current?.label ?? ""}`}
        title={current?.hint ? `${label}: ${current.hint}` : label}
        onClick={() => (open ? setOpen(false) : show(selected))}
        onKeyDown={onButtonKey}
      >
        {icon}
        <span>{current?.label}</span>
        <ChevronDown aria-hidden size={12} className="menu-button-chevron" />
      </button>
      {open && (
        <div
          ref={listRef}
          id={`${id}-menu`}
          role="menu"
          tabIndex={-1}
          aria-label={label}
          className={`menu-list ${placement}`}
          onKeyDown={onListKey}
        >
          {choices.map((choice, index) => {
            const checked = choice.value === value;
            return (
              <div
                key={choice.value}
                role="menuitemradio"
                aria-checked={checked}
                tabIndex={index === active ? 0 : -1}
                className={`menu-item${checked ? " checked" : ""}`}
                onClick={() => pick(choice)}
                onKeyDown={(event) => {
                  if (event.key !== "Enter" && event.key !== " ") return;
                  event.preventDefault();
                  pick(choice);
                }}
                onPointerMove={() => setActive(index)}
              >
                <span className="menu-item-text">
                  <span className="menu-item-label">{choice.label}</span>
                  {choice.hint && <span className="menu-item-hint">{choice.hint}</span>}
                </span>
                <Check aria-hidden size={14} className="menu-item-check" />
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
