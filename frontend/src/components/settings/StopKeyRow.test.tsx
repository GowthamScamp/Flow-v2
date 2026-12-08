import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import {
  acceleratorFromKey,
  DEFAULT_STOP_KEY,
  isValidStopKey,
  stopKeyLabel,
  StopKeyRow,
} from "./StopKeyRow";

function keys(
  code: string,
  held: { ctrl?: boolean; alt?: boolean; shift?: boolean; meta?: boolean },
) {
  return {
    code,
    ctrlKey: Boolean(held.ctrl),
    altKey: Boolean(held.alt),
    shiftKey: Boolean(held.shift),
    metaKey: Boolean(held.meta),
  };
}

describe("the stop key rule", () => {
  it("matches the backend: two or three modifiers and a letter or digit", () => {
    expect(isValidStopKey("Control+Alt+Shift+S")).toBe(true);
    expect(isValidStopKey("Control+Alt+9")).toBe(true);
    expect(isValidStopKey("Control+S")).toBe(false);
    expect(isValidStopKey("Control+Alt+Shift+Super+S")).toBe(false);
    expect(isValidStopKey("Control+Alt+F4")).toBe(false);
  });

  it("reads a key press by its physical key, modifiers in a fixed order", () => {
    expect(acceleratorFromKey(keys("KeyQ", { shift: true, ctrl: true }))).toBe("Control+Shift+Q");
    expect(acceleratorFromKey(keys("Digit7", { alt: true, meta: true }))).toBe("Alt+Super+7");
    expect(acceleratorFromKey(keys("ShiftLeft", { shift: true }))).toBeNull();
    expect(stopKeyLabel("Control+Alt+Super+S")).toBe("Ctrl+Alt+Win+S");
  });
});

describe("StopKeyRow", () => {
  it("shows the key, records a new one, and keeps it only when valid", () => {
    const onChange = vi.fn();
    render(<StopKeyRow value={DEFAULT_STOP_KEY} onChange={onChange} />);
    expect(screen.getByLabelText("Stop key: Ctrl+Alt+Shift+S")).toBeInTheDocument();

    const record = screen.getByRole("button", { name: "Change" });
    fireEvent.click(record);
    expect(record).toHaveAttribute("aria-pressed", "true");

    fireEvent.keyDown(record, { key: "x", ...keys("KeyX", { ctrl: true }) });
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("Ctrl+X can't be the stop key");

    fireEvent.keyDown(record, { key: "Control", ...keys("ControlLeft", { ctrl: true }) });
    fireEvent.keyDown(record, { key: "Q", ...keys("KeyQ", { ctrl: true, alt: true }) });
    expect(onChange).toHaveBeenCalledWith("Control+Alt+Q");
    expect(screen.getByRole("status")).toHaveTextContent("The stop key is now Ctrl+Alt+Q.");
  });

  it("cancels recording with Esc", () => {
    const onChange = vi.fn();
    render(<StopKeyRow value={DEFAULT_STOP_KEY} onChange={onChange} />);
    const record = screen.getByRole("button", { name: "Change" });
    fireEvent.click(record);
    fireEvent.keyDown(record, { key: "Escape", code: "Escape" });
    expect(record).toHaveAttribute("aria-pressed", "false");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("resets to Ctrl+Alt+Shift+S, which it offers only when changed", () => {
    const onChange = vi.fn();
    const { rerender } = render(<StopKeyRow value={DEFAULT_STOP_KEY} onChange={onChange} />);
    expect(screen.getByRole("button", { name: /Reset to Ctrl\+Alt\+Shift\+S/ })).toBeDisabled();

    rerender(<StopKeyRow value="Control+Alt+Q" onChange={onChange} />);
    fireEvent.click(screen.getByRole("button", { name: /Reset to Ctrl\+Alt\+Shift\+S/ }));
    expect(onChange).toHaveBeenCalledWith(DEFAULT_STOP_KEY);
  });
});
