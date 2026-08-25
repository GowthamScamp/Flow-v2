/// <reference types="vite/client" />

interface CodeChatDesktopBridge {
  isDesktop: boolean;
  platform: string;
  version: string;
  getAuthToken: () => Promise<string | null>;
  rendererReady: () => void;
  selectWorkspace: () => Promise<string | null>;
  selectModelFolder: () => Promise<string | null>;
  restartBackend: () => Promise<{ ok: boolean; origin: string }>;
  openLogs: () => Promise<boolean>;
  getDiagnostics: () => Promise<CodeChatDesktopDiagnostics>;
  applyDesktopSettings: (
    value: CodeChatDesktopPreferences
  ) => Promise<CodeChatDesktopPreferences>;
  notify: (title: string, body: string) => Promise<boolean>;
}

interface CodeChatDesktopPreferences {
  launch_on_startup: boolean;
  restore_window: boolean;
  open_logs_on_error: boolean;
}

interface CodeChatDesktopDiagnostics {
  desktopVersion: string;
  electronVersion: string;
  platform: string;
  packaged: boolean;
  backendOrigin: string | null;
  backendPid: number | null;
  logFile: string;
  desktopPreferences: CodeChatDesktopPreferences;
}

interface Window {
  openFridayDesktop?: CodeChatDesktopBridge;
}

interface ImportMetaEnv {
  readonly VITE_WS_URL?: string;
}
interface ImportMeta {
  readonly env: ImportMetaEnv;
}
