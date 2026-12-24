"use strict";

/**
 * System notifications that lead somewhere.
 *
 * Clicking one brings Flow forward and opens the task it is about. The
 * renderer says which task; the route is checked here, so a page can only ever
 * ask the shell to open one of the app's own task screens.
 */

const TITLE_LIMIT = 120;
const BODY_LIMIT = 500;
/** How many shown notifications stay referenced, so their clicks still work. */
const KEPT = 20;

/** `/work/<id>` or `/coding/<id>`, or null for anything else. */
function taskRoute(value) {
  return typeof value === "string" && /^\/(?:work|coding)\/[A-Za-z0-9_-]{1,128}$/.test(value)
    ? value
    : null;
}

function oneLine(value, limit) {
  return String(value ?? "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, limit);
}

/** Bring a window to the front, whatever state it is in. */
function bringForward(win) {
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

/**
 * @param {{
 *   Notification: typeof import("electron").Notification,
 *   window: () => import("electron").BrowserWindow | null,
 *   openRoute: (route: string) => void,
 *   log?: (...parts: unknown[]) => void,
 * }} options
 */
function createNotifier({ Notification, window: currentWindow, openRoute, log }) {
  const say = log || (() => undefined);
  /** @type {Set<import("electron").Notification>} */
  const shown = new Set();
  let flashing = false;

  /** Flash the taskbar button until the window is looked at. */
  function askForAttention(win) {
    if (flashing || win.isFocused()) return;
    flashing = true;
    win.flashFrame(true);
    const closed = () => {
      flashing = false;
    };
    win.once("focus", () => {
      flashing = false;
      win.removeListener("closed", closed);
      if (!win.isDestroyed()) win.flashFrame(false);
    });
    win.once("closed", closed);
  }

  /**
   * @param {{ title?: unknown, body?: unknown, route?: unknown, attention?: unknown } | null} value
   * @returns {boolean} whether a notification was shown
   */
  return function notify(value) {
    const win = currentWindow();
    if (value?.attention === true && win && !win.isDestroyed()) askForAttention(win);
    if (!Notification.isSupported()) return false;
    const route = taskRoute(value?.route);
    const item = new Notification({
      title: oneLine(value?.title, TITLE_LIMIT) || "Flow",
      body: oneLine(value?.body, BODY_LIMIT),
    });
    // Without a reference the object can be collected while the notification
    // is still on screen, and clicking it then does nothing.
    shown.add(item);
    if (shown.size > KEPT) shown.delete(shown.values().next().value);
    item.on("click", () => {
      shown.delete(item);
      const target = currentWindow();
      if (!target || target.isDestroyed()) return;
      bringForward(target);
      if (route) openRoute(route);
    });
    item.on("failed", (_event, error) => {
      shown.delete(item);
      say("notification failed:", String(error));
    });
    item.show();
    return true;
  };
}

module.exports = { bringForward, createNotifier, taskRoute };
