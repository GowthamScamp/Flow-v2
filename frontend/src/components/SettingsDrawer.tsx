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
 * Unmounting on close loses nothing: `SettingsView` saves each change as it is
 * made and flushes the last one as it goes. It reads its section from the URL
 * and reports every nav move back through `onSectionChange`, so reopening lands
 * where you left off rather than where you first opened it.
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
          onEscapeKeyDown={(event) => {
            // Radix hears Esc before the page does. A control that is using
            // the key itself (recording a new stop key) keeps it.
            const target = event.target;
            if (target instanceof Element && target.closest("[data-keeps-escape]")) {
              event.preventDefault();
            }
          }}
          onInteractOutside={(event) => {
            // A notice lies above Settings, and answering it is not leaving. Radix
            // asks after the click, when an answered one has left the page already.
            const target = event.detail.originalEvent.target;
            if (target instanceof Element) {
              if (!target.isConnected || target.closest(".toast-stack")) event.preventDefault();
            }
          }}
          {...returnFocus}
        >
          <header className="settings-drawer-head">
            <div>
              <p className="eyebrow">Flow</p>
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
