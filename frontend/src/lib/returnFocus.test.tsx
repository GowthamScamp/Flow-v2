import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { ShortcutHelp } from "../components/ShortcutHelp";

/**
 * Dialogs opened from a shortcut have no Radix Trigger to hand focus back to,
 * so closing one dropped focus on <body> and a keyboard user lost their place.
 */
function Harness() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <textarea aria-label="Message" />
      <button onClick={() => setOpen(true)}>Open help</button>
      <ShortcutHelp open={open} onOpenChange={setOpen} shortcuts={{}} />
    </>
  );
}

describe("useReturnFocus", () => {
  it("returns focus to what had it when the dialog opened", async () => {
    render(<Harness />);
    const message = screen.getByLabelText("Message");
    message.focus();
    // Opened by state (as a shortcut does), not by a Trigger. A synthetic
    // click does not move focus, so the message box still has it.
    fireEvent.click(screen.getByRole("button", { name: "Open help" }));
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(dialog.contains(document.activeElement)).toBe(true));

    fireEvent.keyDown(dialog, { key: "Escape" });

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(message).toHaveFocus());
  });
});
