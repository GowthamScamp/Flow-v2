import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import { useReturnFocus } from "../lib/returnFocus";
import { SHORTCUT_DEFINITIONS, formatShortcut } from "../lib/shortcuts";

/** Shortcuts that are fixed, alongside the rebindable ones from Settings. */
function fixedShortcuts(): { label: string; keys: string }[] {
  const apple = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);
  const mod = apple ? "⌘" : "Ctrl";
  return [
    { label: "Keyboard shortcuts (this list)", keys: `${mod} /` },
    { label: "Send the message", keys: "Enter" },
    { label: "New line in the message", keys: "Shift Enter" },
    { label: "Queue the message to run next, while a reply is in progress", keys: "Alt Enter" },
    { label: "Switch to Work, or to Code", keys: `${mod} 1, ${mod} 2` },
    { label: "Stop the reply in progress", keys: "Esc" },
    { label: "Edit your last message (empty composer)", keys: "↑" },
    { label: "Copy the last response", keys: `${mod} Shift C` },
    { label: "Close a dialog, menu or panel", keys: "Esc" },
  ];
}

/** The Ctrl+/ reference: every shortcut, with the user's actual bindings. */
export function ShortcutHelp({
  open,
  onOpenChange,
  shortcuts,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  shortcuts: Record<string, string>;
}) {
  const returnFocus = useReturnFocus();
  const rows = [
    ...SHORTCUT_DEFINITIONS.map((definition) => ({
      label: definition.label,
      keys: formatShortcut(shortcuts, definition.action),
    })),
    ...fixedShortcuts(),
  ];
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="palette-backdrop" />
        <Dialog.Content className="shortcut-help" aria-describedby={undefined} {...returnFocus}>
          <header>
            <Dialog.Title>Keyboard shortcuts</Dialog.Title>
            <Dialog.Close className="icon-button" aria-label="Close keyboard shortcuts">
              <X aria-hidden size={15} />
            </Dialog.Close>
          </header>
          <table>
            <tbody>
              {rows.map((row) => (
                <tr key={row.label}>
                  <th scope="row">{row.label}</th>
                  <td>
                    <kbd>{row.keys}</kbd>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="shortcut-help-foot">
            Rebind the configurable shortcuts in Settings → Keyboard shortcuts.
          </p>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
