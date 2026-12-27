import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Bootstrap } from "../api/types";
import { modalIsOpen } from "../lib/shortcuts";
import { ConfirmProvider } from "./ConfirmDialog";
import { SettingsDrawer } from "./SettingsDrawer";

vi.mock("../store/app", () => {
  const state = { bootstrap: null, refresh: vi.fn(async () => undefined) };
  const useApp = (selector: (value: typeof state) => unknown) => selector(state);
  // The stores that keep what is typed follow the privacy setting.
  return { useApp: Object.assign(useApp, { getState: () => state, subscribe: () => vi.fn() }) };
});

const bootstrap = {
  settings: {
    updated_at: 1,
    appearance: { theme: "system", font_scale: 1, reduced_motion: false },
    keyboard_shortcuts: {},
  },
  providers: [],
  workspaces: [],
  sessions: [],
} as unknown as Bootstrap;

function drawer(open: boolean) {
  return (
    <SettingsDrawer bootstrap={bootstrap} open={open} section="appearance" onClose={vi.fn()} />
  );
}

/** A stand-in for the screen the drawer opens over. */
function mountBackdropElement(): HTMLElement {
  const node = document.createElement("div");
  document.body.appendChild(node);
  return node;
}

const mounted: HTMLElement[] = [];
afterEach(() => {
  while (mounted.length) mounted.pop()?.remove();
});

/**
 * This drawer is rendered on every screen, so anything it does while *closed* it
 * does to the whole application, permanently.
 *
 * It used to be `forceMount`ed, which kept a modal Radix dialog mounted for the
 * life of the process. Radix gates `trapFocus` and `disableOutsidePointerEvents`
 * on `open` — so the app stayed clickable and nothing looked broken — but the
 * scroll lock, the `aria-hidden` sweep, and the `role="dialog"` element are not
 * gated. Between them they killed mouse-wheel scrolling everywhere, hid the
 * entire app from screen readers, and disabled every workbench shortcut.
 *
 * These tests pin all three to the closed state.
 */
describe("SettingsDrawer", () => {
  it("puts nothing in the document while it is closed", () => {
    render(drawer(false));

    expect(document.querySelector('[role="dialog"]')).toBeNull();
    expect(document.querySelector(".settings-drawer-overlay")).toBeNull();
    expect(modalIsOpen()).toBe(false);
  });

  it("counts as an open modal once it is open", () => {
    render(drawer(true));

    expect(document.querySelector('[role="dialog"]')).not.toBeNull();
    expect(modalIsOpen()).toBe(true);
  });

  it("leaves the document again when it closes", () => {
    // A drawer that never unmounts is the failure this whole file guards, so
    // prove the round trip rather than only the initial state.
    const view = render(drawer(true));
    expect(document.querySelector('[role="dialog"]')).not.toBeNull();

    view.rerender(drawer(false));

    expect(document.querySelector('[role="dialog"]')).toBeNull();
    expect(modalIsOpen()).toBe(false);
  });

  it("closes on Esc, except while a new stop key is being recorded", () => {
    // The recorder says "Esc cancels", and Esc closed the whole window.
    const onClose = vi.fn();
    const withKeys = {
      ...bootstrap,
      settings: { ...bootstrap.settings, desktop: { stop_key: "Control+Alt+Shift+S" } },
    } as unknown as Bootstrap;
    render(
      <ConfirmProvider>
        <SettingsDrawer bootstrap={withKeys} open section="shortcuts" onClose={onClose} />
      </ConfirmProvider>,
    );
    const record = screen.getByRole("button", { name: "Change" });
    fireEvent.click(record);
    fireEvent.keyDown(record, { key: "Escape", code: "Escape" });
    expect(record).toHaveAttribute("aria-pressed", "false");
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.keyDown(record, { key: "Escape", code: "Escape" });
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("stays open when a notice above it is answered (B-324)", async () => {
    const onClose = vi.fn();
    const notices = mountBackdropElement();
    notices.className = "toast-stack";
    const read = notices.appendChild(document.createElement("p"));
    const dismiss = notices.appendChild(document.createElement("button"));
    dismiss.onclick = () => dismiss.remove();
    const page = mountBackdropElement();
    mounted.push(notices, page);
    render(<SettingsDrawer bootstrap={bootstrap} open section="appearance" onClose={onClose} />);
    // Radix listens from the next tick on, and answers a click on the one after it.
    const tick = () => act(() => new Promise<void>((resolve) => setTimeout(resolve, 5)));
    const click = async (element: HTMLElement) => {
      // jsdom's own has no button, and Radix waits for the click of the left one only.
      fireEvent(element, new MouseEvent("pointerdown", { bubbles: true, button: 0 }));
      fireEvent.click(element);
      await tick();
    };
    await tick();

    await click(read);
    await click(dismiss);
    expect(dismiss.isConnected).toBe(false);
    expect(onClose).not.toHaveBeenCalled();

    await click(page);
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("does not cancel wheel events while it is closed", () => {
    // `DialogOverlayImpl` wraps its children in `<RemoveScroll>` with no
    // `enabled` guard. Mounted while closed, its document-level `wheel`
    // listener called `preventDefault()` on every scroll gesture outside the
    // drawer — the conversation sidebar and the transcript could only be moved
    // by dragging their scrollbars.
    const outside = mountBackdropElement();
    mounted.push(outside);
    render(drawer(false));

    const wheel = new WheelEvent("wheel", {
      bubbles: true,
      cancelable: true,
      deltaY: 120,
    });
    outside.dispatchEvent(wheel);

    expect(wheel.defaultPrevented).toBe(false);
  });

  it("does not hide the rest of the app from assistive technology while closed", () => {
    // `DialogContentModal` calls `hideOthers()` from a mount-only effect, which
    // marks every sibling of the dialog `aria-hidden`. Mounted while closed,
    // that silenced the entire application.
    const outside = mountBackdropElement();
    mounted.push(outside);
    render(drawer(false));

    expect(outside.getAttribute("aria-hidden")).toBeNull();
  });
});
