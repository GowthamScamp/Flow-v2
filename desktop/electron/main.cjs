/**
 * Electron main process — the desktop shell around the agent.
 *
 * The whole app is already a web app talking to a local FastAPI server, so this
 * process does exactly three things and nothing else:
 *
 *   1. Start the Python backend as a child process on an OS-assigned free port.
 *   2. Wait for its readiness handshake on stdout, then for /health to answer.
 *   3. Open a window pointed at that origin.
 *
 * Because the backend also serves the built React app (see backend/app/main.py),
 * the renderer loads over http://127.0.0.1:<port> — so the WebSocket and every
 * /api/v1 call resolve same-origin, with no CORS, custom protocol, or dev proxy.
 *
 * CommonJS on purpose: it keeps the main process compatible with Electron's
 * unreliable (`import { app } from "electron"` can yield undefined).
 */

const {
  app,
  BrowserWindow,
  shell,
  dialog,
  Menu,
  ipcMain,
  session,
  Notification,
  screen,
} = require("electron");
const { spawn, spawnSync } = require("node:child_process");
const crypto = require("node:crypto");
const path = require("node:path");
const fs = require("node:fs");
const http = require("node:http");

// STORAGE ANCHOR — do not rename to match the product.
//
// userData defaults to a directory derived from the app name, so every rebrand
// would silently move it and strand the existing sessions database, settings,
// audit history, and credential references. Pinning it to the original
// "code-chat" directory is what lets the app be renamed without a migration.
// It has survived code-chat -> Orion -> open Friday for exactly this reason.
app.setPath(
  "userData",
  process.env.OPEN_FRIDAY_SMOKE_USER_DATA || path.join(app.getPath("appData"), "code-chat")
);
app.setName("open Friday");

const READY_PREFIX = "OPEN_FRIDAY_READY";
/** How long the backend gets to come up before we surface a failure. */
const STARTUP_TIMEOUT_MS = 60_000;
const BACKEND_GRACEFUL_SHUTDOWN_MS = 15_000;
const BACKEND_FORCE_KILL_MS = 5_000;

/** @type {import("node:child_process").ChildProcess | null} */
let backend = null;
/** @type {BrowserWindow | null} */
let win = null;
let backendOrigin = "";
let authToken = "";
/** Set during quit so the backend's exit isn't reported as a crash. */
let shuttingDown = false;
let applicationQuitting = false;
let quitAfterBackendStops = false;
/** @type {Promise<{ ok: boolean, origin: string }> | null} */
let backendRestart = null;
/** @type {Promise<void> | null} */
let backendShutdown = null;
/** @type {Set<{ resolve: () => void, reject: (error: Error) => void, timer: NodeJS.Timeout }>} */
const rendererReadyWaiters = new Set();

const hasSingleInstanceLock = app.requestSingleInstanceLock();
if (!hasSingleInstanceLock) app.quit();

const isPackaged = app.isPackaged;
const logFile = path.join(app.getPath("userData"), "desktop.log");
const windowStateFile = path.join(app.getPath("userData"), "window-state.json");
const desktopPreferencesFile = path.join(app.getPath("userData"), "desktop-preferences.json");

function readDesktopPreferences() {
  try {
    const value = JSON.parse(fs.readFileSync(desktopPreferencesFile, "utf8"));
    return {
      launch_on_startup: value.launch_on_startup === true,
      restore_window: value.restore_window !== false,
      open_logs_on_error: value.open_logs_on_error === true,
    };
  } catch {
    return { launch_on_startup: false, restore_window: true, open_logs_on_error: false };
  }
}

let desktopPreferences = readDesktopPreferences();

function applyDesktopPreferences(value) {
  if (!value || typeof value !== "object") throw new Error("invalid desktop settings");
  desktopPreferences = {
    launch_on_startup: value.launch_on_startup === true,
    restore_window: value.restore_window !== false,
    open_logs_on_error: value.open_logs_on_error === true,
  };
  try {
    const temp = `${desktopPreferencesFile}.tmp`;
    fs.writeFileSync(temp, JSON.stringify(desktopPreferences), { encoding: "utf8", mode: 0o600 });
    fs.renameSync(temp, desktopPreferencesFile);
  } catch (err) {
    log("could not persist desktop preferences:", err.message);
  }
  try {
    if (process.platform === "win32" || process.platform === "darwin") {
      app.setLoginItemSettings({ openAtLogin: desktopPreferences.launch_on_startup });
    }
  } catch (err) {
    log("could not update launch-at-login:", err.message);
  }
  return { ...desktopPreferences };
}

function log(...parts) {
  const line = `[${new Date().toISOString()}] ${parts.join(" ")}\n`;
  try {
    fs.appendFileSync(logFile, line);
  } catch {
    /* logging must never break startup */
  }
  process.stdout.write(line);
}

function readWindowState() {
  try {
    const value = JSON.parse(fs.readFileSync(windowStateFile, "utf8"));
    const sane = [value.width, value.height, value.x, value.y].every(
      (item) => item === undefined || (Number.isFinite(item) && Math.abs(item) < 100_000)
    );
    return sane ? value : {};
  } catch {
    return {};
  }
}

function normalizedWindowState() {
  const saved = readWindowState();
  const primary = screen.getPrimaryDisplay().workArea;
  const width = Math.min(Math.max(Number(saved.width) || 1440, 900), Math.max(primary.width, 900));
  const height = Math.min(Math.max(Number(saved.height) || 900, 600), Math.max(primary.height, 600));
  const hasVisibleArea = Number.isFinite(saved.x) && Number.isFinite(saved.y) &&
    screen.getAllDisplays().some(({ workArea }) => {
      const overlapWidth = Math.min(saved.x + width, workArea.x + workArea.width) - Math.max(saved.x, workArea.x);
      const overlapHeight = Math.min(saved.y + height, workArea.y + workArea.height) - Math.max(saved.y, workArea.y);
      return overlapWidth >= 64 && overlapHeight >= 64;
    });
  return {
    width,
    height,
    ...(hasVisibleArea ? { x: saved.x, y: saved.y } : {}),
    maximized: saved.maximized === true,
  };
}

function saveWindowState() {
  if (!desktopPreferences.restore_window || !win || win.isDestroyed()) return;
  const bounds = win.getNormalBounds();
  const state = { ...bounds, maximized: win.isMaximized() };
  const temp = `${windowStateFile}.tmp`;
  try {
    fs.writeFileSync(temp, JSON.stringify(state), { encoding: "utf8", mode: 0o600 });
    fs.renameSync(temp, windowStateFile);
  } catch (err) {
    log("could not save window state:", err.message);
  }
}

function loadingPage(message = "Starting the secure local agent…") {
  const escaped = String(message).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);
  const html = `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>open Friday</title><style>body{margin:0;background:#111318;color:#e8e8ea;font:14px system-ui;display:grid;place-items:center;height:100vh}.wrap{text-align:center}.mark{width:38px;height:38px;border:2px solid #313540;border-top-color:#7c83ff;border-radius:50%;margin:0 auto 18px;animation:s 1s linear infinite}@keyframes s{to{transform:rotate(360deg)}}@media(prefers-reduced-motion:reduce){.mark{animation:none}}</style><div class="wrap"><div class="mark"></div><div>${escaped}</div></div>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

/**
 * Locate the backend executable.
 *
 * Packaged: the PyInstaller bundle copied into resources/. From a checkout: the
 * project's virtualenv, so `npm start` needs no build step. Returning the argv
 * pair (command + leading args) keeps both cases on one spawn path.
 */
function resolveBackend() {
  const binaryName = process.platform === "win32" ? "open-friday-server.exe" : "open-friday-server";
  if (isPackaged) {
    const binary = path.join(process.resourcesPath, "backend", binaryName);
    if (!fs.existsSync(binary)) return null;
    return { command: binary, args: [], cwd: path.dirname(binary) };
  }

  const backendDir = path.resolve(__dirname, "..", "..", "backend");
  const frozen = path.join(backendDir, "dist-server", "open-friday-server", binaryName);
  const venv = path.join(
    backendDir,
    ".venv",
    process.platform === "win32" ? "Scripts" : "bin",
    process.platform === "win32" ? "python.exe" : "python"
  );
  // Development must reflect the checked-out source. A stale frozen binary can
  // otherwise boot successfully while serving an older API contract. Opting in
  // to the frozen checkout binary remains useful for targeted smoke tests.
  if (process.env.OPEN_FRIDAY_USE_FROZEN_BACKEND === "1" && fs.existsSync(frozen)) {
    return { command: frozen, args: [], cwd: path.dirname(frozen) };
  }
  const python = fs.existsSync(venv)
    ? venv
    : fs.existsSync(frozen)
      ? frozen
      : process.platform === "win32" ? "python" : "python3";
  if (python === frozen) return { command: frozen, args: [], cwd: path.dirname(frozen) };
  return { command: python, args: ["-m", "app.server"], cwd: backendDir };
}

/** Where the packaged app finds the built React files. */
function frontendDir() {
  return isPackaged
    ? path.join(process.resourcesPath, "frontend")
    : path.resolve(__dirname, "..", "..", "frontend", "dist");
}

/** Resolve once the server answers /health, or reject on timeout. */
function waitForHealth(origin, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  return new Promise((resolve, reject) => {
    const attempt = () => {
      const req = http.get(`${origin}/health`, (res) => {
        res.resume();
        if (res.statusCode === 200) return resolve();
        retry();
      });
      req.on("error", retry);
      req.setTimeout(2000, () => req.destroy());
    };
    const retry = () => {
      if (Date.now() > deadline) return reject(new Error("backend health check timed out"));
      setTimeout(attempt, 250);
    };
    attempt();
  });
}

async function authenticatedRequest(origin, pathname, options = {}) {
  const response = await fetch(`${origin}${pathname}`, {
    ...options,
    signal: options.signal || AbortSignal.timeout(15_000),
    headers: {
      "content-type": "application/json",
      authorization: `Bearer ${authToken}`,
      ...(options.headers || {}),
    },
  });
  if (!response.ok) throw new Error(`${pathname} returned HTTP ${response.status}`);
  return response.status === 204 ? null : response.json();
}

async function verifyAuthenticatedTransport(origin) {
  await authenticatedRequest(origin, "/api/v1/bootstrap");
  if (typeof WebSocket !== "function") return;
  const probe = await authenticatedRequest(origin, "/api/v1/sessions", {
    method: "POST",
    body: JSON.stringify({ mode: "skeleton", title: "Desktop transport check" }),
  });
  try {
    await new Promise((resolve, reject) => {
      const url = `${origin.replace(/^http/, "ws")}/api/v2/ws?session_id=${encodeURIComponent(probe.id)}`;
      const socket = new WebSocket(url, ["friday.v2", `friday.auth.${authToken}`]);
      let settled = false;
      const finish = (error) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        socket.close();
        if (error) reject(error);
        else resolve();
      };
      const timer = setTimeout(() => {
        finish(new Error("authenticated WebSocket check timed out"));
      }, 5_000);
      socket.addEventListener("message", (event) => {
        try {
          if (JSON.parse(String(event.data)).type === "ready") {
            finish();
          }
        } catch (err) {
          finish(err);
        }
      });
      socket.addEventListener("error", () => {
        finish(new Error("authenticated WebSocket check failed"));
      });
      socket.addEventListener("close", () => {
        if (!settled) finish(new Error("authenticated WebSocket check closed before ready"));
      });
    });
  } finally {
    await authenticatedRequest(origin, `/api/v1/sessions/${encodeURIComponent(probe.id)}`, {
      method: "DELETE",
    }).catch(() => {});
  }
}

/**
 * Spawn the backend and resolve with its origin once it's serving.
 *
 * We wait for the explicit handshake line rather than polling a guessed port:
 * the backend picks its own free port, so there is nothing to guess, and a
 * startup crash surfaces immediately instead of as a silent timeout.
 */
function startBackend() {
  const target = resolveBackend();
  if (!target) throw new Error("backend executable not found in resources");

  shuttingDown = false;
  authToken = crypto.randomBytes(32).toString("base64url");
  const env = {
    ...process.env,
    FRONTEND_DIR: frontendDir(),
    OPEN_FRIDAY_AUTH_TOKEN: authToken,
  };
  // Persist user data (sessions DB, audit log) beside the app's other state
  // rather than next to the binary, which may sit in Program Files.
  env.DATA_DIR = path.join(app.getPath("userData"), "data");
  // CRITICAL: this is set in some shells, and it makes a spawned Electron run as
  // plain Node. Harmless for Python, but the child inherits our env and must not
  // pass it on to anything Electron-shaped.
  delete env.ELECTRON_RUN_AS_NODE;

  log("spawning backend:", target.command, target.args.join(" "));
  backend = spawn(target.command, [...target.args, "--port", "0"], {
    cwd: target.cwd,
    env,
    windowsHide: true,
    stdio: ["ignore", "pipe", "pipe"],
  });

  return new Promise((resolve, reject) => {
    let settled = false;
    let buffer = "";

    const timer = setTimeout(() => {
      if (!settled) {
        settled = true;
        void stopBackend();
        reject(new Error("backend did not report readiness in time"));
      }
    }, STARTUP_TIMEOUT_MS);

    backend.stdout.on("data", (chunk) => {
      buffer = (buffer + chunk.toString()).slice(-1_048_576);
      const line = buffer.split(/\r?\n/).find((l) => l.startsWith(READY_PREFIX));
      if (!line || settled) return;
      try {
        const { port, host } = JSON.parse(line.slice(READY_PREFIX.length).trim());
        if (!Number.isInteger(port) || port < 1 || port > 65_535) {
          throw new Error("backend reported an invalid port");
        }
        if (host !== "127.0.0.1" && host !== "::1") {
          throw new Error("backend reported a non-loopback host");
        }
        settled = true;
        clearTimeout(timer);
        resolve(host === "::1" ? `http://[::1]:${port}` : `http://127.0.0.1:${port}`);
      } catch (err) {
        settled = true;
        clearTimeout(timer);
        void stopBackend();
        reject(new Error(`could not parse readiness line: ${err.message}`));
      }
    });

    backend.stderr.on("data", (chunk) => log("backend:", chunk.toString().trimEnd()));

    backend.on("error", (err) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      reject(err);
    });

    backend.on("exit", (code) => {
      log("backend exited with code", code);
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(new Error(`backend exited during startup (code ${code})`));
      } else if (!shuttingDown) {
        // Died while we were using it — say so rather than leaving a dead window.
        dialog.showErrorBox(
          "Backend stopped",
          `The agent backend exited unexpectedly (code ${code}).\n\nLog: ${logFile}`
        );
      }
    });
  });
}

function waitForChildExit(child, timeoutMs) {
  if (child.exitCode !== null || child.signalCode !== null) return Promise.resolve(true);
  return new Promise((resolve) => {
    let settled = false;
    let timer = null;
    const finish = (exited) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      child.off("exit", onExit);
      resolve(exited);
    };
    const onExit = () => finish(true);
    timer = setTimeout(() => finish(false), timeoutMs);
    child.once("exit", onExit);
  });
}

function forceTerminateBackendTree(child) {
  if (child.exitCode !== null || child.signalCode !== null || !child.pid) {
    return Promise.resolve();
  }
  if (process.platform !== "win32") {
    try {
      child.kill("SIGKILL");
    } catch {
      /* already gone */
    }
    return Promise.resolve();
  }
  return new Promise((resolve) => {
    let settled = false;
    let killer = null;
    let timer = null;
    const finish = () => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve();
    };
    timer = setTimeout(() => {
      try { killer?.kill(); } catch {}
      finish();
    }, BACKEND_FORCE_KILL_MS);
    try {
      killer = spawn(
        "taskkill.exe",
        ["/pid", String(child.pid), "/t", "/f"],
        { windowsHide: true, stdio: "ignore" }
      );
      killer.once("exit", finish);
      killer.once("error", finish);
    } catch {
      finish();
    }
  });
}

function stopBackend() {
  if (backendShutdown) return backendShutdown;
  if (!backend || backend.exitCode !== null || backend.signalCode !== null) {
    backend = null;
    backendOrigin = "";
    authToken = "";
    return Promise.resolve();
  }
  const child = backend;
  const origin = backendOrigin;
  const token = authToken;
  shuttingDown = true;
  log("stopping backend");
  const shutdown = (async () => {
    let gracefulRequested = false;
    if (origin && token) {
      try {
        const response = await fetch(`${origin}/api/v1/runtime/shutdown`, {
          method: "POST",
          signal: AbortSignal.timeout(2_500),
          headers: { authorization: `Bearer ${token}` },
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        await response.arrayBuffer();
        gracefulRequested = true;
        log("backend graceful shutdown accepted");
      } catch (err) {
        log("backend graceful shutdown unavailable:", err.message);
      }
    }
    if (!gracefulRequested && process.platform !== "win32") {
      try { child.kill("SIGTERM"); } catch {}
    }
    const graceMs = gracefulRequested || process.platform !== "win32"
      ? BACKEND_GRACEFUL_SHUTDOWN_MS
      : 250;
    if (!(await waitForChildExit(child, graceMs))) {
      log("backend graceful shutdown timed out; terminating process tree");
      await forceTerminateBackendTree(child);
      await waitForChildExit(child, BACKEND_FORCE_KILL_MS);
    }
  })().finally(() => {
    if (backend === child) backend = null;
    if (backendOrigin === origin) backendOrigin = "";
    if (authToken === token) authToken = "";
    backendShutdown = null;
  });
  backendShutdown = shutdown;
  return shutdown;
}

function createWindow(origin = "") {
  const saved = desktopPreferences.restore_window ? normalizedWindowState() : {};
  win = new BrowserWindow({
    width: saved.width || 1440,
    height: saved.height || 900,
    ...(Number.isFinite(saved.x) && Number.isFinite(saved.y) ? { x: saved.x, y: saved.y } : {}),
    minWidth: 900,
    minHeight: 600,
    // Match the app's dark ground so there's no white flash before first paint.
    backgroundColor: "#0b1020",
    show: false,
    title: "open Friday",
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      // The renderer is a plain web app that needs no Node access; keeping the
      // isolation defaults means a compromised page can't reach the filesystem.
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  win.once("ready-to-show", () => {
    if (saved.maximized) win?.maximize();
    win?.show();
  });
  win.on("closed", () => {
    win = null;
  });
  win.on("close", saveWindowState);

  // External links open in the real browser, never inside the shell.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:/i.test(url) && !isBackendUrl(url)) {
      void shell.openExternal(url);
    }
    return { action: "deny" };
  });

  win.webContents.on("will-navigate", (event, url) => {
    if (!url.startsWith("data:text/html") && !isBackendUrl(url)) {
      event.preventDefault();
    }
  });
  win.webContents.on("will-redirect", (event, url) => {
    if (!isBackendUrl(url)) event.preventDefault();
  });

  // No camera, microphone, geolocation, notifications, MIDI, USB, or other
  // ambient browser privileges are part of this local workbench.
  win.webContents.session.setPermissionRequestHandler((_contents, _permission, callback) => {
    callback(false);
  });
  win.webContents.session.setPermissionCheckHandler(() => false);

  void win.loadURL(origin || loadingPage());
  return win;
}

function isBackendUrl(url) {
  try {
    return Boolean(backendOrigin) && new URL(url).origin === backendOrigin;
  } catch {
    return false;
  }
}

function trustedRenderer(event) {
  try {
    return isBackendUrl(event.senderFrame?.url || event.sender.getURL());
  } catch {
    return false;
  }
}

function waitForRendererReady(timeoutMs = 30_000) {
  return new Promise((resolve, reject) => {
    const waiter = {
      resolve: () => {
        clearTimeout(waiter.timer);
        rendererReadyWaiters.delete(waiter);
        resolve();
      },
      reject: (error) => {
        clearTimeout(waiter.timer);
        rendererReadyWaiters.delete(waiter);
        reject(error);
      },
      timer: null,
    };
    waiter.timer = setTimeout(
      () => waiter.reject(new Error("renderer did not finish bootstrap in time")),
      timeoutMs
    );
    rendererReadyWaiters.add(waiter);
  });
}

async function performBackendRestart() {
  if (applicationQuitting) throw new Error("open Friday is shutting down");
  if (win && !win.isDestroyed()) await win.loadURL(loadingPage("Restarting the local agent…"));
  await stopBackend();
  if (applicationQuitting) throw new Error("open Friday is shutting down");
  backendOrigin = await startBackend();
  await waitForHealth(backendOrigin, STARTUP_TIMEOUT_MS);
  await verifyAuthenticatedTransport(backendOrigin);
  const settings = await authenticatedRequest(backendOrigin, "/api/v1/settings");
  applyDesktopPreferences(settings.desktop);
  if (win && !win.isDestroyed()) {
    const rendererReady = waitForRendererReady();
    await Promise.all([win.loadURL(backendOrigin), rendererReady]);
  }
  return { ok: true, origin: backendOrigin };
}

function restartBackend() {
  if (!backendRestart) {
    backendRestart = performBackendRestart().finally(() => {
      backendRestart = null;
    });
  }
  return backendRestart;
}

ipcMain.on("code-chat:renderer-ready", (event) => {
  if (!trustedRenderer(event)) return;
  log("renderer ready");
  for (const waiter of [...rendererReadyWaiters]) waiter.resolve();
});

ipcMain.handle("code-chat:get-auth-token", (event) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  return authToken;
});

ipcMain.handle("code-chat:select-workspace", async (event) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  const result = await dialog.showOpenDialog(win, {
    title: "Select a workspace",
    properties: ["openDirectory", "createDirectory"],
  });
  return result.canceled ? null : result.filePaths[0] || null;
});

ipcMain.handle("code-chat:select-model-folder", async (event) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  const result = await dialog.showOpenDialog(win, {
    title: "Select a vLLM model folder",
    properties: ["openDirectory"],
  });
  return result.canceled ? null : result.filePaths[0] || null;
});

ipcMain.handle("code-chat:restart-backend", async (event) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  return restartBackend();
});

ipcMain.handle("code-chat:open-logs", async (event) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  await shell.showItemInFolder(logFile);
  return true;
});

ipcMain.handle("code-chat:diagnostics", (event) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  return {
    desktopVersion: app.getVersion(),
    electronVersion: process.versions.electron,
    platform: process.platform,
    packaged: isPackaged,
    backendOrigin,
    backendPid: backend?.pid || null,
    logFile,
    desktopPreferences,
  };
});

ipcMain.handle("code-chat:apply-desktop-settings", (event, value) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  return applyDesktopPreferences(value);
});

ipcMain.handle("code-chat:notify", (event, value) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  if (!Notification.isSupported()) return false;
  const title = String(value?.title || "open Friday").replace(/[\r\n]+/g, " ").slice(0, 100);
  const body = String(value?.body || "").replace(/[\r\n]+/g, " ").slice(0, 500);
  new Notification({ title, body }).show();
  return true;
});

// Guarded by the lock: `app.quit()` above only *requests* a quit, so without
// this a second launch still reaches `ready` and races the first — spawning a
// second Python backend, with its own auth token, against the same database.
if (hasSingleInstanceLock) app.whenReady().then(async () => {
  log("app ready; packaged =", String(isPackaged));
  Menu.setApplicationMenu(null);
  createWindow();

  try {
    backendOrigin = await startBackend();
    log("backend origin", backendOrigin);
    await waitForHealth(backendOrigin, STARTUP_TIMEOUT_MS);
    log("backend healthy");
    await verifyAuthenticatedTransport(backendOrigin);
    log("authenticated transport healthy");
    const settings = await authenticatedRequest(backendOrigin, "/api/v1/settings");
    applyDesktopPreferences(settings.desktop);
  } catch (err) {
    log("startup failed:", err.message);
    dialog.showErrorBox(
      "open Friday failed to start",
      `The agent backend could not be started.\n\n${err.message}\n\nLog: ${logFile}`
    );
    if (win && !win.isDestroyed()) {
      await win.loadURL(loadingPage(`Startup failed: ${err.message}`));
    }
    if (desktopPreferences.open_logs_on_error) {
      try { shell.showItemInFolder(logFile); } catch {}
    }
    return;
  }

  try {
    if (win && !win.isDestroyed()) {
      const rendererReady = waitForRendererReady();
      await Promise.all([win.loadURL(backendOrigin), rendererReady]);
    }
  } catch (err) {
    log("renderer startup failed:", err.message);
    dialog.showErrorBox(
      "open Friday failed to load",
      `The desktop interface did not finish starting.\n\n${err.message}\n\nLog: ${logFile}`
    );
    return;
  }

  // macOS convention; harmless elsewhere.
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow(backendOrigin);
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

// Belt and braces: the child must never outlive the shell.
app.on("before-quit", (event) => {
  applicationQuitting = true;
  if (quitAfterBackendStops) return;
  event.preventDefault();
  void stopBackend().finally(() => {
    quitAfterBackendStops = true;
    app.quit();
  });
});
process.on("exit", () => {
  if (!backend || backend.exitCode !== null || backend.signalCode !== null) return;
  try {
    if (process.platform === "win32" && backend.pid) {
      spawnSync(
        "taskkill.exe",
        ["/pid", String(backend.pid), "/t", "/f"],
        { windowsHide: true, stdio: "ignore", timeout: BACKEND_FORCE_KILL_MS }
      );
    } else {
      backend.kill("SIGKILL");
    }
  } catch {
    /* the process is already exiting; this is the last-resort cleanup path */
  }
});

app.on("second-instance", () => {
  if (!win) return;
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
});
