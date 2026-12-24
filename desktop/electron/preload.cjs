/**
 * Preload — a small, fixed bridge.
 *
 * The renderer is the same React app that runs in a browser: it talks to the
 * backend over HTTP and a WebSocket, and needs nothing from Node. The bridge
 * therefore exposes no Node API, only the named desktop actions below. Each one
 * is a single IPC message whose handler in main.cjs checks that it came from
 * the backend's own origin, and validates its arguments, before doing anything.
 */

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("flowDesktop", {
  isDesktop: true,
  platform: process.platform,
  version: process.versions.electron,
  getAuthToken: () => ipcRenderer.invoke("flow:get-auth-token"),
  rendererReady: () => ipcRenderer.send("flow:renderer-ready"),
  selectWorkspace: () => ipcRenderer.invoke("flow:select-workspace"),
  restartBackend: () => ipcRenderer.invoke("flow:restart-backend"),
  openLogs: () => ipcRenderer.invoke("flow:open-logs"),
  /** Open the license ("license") or third-party notices ("notices") file. */
  openLegal: (which) => ipcRenderer.invoke("flow:open-legal", which),
  /** Open Flow's data folder ("data") or its skills folder ("skills"). */
  openFolder: (which) => ipcRenderer.invoke("flow:open-folder", which),
  /** Called with `{ id, filename }` when a file has been saved; returns the way to stop. */
  onDownloadDone: (callback) => {
    const listener = (_event, done) => callback(done);
    ipcRenderer.on("flow:download-done", listener);
    return () => ipcRenderer.removeListener("flow:download-done", listener);
  },
  /** Show a saved file in its folder, by the id it was announced with. */
  showDownload: (id) => ipcRenderer.invoke("flow:show-download", id),
  getDiagnostics: () => ipcRenderer.invoke("flow:diagnostics"),
  exportDiagnostics: () => ipcRenderer.invoke("flow:export-diagnostics"),
  applyDesktopSettings: (value) => ipcRenderer.invoke("flow:apply-desktop-settings", value),
  /**
   * A system notification. `route` is the task a click opens; `attention` also
   * flashes the taskbar button until Flow is looked at.
   */
  notify: (title, body, options) =>
    ipcRenderer.invoke("flow:notify", {
      title,
      body,
      route: options?.route,
      attention: options?.attention === true,
    }),
  /** Called with a task's route when its notification is clicked; returns the way to stop. */
  onOpenRoute: (callback) => {
    const listener = (_event, route) => callback(route);
    ipcRenderer.on("flow:open-route", listener);
    return () => ipcRenderer.removeListener("flow:open-route", listener);
  },
  /**
   * Tell the shell what colour the app is painting.
   *
   * The window and the splash are created before the renderer exists, so they
   * cannot ask; remembering the last value is the only way for them to match
   * the theme the user actually chose rather than a hardcoded dark.
   */
  reportGround: (color) => ipcRenderer.send("flow:ground", color),
  /**
   * The title strip's height when the app draws its own (Windows and Linux,
   * ADR-056), or 0 where the system's own bar stays. Mirrors main.cjs.
   */
  titleBarHeight: process.platform === "win32" || process.platform === "linux" ? 36 : 0,
  /** The strip's colours, for the system's minimise, maximise and close buttons. */
  setTitleBarColors: (color, symbolColor) =>
    ipcRenderer.send("flow:title-bar", { color, symbolColor }),
});
