import { afterEach, describe, expect, it } from "vitest";
import {
  configuredShortcut,
  formatShortcut,
  matchesShortcut,
  modalIsOpen,
  normalizeShortcut,
  shortcutError,
} from "./shortcuts";

const event = (
  key: string,
  modifiers: Partial<{
    ctrlKey: boolean;
    metaKey: boolean;
    altKey: boolean;
    shiftKey: boolean;
  }> = {},
) => ({
  key,
  ctrlKey: false,
  metaKey: false,
  altKey: false,
  shiftKey: false,
  ...modifiers,
});

describe("keyboard shortcuts", () => {
  it("uses cross-platform defaults and accepts either primary modifier for Mod", () => {
    expect(configuredShortcut({}, "command_palette")).toBe("Mod+K");
    expect(matchesShortcut(event("k", { ctrlKey: true }), {}, "command_palette")).toBe(true);
    expect(matchesShortcut(event("K", { metaKey: true }), {}, "command_palette")).toBe(true);
    expect(matchesShortcut(event("k"), {}, "command_palette")).toBe(false);
  });

  it("normalizes aliases and enforces exact modifiers", () => {
    expect(normalizeShortcut("command + shift + p")).toBe("Meta+Shift+P");
    const custom = { command_palette: "Ctrl+Alt+P" };
    expect(
      matchesShortcut(event("p", { ctrlKey: true, altKey: true }), custom, "command_palette"),
    ).toBe(true);
    expect(matchesShortcut(event("p", { ctrlKey: true }), custom, "command_palette")).toBe(false);
  });

  it("works on a layout with other letters, and with Shift on a punctuation key", () => {
    // Ctrl+K on a Russian layout reports "л": no shortcut worked there at all.
    const russian = { ...event("л", { ctrlKey: true }), code: "KeyK" };
    expect(matchesShortcut(russian, {}, "command_palette")).toBe(true);
    const shifted = { ...event(">", { ctrlKey: true, shiftKey: true }), code: "Period" };
    expect(matchesShortcut(shifted, { toggle_inspector: "Mod+Shift+." }, "toggle_inspector")).toBe(
      true,
    );
    // On AZERTY the key that types A sits where Q is: it is A, not Q.
    const azerty = { ...event("a", { ctrlKey: true }), code: "KeyQ" };
    expect(matchesShortcut(azerty, { command_palette: "Mod+A" }, "command_palette")).toBe(true);
    expect(matchesShortcut(azerty, { command_palette: "Mod+Q" }, "command_palette")).toBe(false);
  });

  it("reports invalid and conflicting custom shortcuts", () => {
    expect(shortcutError({ command_palette: "Ctrl+" })).toMatch(/invalid shortcut/i);
    expect(shortcutError({ command_palette: "Ctrl+K", toggle_sidebar: "control+k" })).toMatch(
      /conflicts/i,
    );
    expect(shortcutError({ command_palette: "Ctrl+P" })).toBeNull();
  });

  // Hints used to be hardcoded strings, so rebinding left the UI advertising the
  // old key. Every <kbd> now renders through formatShortcut.
  it("labels a shortcut from the user's configured binding, not the default", () => {
    expect(formatShortcut({}, "command_palette")).toBe("Ctrl K");
    expect(formatShortcut({ command_palette: "Ctrl+Shift+P" }, "command_palette")).toBe(
      "Ctrl Shift P",
    );
    expect(formatShortcut({ new_session: "alt+n" }, "new_session")).toBe("Alt N");
  });

  it("falls back to the raw value when a binding cannot be parsed", () => {
    expect(formatShortcut({ new_session: "nonsense++" }, "new_session")).toBe("nonsense++");
  });
});

describe("modalIsOpen", () => {
  afterEach(() => {
    document.body.innerHTML = "";
  });

  function dialog(state: "open" | "closed", role = "dialog") {
    const element = document.createElement("div");
    element.setAttribute("role", role);
    element.setAttribute("data-state", state);
    document.body.append(element);
  }

  it("ignores a dialog that is mounted but closed", () => {
    // The shape Radix leaves behind whenever a dialog outlives its own `open`
    // state — a `forceMount`ed one never leaves the DOM at all, and even an
    // ordinary one lingers for a frame while it tears down. Only `data-state`
    // changes. Matching on `[role="dialog"]` alone reported a modal on every
    // screen, which disabled every workbench shortcut in every build.
    dialog("closed");

    expect(document.querySelector('[role="dialog"]')).not.toBeNull();
    expect(modalIsOpen()).toBe(false);
  });

  it("reports an open dialog even alongside closed ones", () => {
    dialog("closed");
    dialog("open");

    expect(modalIsOpen()).toBe(true);
  });

  it("reports nothing when no dialog is mounted at all", () => {
    expect(modalIsOpen()).toBe(false);
  });

  it("counts an open alertdialog, so shortcuts stand down under a confirm", () => {
    dialog("open", "alertdialog");

    expect(modalIsOpen()).toBe(true);
  });
});
