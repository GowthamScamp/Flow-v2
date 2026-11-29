"use strict";

/**
 * The "Flow is using <app>" indicator.
 *
 * A small window above every other, at the top of the screen, while computer
 * use drives an app. It never takes focus, so it cannot steal the keystrokes
 * Flow sends. Its page runs no script (CSP `default-src 'none'`); the preload
 * sets its text and sends Stop, and that is all it can do.
 *
 * `onVisible` reports whether the indicator is really on screen. The backend
 * refuses computer actions until it is, so a window that failed to load or
 * whose renderer crashed stops computer use instead of hiding it.
 */

const path = require("node:path");

const WIDTH = 460;
const HEIGHT = 44;
const TOP_MARGIN = 8;

/**
 * @param {{
 *   BrowserWindow: typeof import("electron").BrowserWindow,
 *   screen: import("electron").Screen,
 *   ipcMain: import("electron").IpcMain,
 *   onStop: () => void,
 *   onVisible: (visible: boolean) => void,
 *   log?: (...parts: unknown[]) => void,
 * }} options
 */
function createIndicator({ BrowserWindow, screen, ipcMain, onStop, onVisible, log }) {
  const say = log || (() => undefined);
  /** @type {import("electron").BrowserWindow | null} */
  let win = null;
  let loaded = false;
  /** @type {{ app: string, key: string } | null} */
  let wanted = null;

  ipcMain.on("indicator:stop", (event) => {
    if (win && !win.isDestroyed() && event.sender === win.webContents) onStop();
  });

  function report(visible) {
    try {
      onVisible(visible);
    } catch (err) {
      say("indicator visibility report failed:", err instanceof Error ? err.message : err);
    }
  }

  function place(target) {
    const area = screen.getPrimaryDisplay().workArea;
    target.setBounds({
      x: Math.round(area.x + (area.width - WIDTH) / 2),
      y: area.y + TOP_MARGIN,
      width: WIDTH,
      height: HEIGHT,
    });
  }

  function present() {
    if (!win || win.isDestroyed() || !loaded || !wanted) return;
    win.webContents.send("indicator:update", wanted);
    place(win);
    win.showInactive();
    win.setAlwaysOnTop(true, "screen-saver");
    report(win.isVisible());
  }

  function ensure() {
    if (win && !win.isDestroyed()) return win;
    loaded = false;
    win = new BrowserWindow({
      width: WIDTH,
      height: HEIGHT,
      show: false,
      frame: false,
      resizable: false,
      movable: false,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
      focusable: false,
      skipTaskbar: true,
      alwaysOnTop: true,
      hasShadow: true,
      backgroundColor: "#1d2127",
      title: "Flow is using an app",
      webPreferences: {
        preload: path.join(__dirname, "overlay-preload.cjs"),
        contextIsolation: true,
        sandbox: true,
        nodeIntegration: false,
        devTools: false,
        spellcheck: false,
      },
    });
    const current = win;
    current.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    current.webContents.on("will-navigate", (event) => event.preventDefault());
    current.webContents.once("did-finish-load", () => {
      loaded = true;
      present();
    });
    current.webContents.on("render-process-gone", () => {
      say("indicator renderer gone");
      report(false);
      if (!current.isDestroyed()) current.destroy();
    });
    current.on("hide", () => report(false));
    current.on("closed", () => {
      if (win === current) win = null;
      report(false);
    });
    current.loadFile(path.join(__dirname, "overlay.html")).catch((err) => {
      say("indicator failed to load:", err instanceof Error ? err.message : err);
      report(false);
    });
    return current;
  }

  return {
    /**
     * @param {string} app
     * @param {string} key the stop key, as people read it
     */
    show(app, key) {
      wanted = { app, key };
      ensure();
      present();
    },
    hide() {
      wanted = null;
      if (win && !win.isDestroyed() && win.isVisible()) win.hide();
      report(false);
    },
    destroy() {
      wanted = null;
      if (win && !win.isDestroyed()) win.destroy();
      win = null;
    },
  };
}

module.exports = { createIndicator };
