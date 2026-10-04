/**
 * Preload — deliberately almost empty.
 *
 * The renderer is the same React app that runs in a browser: it talks to the
 * backend over HTTP and a WebSocket, and needs nothing from Node. Exposing more
 * than this would hand a web page filesystem and process access it has no use
 * for, so the bridge carries only a marker the UI can use to know it's running
 * inside the desktop shell.
 */

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("openFridayDesktop", {
  isDesktop: true,
  platform: process.platform,
  version: process.versions.electron,
  getAuthToken: () => ipcRenderer.invoke("open-friday:get-auth-token"),
  rendererReady: () => ipcRenderer.send("open-friday:renderer-ready"),
  selectWorkspace: () => ipcRenderer.invoke("open-friday:select-workspace"),
  selectModelFolder: () => ipcRenderer.invoke("open-friday:select-model-folder"),
  restartBackend: () => ipcRenderer.invoke("open-friday:restart-backend"),
  openLogs: () => ipcRenderer.invoke("open-friday:open-logs"),
  getDiagnostics: () => ipcRenderer.invoke("open-friday:diagnostics"),
  exportDiagnostics: () => ipcRenderer.invoke("open-friday:export-diagnostics"),
  applyDesktopSettings: (value) => ipcRenderer.invoke("open-friday:apply-desktop-settings", value),
  notify: (title, body) => ipcRenderer.invoke("open-friday:notify", { title, body }),
  /**
   * Tell the shell what colour the app is painting.
   *
   * The window and the splash are created before the renderer exists, so they
   * cannot ask; remembering the last value is the only way for them to match
   * the theme the user actually chose rather than a hardcoded dark.
   */
  reportGround: (color) => ipcRenderer.send("open-friday:ground", color),
});
