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
  getDiagnostics: () => Promise<FlowDesktopDiagnostics>;
  exportDiagnostics: () => Promise<{ saved: boolean }>;
  applyDesktopSettings: (value: FlowDesktopPreferences) => Promise<FlowDesktopPreferences>;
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

interface FlowDesktopPreferences {
  launch_on_startup: boolean;
  restore_window: boolean;
  open_logs_on_error: boolean;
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
