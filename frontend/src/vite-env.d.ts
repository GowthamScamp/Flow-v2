/// <reference types="vite/client" />

interface FlowDesktopBridge {
  isDesktop: boolean;
  platform: string;
  version: string;
  getAuthToken: () => Promise<string | null>;
  rendererReady: () => void;
  selectWorkspace: () => Promise<string | null>;
  restartBackend: () => Promise<{ ok: boolean; origin: string }>;
  openLogs: () => Promise<boolean>;
  /** Opens the license or the third-party notices in the system's text viewer. */
  openLegal?: (which: "license" | "notices") => Promise<boolean>;
  /**
   * Opens Flow's data folder, or its skills folder (made when missing), in the
   * file manager. False when it could not be opened.
   */
  openFolder?: (which: "data" | "skills") => Promise<boolean>;
  /**
   * Called when a file has been saved to disk (an export, a download). The id
   * is only good for `showDownload`; returns the way to stop.
   */
  onDownloadDone?: (callback: (done: FlowDesktopDownload) => void) => () => void;
  /** Shows that file in its folder. False once it is moved, deleted or an hour old. */
  showDownload?: (id: string) => Promise<boolean>;
  getDiagnostics: () => Promise<FlowDesktopDiagnostics>;
  exportDiagnostics: () => Promise<{ saved: boolean }>;
  /** What the shell now uses; `stop_key_works` is false when another app holds the key. */
  applyDesktopSettings: (
    value: FlowDesktopPreferences,
  ) => Promise<FlowDesktopPreferences & { stop_key_works?: boolean }>;
  /**
   * A system notification. Clicking it brings Flow forward and opens `route`,
   * a task's own route; `attention` also flashes the taskbar button.
   */
  notify: (
    title: string,
    body: string,
    options?: { route?: string; attention?: boolean },
  ) => Promise<boolean>;
  /** Called with a task's route when its notification is clicked; returns the way to stop. */
  onOpenRoute?: (callback: (route: string) => void) => () => void;
  /** Report the resolved --ground so the shell can match it before first paint. */
  reportGround?: (color: string) => void;
  /** The app-drawn title strip's height in px, or 0 where the system bar stays (ADR-056). */
  titleBarHeight?: number;
  /** Colours for the system's window buttons drawn over the strip, as #rrggbb. */
  setTitleBarColors?: (color: string, symbolColor: string) => void;
}

interface FlowDesktopDownload {
  id: string;
  filename: string;
}

interface FlowDesktopPreferences {
  launch_on_startup: boolean;
  restore_window: boolean;
  open_logs_on_error: boolean;
  /** The global stop key, as an Electron accelerator. */
  stop_key: string;
}

interface FlowDesktopDiagnostics {
  desktopVersion: string;
  electronVersion: string;
  platform: string;
  packaged: boolean;
  backendOrigin: string | null;
  backendPid: number | null;
  logFile: string;
  desktopPreferences: FlowDesktopPreferences;
}

interface Window {
  flowDesktop?: FlowDesktopBridge;
}

interface ImportMetaEnv {
  readonly VITE_WS_URL?: string;
}
interface ImportMeta {
  readonly env: ImportMetaEnv;
}

/** The repository's LICENSE.txt as text (licensePlugin.ts, ADR-055). */
declare module "virtual:flow-license" {
  const text: string;
  export default text;
}
