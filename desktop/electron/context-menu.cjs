"use strict";

/**
 * The right-click menu. Electron draws none of its own, so without this a text
 * box offered no Paste and a selection no Copy: things people reach for with
 * the mouse. Everything here also has its usual key.
 *
 * @param {import("electron").ContextMenuParams} params
 * @param {{
 *   replaceMisspelling: (word: string) => void,
 *   addToDictionary: (word: string) => void,
 *   copyText: (text: string) => void,
 * }} actions
 * @returns {import("electron").MenuItemConstructorOptions[]} empty for no menu
 */
function contextMenuTemplate(params, actions) {
  /** @type {import("electron").MenuItemConstructorOptions[]} */
  const items = [];
  const can = params.editFlags;
  if (params.isEditable && params.misspelledWord) {
    for (const word of params.dictionarySuggestions.slice(0, 5)) {
      items.push({ label: word, click: () => actions.replaceMisspelling(word) });
    }
    items.push(
      {
        label: "Add to dictionary",
        click: () => actions.addToDictionary(params.misspelledWord),
      },
      { type: "separator" },
    );
  }
  if (params.isEditable) {
    items.push(
      { label: "Undo", role: "undo", enabled: can.canUndo },
      { label: "Redo", role: "redo", enabled: can.canRedo },
      { type: "separator" },
      { label: "Cut", role: "cut", enabled: can.canCut },
      { label: "Copy", role: "copy", enabled: can.canCopy },
      { label: "Paste", role: "paste", enabled: can.canPaste },
      { type: "separator" },
      { label: "Select all", role: "selectAll", enabled: can.canSelectAll },
    );
    return items;
  }
  if (/^https?:/i.test(params.linkURL)) {
    items.push({ label: "Copy link address", click: () => actions.copyText(params.linkURL) });
  }
  if (params.selectionText.trim()) items.push({ label: "Copy", role: "copy" });
  return items;
}

module.exports = { contextMenuTemplate };
