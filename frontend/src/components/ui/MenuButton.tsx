import * as Popover from "@radix-ui/react-popover";
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Check, ChevronDown } from "lucide-react";

export interface MenuChoice<T extends string> {
  value: T;
  label: string;
  /** One line under the label saying what the choice does. */
  hint?: string;
  /** Drawn before the label, in the list and on the button once chosen. */
  icon?: ReactNode;
  /** A choice to think twice about: drawn in the warning colour. */
  caution?: boolean;
}

/**
 * A button that opens a list of choices, each with a one-line description and
 * the current one checked -- in place of a native select, whose list is drawn
 * by the operating system and cannot say what a choice means (the owner's
 * review, 2026-10-30).
 *
 * The list is placed in the window, not in the box the button sits in: beside
 * an open side panel or on a narrow window that box would cut it off.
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
  align = "start",
  disabled = false,
  title,
  className,
}: {
  /** What is being chosen ("Mode"): the accessible name, with the value. */
  label: string;
  value: T;
  choices: readonly MenuChoice<T>[];
  onChange: (value: T) => void;
  /** Drawn on the button; without one, the current choice's own icon is. */
  icon?: ReactNode;
  /** Open above the button (in the composer) or below it. */
  placement?: "above" | "below";
  /** Which edge of the button the list lines up with. */
  align?: "start" | "end";
  disabled?: boolean;
  /** The button's tooltip, when it has more to say than the current choice. */
  title?: string;
  className?: string;
}) {
  const id = useId();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const [wanted, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const current = choices.find((choice) => choice.value === value) ?? choices[0];
  // A run that starts while the list is open takes the choice away.
  const open = wanted && !disabled;

  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);

  function focusItem(at: number): void {
    listRef.current?.querySelectorAll<HTMLElement>("[role=menuitemradio]")[at]?.focus();
  }

  useEffect(() => {
    if (open) focusItem(active);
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
      // From the button, where the list belongs, Tab goes on to what follows it.
      close();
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
    <Popover.Root open={open} onOpenChange={setOpen}>
      <div className={["menu-button", className].filter(Boolean).join(" ")}>
        <Popover.Anchor asChild>
          <button
            ref={buttonRef}
            type="button"
            className={`menu-button-trigger${open ? " open" : ""}`}
            aria-haspopup="menu"
            aria-expanded={open}
            aria-controls={open ? `${id}-menu` : undefined}
            aria-label={`${label}: ${current?.label ?? ""}`}
            title={title ?? (current?.hint ? `${label}: ${current.hint}` : label)}
            disabled={disabled}
            onClick={() => (open ? setOpen(false) : show(selected))}
            onKeyDown={onButtonKey}
          >
            {icon ?? current?.icon}
            <span>{current?.label}</span>
            <ChevronDown aria-hidden size={12} className="menu-button-chevron" />
          </button>
        </Popover.Anchor>
      </div>
      <Popover.Portal>
        <Popover.Content
          ref={listRef}
          id={`${id}-menu`}
          role="menu"
          tabIndex={-1}
          aria-label={label}
          className="menu-list"
          side={placement === "above" ? "top" : "bottom"}
          align={align}
          sideOffset={6}
          collisionPadding={12}
          onKeyDown={onListKey}
          // The current choice takes focus, and the button gets it back.
          onOpenAutoFocus={(event) => {
            event.preventDefault();
            focusItem(active);
          }}
          onCloseAutoFocus={(event) => event.preventDefault()}
          // Radix hears Escape first and takes the list away before the list's own
          // keys do: the focus, left on nothing, started again at the window's edge.
          onEscapeKeyDown={() => buttonRef.current?.focus()}
          onPointerDownOutside={(event) => {
            // The button's own click closes it; closed here first, it reopened.
            const { target } = event;
            if (target instanceof Node && buttonRef.current?.contains(target)) {
              event.preventDefault();
            }
          }}
        >
          {choices.map((choice, index) => {
            const checked = choice.value === value;
            return (
              <div
                key={choice.value}
                role="menuitemradio"
                aria-checked={checked}
                tabIndex={index === active ? 0 : -1}
                className={["menu-item", checked ? "checked" : "", choice.caution ? "caution" : ""]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => pick(choice)}
                onKeyDown={(event) => {
                  if (event.key !== "Enter" && event.key !== " ") return;
                  event.preventDefault();
                  pick(choice);
                }}
                onPointerMove={() => setActive(index)}
              >
                {choice.icon && <span className="menu-item-icon">{choice.icon}</span>}
                <span className="menu-item-text">
                  <span className="menu-item-label">{choice.label}</span>
                  {choice.hint && <span className="menu-item-hint">{choice.hint}</span>}
                </span>
                <Check aria-hidden size={14} className="menu-item-check" />
              </div>
            );
          })}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
