/** The right-click menu: Electron draws none, so these items are all there is. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const { contextMenuTemplate } = require("../electron/context-menu.cjs");

const editFlags = {
  canUndo: true,
  canRedo: false,
  canCut: true,
  canCopy: true,
  canPaste: true,
  canSelectAll: true,
};
const nothing = {
  isEditable: false,
  misspelledWord: "",
  dictionarySuggestions: [],
  linkURL: "",
  selectionText: "",
  editFlags,
};

function menu(params) {
  const calls = [];
  const items = contextMenuTemplate(
    { ...nothing, ...params },
    {
      replaceMisspelling: (word) => calls.push(`replace ${word}`),
      addToDictionary: (word) => calls.push(`learn ${word}`),
      copyText: (text) => calls.push(`copy ${text}`),
    },
  );
  return { items, labels: items.flatMap((item) => item.label ?? []), calls };
}

test("a text box offers cut, copy, paste and undo, as far as each applies", () => {
  const { items, labels } = menu({ isEditable: true });
  assert.deepEqual(labels, ["Undo", "Redo", "Cut", "Copy", "Paste", "Select all"]);
  assert.equal(items.find((item) => item.label === "Redo").enabled, false);
  assert.equal(items.find((item) => item.label === "Paste").role, "paste");
});

test("a misspelt word offers its corrections first", () => {
  const { items, labels, calls } = menu({
    isEditable: true,
    misspelledWord: "wrold",
    dictionarySuggestions: ["world", "wold"],
  });
  assert.deepEqual(labels.slice(0, 3), ["world", "wold", "Add to dictionary"]);
  items[0].click();
  items[2].click();
  assert.deepEqual(calls, ["replace world", "learn wrold"]);
});

test("a selection and a web link can be copied; a bare page has no menu", () => {
  assert.deepEqual(menu({ selectionText: "some text" }).labels, ["Copy"]);
  const link = menu({ linkURL: "https://example.com/a" });
  assert.deepEqual(link.labels, ["Copy link address"]);
  link.items[0].click();
  assert.deepEqual(link.calls, ["copy https://example.com/a"]);
  assert.deepEqual(menu({}).items, []);
  assert.deepEqual(menu({ linkURL: "javascript:alert(1)", selectionText: "  " }).items, []);
});
