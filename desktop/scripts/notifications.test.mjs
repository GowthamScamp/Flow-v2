/** Notifications: what a click opens, and what the shell refuses to open. */
import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import { runInNewContext } from "node:vm";

const require = createRequire(import.meta.url);
const { createNotifier, taskRoute } = require("../electron/notifications.cjs");
const source = readFileSync(new URL("../electron/main.cjs", import.meta.url), "utf8");

class FakeWindow extends EventEmitter {
  calls = [];
  focused = false;
  minimized = true;
  isDestroyed = () => false;
  isFocused = () => this.focused;
  isMinimized = () => this.minimized;
  restore = () => this.calls.push("restore");
  show = () => this.calls.push("show");
  focus = () => this.calls.push("focus");
  flashFrame = (on) => this.calls.push(`flash ${on}`);
}

function setup({ supported = true } = {}) {
  const shown = [];
  class FakeNotification extends EventEmitter {
    static isSupported = () => supported;
    constructor(options) {
      super();
      this.options = options;
    }
    show() {
      shown.push(this);
    }
  }
  const win = new FakeWindow();
  const opened = [];
  const notify = createNotifier({
    Notification: FakeNotification,
    window: () => win,
    openRoute: (route) => opened.push(route),
  });
  return { notify, win, shown, opened };
}

test("clicking a notification brings Flow forward and opens its task", () => {
  const { notify, win, shown, opened } = setup();
  assert.equal(notify({ title: "Task done", body: "Sorted", route: "/work/abc-123" }), true);
  assert.deepEqual(opened, []);
  shown[0].emit("click");
  assert.deepEqual(win.calls, ["restore", "show", "focus"]);
  assert.deepEqual(opened, ["/work/abc-123"]);
});

test("only the app's own task screens can be opened", () => {
  assert.equal(taskRoute("/coding/a1_B-2"), "/coding/a1_B-2");
  for (const route of [
    "/settings/permissions",
    "/work/",
    "/work/a/b",
    "/work/..%2f",
    "/work/a?settings=audit",
    "https://example.com/work/a",
    "//example.com",
    "/work/a\n",
    42,
    null,
  ]) {
    assert.equal(taskRoute(route), null, JSON.stringify(route));
  }
  const { notify, win, shown, opened } = setup();
  notify({ title: "x", route: "https://example.com" });
  shown[0].emit("click");
  assert.deepEqual(opened, []);
  assert.ok(win.calls.includes("focus"), "it still brings Flow forward");
});

test("the taskbar flashes only when asked, and stops once Flow is looked at", () => {
  const { notify, win } = setup();
  notify({ title: "Task done" });
  assert.deepEqual(win.calls, []);
  notify({ title: "Flow needs you", attention: true });
  notify({ title: "Flow needs you", attention: true });
  assert.deepEqual(win.calls, ["flash true"]);
  win.emit("focus");
  assert.deepEqual(win.calls, ["flash true", "flash false"]);
  win.focused = true;
  notify({ title: "Flow needs you", attention: true });
  assert.deepEqual(win.calls, ["flash true", "flash false"]);
});

test("text stays on one line and within bounds, and an empty title is the app's", () => {
  const { notify, shown } = setup();
  notify({ title: " a\r\nb ", body: "x".repeat(2_000) });
  assert.equal(shown[0].options.title, "a b");
  assert.equal(shown[0].options.body.length, 500);
  notify(null);
  assert.deepEqual(shown[1].options, { title: "Flow", body: "" });
});

test("a system without notifications says so, and still flashes", () => {
  const { notify, win, shown } = setup({ supported: false });
  assert.equal(notify({ title: "Flow needs you", attention: true }), false);
  assert.equal(shown.length, 0);
  assert.deepEqual(win.calls, ["flash true"]);
});

test("the notify handler answers only the app's own page", () => {
  const start = source.indexOf('ipcMain.handle("flow:notify"');
  const end = source.indexOf("\n});\n", start) + 5;
  let handler;
  const sent = [];
  runInNewContext(source.slice(start, end), {
    ipcMain: { handle: (_name, callback) => (handler = callback) },
    trustedRenderer: (event) => event.trusted === true,
    notify: (value) => {
      sent.push(value);
      return true;
    },
  });
  assert.throws(() => handler({ trusted: false }, { title: "x" }), /untrusted/);
  assert.deepEqual(sent, []);
  assert.equal(handler({ trusted: true }, { title: "x" }), true);
});

test("flashing again and again leaves nothing behind on the window", () => {
  const { notify, win } = setup();
  for (let turn = 0; turn < 12; turn += 1) {
    notify({ title: "Flow needs you", attention: true });
    win.emit("focus");
  }
  assert.equal(win.listenerCount("focus"), 0);
  assert.equal(win.listenerCount("closed"), 0);
});
