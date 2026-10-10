import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type { Bootstrap } from "../api/types";
import { SettingsView } from "./SettingsView";
import type { Section } from "./settingsSections";
import { useReturnFocus } from "../lib/returnFocus";

/**
 * Settings, as a right-side drawer over whatever screen is mounted.
 *
 * Never add `forceMount` here. This is rendered on every screen, so a
 * force-mounted *modal* dialog is mounted for the entire life of the app — and
 * Radix's modal machinery does not check `open` before taking the document over:
 *
 * - `DialogOverlayImpl` wraps its children in `<RemoveScroll>` with no `enabled`
 *   guard, and `react-remove-scroll` cancels every `wheel`/`touchmove` event
 *   whose target sits outside the lock. Mouse-wheel scrolling died everywhere in
 *   the app — sidebar, transcript, artifact and runtime panels — while dragging
 *   a scrollbar still worked, which is why it read as "the list won't scroll".
 * - `DialogContentModal` calls `hideOthers()` in a mount-only effect, so the
 *   whole application was `aria-hidden` to screen readers with Settings closed.
 * - The entry animation only ever ran once, at startup, behind `display: none`.
 *
 * `trapFocus` and `disableOutsidePointerEvents` *are* gated on `open`, so the
 * app stayed clickable and nothing looked wrong. The workbench survives opening
 * and closing Settings because `App.tsx` renders it as a sibling, not because of
 * anything mounted here.
 *
 * Unmounting on close is deliberate: closing now discards an unsaved draft and
 * reverts the live appearance preview, which is what "close without saving"
 * should mean. `SettingsView` reads its section from the URL and reports every
 * nav move back through `onSectionChange`, so reopening lands where you left
 * off rather than where you first opened it.
 */
export function SettingsDrawer({
  bootstrap,
  open,
  section,
  onClose,
  onSectionChange,
}: {
  bootstrap: Bootstrap;
  open: boolean;
  section: Section;
  onClose: () => void;
  onSectionChange?: (section: Section) => void;
}) {
  const returnFocus = useReturnFocus();
  return (
    <Dialog.Root open={open} onOpenChange={(next) => !next && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="settings-drawer-overlay" />
        <Dialog.Content
          className="settings-drawer"
          aria-describedby={undefined}
          onEscapeKeyDown={onClose}
          {...returnFocus}
        >
          <header className="settings-drawer-head">
            <div>
              <p className="eyebrow">open Friday</p>
              <Dialog.Title>Settings</Dialog.Title>
            </div>
            <Dialog.Close asChild>
              <button className="icon-button" aria-label="Close Settings">
                <X aria-hidden size={18} />
              </button>
            </Dialog.Close>
          </header>
          <SettingsView
            bootstrap={bootstrap}
            initialSection={section}
            onSectionChange={onSectionChange}
          />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
