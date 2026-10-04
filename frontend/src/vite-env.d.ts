/// <reference types="vite/client" />

interface FridayDesktopBridge {
  isDesktop: boolean;
  platform: string;
  version: string;
  getAuthToken: () => Promise<string | null>;
  rendererReady: () => void;
  selectWorkspace: () => Promise<string | null>;
  selectModelFolder: () => Promise<string | null>;
  restartBackend: () => Promise<{ ok: boolean; origin: string }>;
  openLogs: () => Promise<boolean>;
  getDiagnostics: () => Promise<FridayDesktopDiagnostics>;
  exportDiagnostics: () => Promise<{ saved: boolean }>;
  applyDesktopSettings: (value: FridayDesktopPreferences) => Promise<FridayDesktopPreferences>;
  notify: (title: string, body: string) => Promise<boolean>;
  /** Report the resolved --ground so the shell can match it before first paint. */
  reportGround?: (color: string) => void;
}

interface FridayDesktopPreferences {
  launch_on_startup: boolean;
  restore_window: boolean;
  open_logs_on_error: boolean;
}

interface FridayDesktopDiagnostics {
  desktopVersion: string;
  electronVersion: string;
  platform: string;
  packaged: boolean;
  backendOrigin: string | null;
  backendPid: number | null;
  logFile: string;
  desktopPreferences: FridayDesktopPreferences;
}

interface Window {
  openFridayDesktop?: FridayDesktopBridge;
}

interface ImportMetaEnv {
  readonly VITE_WS_URL?: string;
}
interface ImportMeta {
  readonly env: ImportMetaEnv;
}
