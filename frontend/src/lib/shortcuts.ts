/**
 * Action identifiers are persisted as keys in the user's saved settings, so they
 * outlive the shell that introduced them: `toggle_bottom` now reveals the
 * artifact panel's Output tab, and `toggle_inspector` toggles that panel.
 * Renaming the keys would silently discard existing bindings; the labels below
 * are what users actually read.
 */
export type ShortcutAction =
  | "command_palette"
  | "toggle_sidebar"
  | "toggle_bottom"
  | "new_session"
  | "toggle_inspector"
  | "toggle_activity";

export interface ShortcutDefinition {
  action: ShortcutAction;
  label: string;
  defaultValue: string;
}

export const SHORTCUT_DEFINITIONS: readonly ShortcutDefinition[] = [
  { action: "command_palette", label: "Command palette", defaultValue: "Mod+K" },
  { action: "toggle_sidebar", label: "Toggle sidebar", defaultValue: "Mod+B" },
  { action: "toggle_bottom", label: "Show tool output", defaultValue: "Mod+J" },
  { action: "new_session", label: "New task or session", defaultValue: "Mod+N" },
  // Ctrl+. as in UX.md §10. It was Ctrl+Shift+I, which a browser also uses to
  // open its developer tools, and which §10 keeps for the model menu.
  { action: "toggle_inspector", label: "Toggle the side panel", defaultValue: "Mod+." },
  {
    action: "toggle_activity",
    label: "Collapse or expand searching and thinking",
    defaultValue: "Mod+Shift+E",
  },
] as const;

const DEFAULT_SHORTCUTS = Object.fromEntries(
  SHORTCUT_DEFINITIONS.map((item) => [item.action, item.defaultValue]),
) as Record<ShortcutAction, string>;

const MODIFIER_ALIASES: Record<string, "Mod" | "Ctrl" | "Meta" | "Alt" | "Shift"> = {
  mod: "Mod",
  ctrl: "Ctrl",
  control: "Ctrl",
  meta: "Meta",
  cmd: "Meta",
  command: "Meta",
  alt: "Alt",
  option: "Alt",
  shift: "Shift",
};

const KEY_ALIASES: Record<string, string> = {
  esc: "Escape",
  escape: "Escape",
  enter: "Enter",
  return: "Enter",
  space: "Space",
  spacebar: "Space",
  tab: "Tab",
  backspace: "Backspace",
  delete: "Delete",
  home: "Home",
  end: "End",
  pageup: "PageUp",
  pagedown: "PageDown",
  arrowup: "ArrowUp",
  arrowdown: "ArrowDown",
  arrowleft: "ArrowLeft",
  arrowright: "ArrowRight",
};

export interface ShortcutEvent {
  key: string;
  /** The physical key (`KeyboardEvent.code`), for a layout with other letters. */
  code?: string;
  ctrlKey: boolean;
  metaKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
}

export function configuredShortcut(values: Record<string, string>, action: ShortcutAction): string {
  return values[action] ?? DEFAULT_SHORTCUTS[action];
}

export function normalizeShortcut(value: string): string | null {
  const parts = value
    .split("+")
    .map((part) => part.trim())
    .filter(Boolean);
  if (!parts.length) return null;

  const modifiers = new Set<"Mod" | "Ctrl" | "Meta" | "Alt" | "Shift">();
  let key: string | null = null;

  for (const part of parts) {
    const modifier = MODIFIER_ALIASES[part.toLowerCase()];
    if (modifier) {
      if (modifiers.has(modifier)) return null;
      modifiers.add(modifier);
      continue;
    }
    if (key !== null) return null;
    const lower = part.toLowerCase();
    if (/^[a-z0-9]$/i.test(part)) key = part.toUpperCase();
    else if (/^f(?:[1-9]|1[0-2])$/i.test(part)) key = part.toUpperCase();
    else if (KEY_ALIASES[lower]) key = KEY_ALIASES[lower];
    else if ([",", ".", "/", ";", "'", "[", "]", "\\", "-", "="].includes(part)) key = part;
    else return null;
  }

  if (!key || (modifiers.has("Mod") && (modifiers.has("Ctrl") || modifiers.has("Meta")))) {
    return null;
  }

  const ordered = ["Mod", "Ctrl", "Meta", "Alt", "Shift"].filter((item) =>
    modifiers.has(item as "Mod" | "Ctrl" | "Meta" | "Alt" | "Shift"),
  );
  return [...ordered, key].join("+");
}

export function shortcutError(values: Record<string, string>): string | null {
  const occupied = new Map<string, string>();
  for (const definition of SHORTCUT_DEFINITIONS) {
    const raw = configuredShortcut(values, definition.action);
    const normalized = normalizeShortcut(raw);
    if (!normalized) {
      return `${definition.label} has an invalid shortcut. Use values such as Mod+K or Ctrl+Shift+P.`;
    }
    const previous = occupied.get(normalized);
    if (previous) {
      return `${definition.label} conflicts with ${previous} (${normalized}).`;
    }
    occupied.set(normalized, definition.label);
  }
  return null;
}

/**
 * The label to print next to a command, derived from the user's actual binding.
 *
 * Hints used to be hardcoded strings ("Ctrl B"), so rebinding a shortcut in
 * Settings left the interface advertising the old key. Everything that renders
 * a <kbd> goes through here instead.
 */
export function formatShortcut(values: Record<string, string>, action: ShortcutAction): string {
  const raw = configuredShortcut(values, action);
  const normalized = normalizeShortcut(raw);
  if (!normalized) return raw;
  const apple = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);
  return normalized
    .split("+")
    .map((part) => {
      if (part === "Mod") return apple ? "⌘" : "Ctrl";
      if (part === "Meta") return apple ? "⌘" : "Win";
      if (part === "Alt") return apple ? "⌥" : "Alt";
      if (part === "Shift") return apple ? "⇧" : "Shift";
      return part;
    })
    .join(apple ? "" : " ");
}

export function matchesShortcut(
  event: ShortcutEvent,
  values: Record<string, string>,
  action: ShortcutAction,
): boolean {
  const normalized = normalizeShortcut(configuredShortcut(values, action));
  if (!normalized) return false;
  const parts = normalized.split("+");
  const expectedKey = parts[parts.length - 1];
  const expected = new Set(parts.slice(0, -1));
  const eventKey = event.key === " " ? "Space" : normalizeEventKey(event);

  const primaryPressed = event.ctrlKey || event.metaKey;
  if (expected.has("Mod")) {
    if (!primaryPressed) return false;
  } else {
    if (expected.has("Ctrl") !== event.ctrlKey) return false;
    if (expected.has("Meta") !== event.metaKey) return false;
  }
  if (expected.has("Alt") !== event.altKey) return false;
  if (expected.has("Shift") !== event.shiftKey) return false;
  return expectedKey === eventKey;
}

/** The unshifted character on each punctuation key a shortcut may use. */
const PUNCTUATION_CODES: Record<string, string> = {
  Comma: ",",
  Period: ".",
  Slash: "/",
  Semicolon: ";",
  Quote: "'",
  BracketLeft: "[",
  BracketRight: "]",
  Backslash: "\\",
  Minus: "-",
  Equal: "=",
};

/**
 * The key a shortcut names. What was typed decides, so A is A wherever a
 * layout puts it. When that is not a key a shortcut can name -- "л" on a
 * Russian layout's K, ">" for Shift+. -- the key's own position does.
 */
function normalizeEventKey({ key, code = "" }: ShortcutEvent): string {
  if (/^[a-z0-9]$/i.test(key)) return key.toUpperCase();
  const alias = KEY_ALIASES[key.toLowerCase()];
  if (alias) return alias;
  if (Object.values(PUNCTUATION_CODES).includes(key)) return key;
  return /^(?:Key|Digit)([A-Z0-9])$/.exec(code)?.[1] ?? PUNCTUATION_CODES[code] ?? key;
}

/**
 * Whether a modal is currently open, so global shortcuts can stand down.
 *
 * Presence of a `role="dialog"` element does not answer that question. The
 * Settings drawer used to be `forceMount`ed, which left a dialog in the DOM on
 * every screen and hid it with CSS, so matching on the role alone matched
 * *always* — silently disabling every workbench shortcut in every build. The
 * drawer no longer does that, but `data-state` is the part that actually changes
 * and this stays keyed on it, so a re-introduced always-mounted dialog cannot
 * take the shortcuts down with it a second time.
 *
 * Both modal roles count: `alertdialog` is what the confirm surface uses, and a
 * shortcut firing underneath a destructive question is exactly what this guard
 * exists to prevent.
 */
export function modalIsOpen(): boolean {
  return (
    document.querySelector(
      '[role="dialog"][data-state="open"], [role="alertdialog"][data-state="open"]',
    ) !== null
  );
}
