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
  getAuthToken: () => ipcRenderer.invoke("code-chat:get-auth-token"),
  rendererReady: () => ipcRenderer.send("code-chat:renderer-ready"),
  selectWorkspace: () => ipcRenderer.invoke("code-chat:select-workspace"),
  selectModelFolder: () => ipcRenderer.invoke("code-chat:select-model-folder"),
  restartBackend: () => ipcRenderer.invoke("code-chat:restart-backend"),
  openLogs: () => ipcRenderer.invoke("code-chat:open-logs"),
  getDiagnostics: () => ipcRenderer.invoke("code-chat:diagnostics"),
  applyDesktopSettings: (value) => ipcRenderer.invoke("code-chat:apply-desktop-settings", value),
  notify: (title, body) => ipcRenderer.invoke("code-chat:notify", { title, body }),
});
