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
  Notification,
  screen,
  globalShortcut,
  clipboard,
} = require("electron");
const { spawn, spawnSync } = require("node:child_process");
const crypto = require("node:crypto");
const path = require("node:path");
const fs = require("node:fs");
const http = require("node:http");
const { redactText, createRedactedLineWriter } = require("./log-security.cjs");
const { saveDiagnostics } = require("./diagnostics.cjs");
const { startUpdateChecks } = require("./updates.cjs");
const {
  createActivityController,
  keyLabel,
  stopKeyFrom,
  watchActivity,
} = require("./activity.cjs");
const { createIndicator } = require("./overlay.cjs");
const { bringForward, createNotifier } = require("./notifications.cjs");
const { contextMenuTemplate } = require("./context-menu.cjs");
const { choosePort } = require("./port.cjs");
const { createDownloads } = require("./downloads.cjs");

// STORAGE ANCHOR — do not rename to match the product.
//
// userData defaults to a directory derived from the app name, so every rebrand
// would silently move it and strand the existing sessions database, settings,
// audit history, and credential references. Pinning it to the original
// "code-chat" directory is what lets the app be renamed without a migration.
// It has survived code-chat -> Orion -> Flow for exactly this reason.
app.setPath(
  "userData",
  process.env.FLOW_SMOKE_USER_DATA || path.join(app.getPath("appData"), "code-chat"),
);
app.setName("Flow");

/** electron-builder.yml `appId`: the identity Setup gives Flow's shortcuts. */
const APP_ID = "com.gowtham.flow";
/**
 * The name Windows files "launch at startup" under. Electron derives it from
 * the application id when none is given, and releases before the id was set
 * used this one, so it stays: a new name would leave the old entry behind.
 */
const LOGIN_ITEM_NAME = "electron.app.Flow";

const READY_PREFIX = "FLOW_READY";
/** How long the backend gets to come up before we surface a failure. */
const STARTUP_TIMEOUT_MS = 60_000;
const BACKEND_GRACEFUL_SHUTDOWN_MS = 15_000;
const BACKEND_FORCE_KILL_MS = 5_000;
const DESKTOP_LOG_MAX_BYTES = 5 * 1024 * 1024;
const DESKTOP_LOG_BACKUPS = 3;
const DESKTOP_LOG_ENTRY_MAX_CHARS = 64 * 1024;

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
/**
 * The app is up: the backend answered and the page loaded. Before that, the
 * start-up loop reports a failure and offers the retry; after it, a crash is
 * offered a restart. Only one of the two may ever speak.
 */
let serving = false;
/** A launch asked for while quitting; honoured once, when this one is gone. */
let relaunching = false;
/** The user chose to close although something was running. */
let closeConfirmed = false;
let closePromptOpen = false;
/** @type {Promise<{ ok: boolean, origin: string }> | null} */
let backendRestart = null;
/** @type {Promise<void> | null} */
let backendShutdown = null;
/** @type {Set<{ resolve: () => void, reject: (error: Error) => void, timer: NodeJS.Timeout }>} */
const rendererReadyWaiters = new Set();

const hasSingleInstanceLock = app.requestSingleInstanceLock();
if (!hasSingleInstanceLock) app.quit();

const isPackaged = app.isPackaged;
// Windows ties a notification, and a pinned taskbar button, to the shortcut
// with this id. Without it they belong to no installed app.
if (isPackaged && process.platform === "win32") app.setAppUserModelId(APP_ID);
// Started from a terminal that has since closed, a write to it is an error
// event; unhandled, that would take the whole app down over a log line.
process.stdout.on("error", () => undefined);
const logFile = path.join(app.getPath("userData"), "desktop.log");
const windowStateFile = path.join(app.getPath("userData"), "window-state.json");
const desktopPreferencesFile = path.join(app.getPath("userData"), "desktop-preferences.json");

/** The settings the shell acts on itself; anything unusable becomes its default. */
function desktopPreferencesFrom(value) {
  return {
    launch_on_startup: value.launch_on_startup === true,
    restore_window: value.restore_window !== false,
    open_logs_on_error: value.open_logs_on_error === true,
    stop_key: stopKeyFrom(value.stop_key),
  };
}

function readDesktopPreferences() {
  try {
    return desktopPreferencesFrom(JSON.parse(fs.readFileSync(desktopPreferencesFile, "utf8")));
  } catch {
    return desktopPreferencesFrom({});
  }
}

let desktopPreferences = readDesktopPreferences();

/** Whether the system already starts this copy of Flow with the computer. */
function startsAtLogin(executable) {
  if (process.platform !== "win32") return app.getLoginItemSettings().openAtLogin;
  // Electron cuts an entry written without quotes at its spaces, and finds it
  // only when asked the same way: so ask both ways, and join what it cut.
  return [executable, `"${executable}"`].some((asked) =>
    app
      .getLoginItemSettings({ path: asked })
      .launchItems.some(
        (item) =>
          item.name === LOGIN_ITEM_NAME && [item.path, ...item.args].join(" ") === executable,
      ),
  );
}

function applyDesktopPreferences(value) {
  if (!value || typeof value !== "object") throw new Error("invalid desktop settings");
  const launchedBefore = desktopPreferences.launch_on_startup;
  desktopPreferences = desktopPreferencesFrom(value);
  try {
    const temp = `${desktopPreferencesFile}.tmp`;
    fs.writeFileSync(temp, JSON.stringify(desktopPreferences), { encoding: "utf8", mode: 0o600 });
    fs.renameSync(temp, desktopPreferencesFile);
  } catch (err) {
    log("could not persist desktop preferences:", err.message);
  }
  try {
    // Only the installed app: a checkout would register Electron itself, and a
    // smoke test, whose settings are a fresh profile's, would switch off the
    // installed app's own entry.
    if (
      isPackaged &&
      !process.env.FLOW_SMOKE_USER_DATA &&
      (process.platform === "win32" || process.platform === "darwin")
    ) {
      // The portable build runs from a folder that is removed on exit.
      const executable = process.env.PORTABLE_EXECUTABLE_FILE || process.execPath;
      const wanted = desktopPreferences.launch_on_startup;
      // Registering again would switch on what the user has since disabled in
      // Task Manager, so an entry that is there is left as it is.
      if (!wanted || !launchedBefore || !startsAtLogin(executable)) {
        app.setLoginItemSettings({
          openAtLogin: wanted,
          ...(process.platform === "win32" ? { name: LOGIN_ITEM_NAME, path: executable } : {}),
        });
      }
    }
  } catch (err) {
    log("could not update launch-at-login:", err.message);
  }
  const stop_key_works = activity.setStopKey(desktopPreferences.stop_key);
  return { ...desktopPreferences, stop_key_works };
}

function log(...parts) {
  const message = redactText(parts.join(" "), nativeLogSecrets());
  const boundedMessage =
    message.length > DESKTOP_LOG_ENTRY_MAX_CHARS
      ? `${message.slice(0, DESKTOP_LOG_ENTRY_MAX_CHARS)}… [truncated]`
      : message;
  const line = `[${new Date().toISOString()}] ${boundedMessage}\n`;
  try {
    const currentSize = fs.statSync(logFile, { throwIfNoEntry: false })?.size || 0;
    if (currentSize + Buffer.byteLength(line, "utf8") > DESKTOP_LOG_MAX_BYTES) {
      // Do not preserve an unbounded log created by an older build. Normal
      // rotations archive at most DESKTOP_LOG_MAX_BYTES per generation.
      if (currentSize > DESKTOP_LOG_MAX_BYTES) {
        fs.rmSync(logFile, { force: true });
      } else {
        fs.rmSync(`${logFile}.${DESKTOP_LOG_BACKUPS}`, { force: true });
        for (let index = DESKTOP_LOG_BACKUPS - 1; index >= 1; index -= 1) {
          const source = `${logFile}.${index}`;
          if (fs.existsSync(source)) fs.renameSync(source, `${logFile}.${index + 1}`);
        }
        if (fs.existsSync(logFile)) fs.renameSync(logFile, `${logFile}.1`);
      }
    }
    fs.appendFileSync(logFile, line, { encoding: "utf8", mode: 0o600 });
  } catch {
    /* logging must never break startup */
  }
  process.stdout.write(line);
}

function nativeLogSecrets() {
  return [
    authToken,
    process.env.FLOW_AUTH_TOKEN,
    process.env.OPENROUTER_API_KEY,
    process.env.TAVILY_API_KEY,
    process.env.QDRANT_API_KEY,
  ];
}

/** The default dark ground from styles.css. Shared by the window and the splash. */
const DEFAULT_GROUND = "#1f1e1d";

/**
 * The title bar (ADR-056). On Windows and Linux the system bar is hidden: the
 * app draws a strip in its own colours (TitleBar.tsx) and the system draws only
 * its minimise, maximise and close buttons over it, in the colours the renderer
 * reports. macOS keeps its own bar; Flow does not ship there.
 */
const CUSTOM_TITLE_BAR = process.platform === "win32" || process.platform === "linux";
const TITLE_BAR_HEIGHT = 36;
/** The smallest window the layout is made for. */
const MIN_WINDOW = { width: 900, height: 600 };
/** The default dark theme's --ground and --text-soft, until the renderer reports. */
const DEFAULT_TITLE_BAR = { color: DEFAULT_GROUND, symbolColor: "#c2c0b6" };
const HEX_COLOUR = /^#[0-9a-f]{6}$/i;

function validTitleBar(value) {
  return (
    value !== null &&
    typeof value === "object" &&
    HEX_COLOUR.test(String(value.color)) &&
    HEX_COLOUR.test(String(value.symbolColor))
  );
}

function rememberedTitleBar() {
  const saved = readWindowState().titleBar;
  return validTitleBar(saved)
    ? { color: saved.color, symbolColor: saved.symbolColor }
    : DEFAULT_TITLE_BAR;
}

/** Light text on a dark ground and dark text on a light one, for the splash. */
function readableOn(ground) {
  const value = Number.parseInt(ground.slice(1), 16);
  const [r, g, b] = [(value >> 16) & 255, (value >> 8) & 255, value & 255];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 140
    ? { text: "#202124", track: "#d8d8d3" }
    : { text: "#e8e8ea", track: "#2d3036" };
}

function readWindowState() {
  try {
    const value = JSON.parse(fs.readFileSync(windowStateFile, "utf8"));
    const sane = [value.width, value.height, value.x, value.y].every(
      (item) => item === undefined || (Number.isFinite(item) && Math.abs(item) < 100_000),
    );
    return sane ? value : {};
  } catch {
    return {};
  }
}

/** Change part of window-state.json, keeping what else it carries. */
function patchWindowState(patch, what) {
  const temp = `${windowStateFile}.tmp`;
  try {
    fs.writeFileSync(temp, JSON.stringify({ ...readWindowState(), ...patch }), {
      encoding: "utf8",
      mode: 0o600,
    });
    fs.renameSync(temp, windowStateFile);
  } catch (err) {
    log(`could not save ${what}:`, err.message);
  }
}

/**
 * The monitor the saved window's title strip is on, as far as it can still be
 * taken hold of there; null when it is off every screen.
 */
function monitorOf(saved) {
  if (!Number.isFinite(saved.x) || !Number.isFinite(saved.y)) return null;
  const right = saved.x + (Number(saved.width) || MIN_WINDOW.width);
  let best = null;
  let most = 0;
  for (const { workArea } of screen.getAllDisplays()) {
    const across = Math.min(right, workArea.x + workArea.width) - Math.max(saved.x, workArea.x);
    const down =
      Math.min(saved.y + TITLE_BAR_HEIGHT, workArea.y + workArea.height) -
      Math.max(saved.y, workArea.y);
    if (across < 64 || down < TITLE_BAR_HEIGHT / 2 || across <= most) continue;
    most = across;
    best = workArea;
  }
  return best;
}

/**
 * Size and place for the window: as saved, but no larger than the monitor it
 * was on. Without a place on a screen that is there, a size the main one fits.
 * With high scaling a screen can be smaller than the smallest window; then the
 * screen is the limit, or its lower end could never be reached.
 */
function normalizedWindowState(saved) {
  const monitor = monitorOf(saved);
  const area = monitor || screen.getPrimaryDisplay().workArea;
  const minWidth = Math.min(MIN_WINDOW.width, area.width);
  const minHeight = Math.min(MIN_WINDOW.height, area.height);
  return {
    width: Math.min(Math.max(Number(saved.width) || 1440, minWidth), area.width),
    height: Math.min(Math.max(Number(saved.height) || 900, minHeight), area.height),
    minWidth,
    minHeight,
    ...(monitor ? { x: saved.x, y: saved.y } : {}),
    maximized: saved.maximized === true,
  };
}

function saveWindowState() {
  if (!desktopPreferences.restore_window || !win || win.isDestroyed()) return;
  patchWindowState({ ...win.getNormalBounds(), maximized: win.isMaximized() }, "window state");
}

/**
 * The ground colour to paint the window with before the renderer takes over.
 *
 * Read from window-state.json, which the renderer keeps current through the
 * apply-desktop-settings channel. Falls back to the default dark ground, which
 * is what a first launch gets -- there is nothing to know yet, and the app
 * opens dark unless told otherwise.
 */
function rememberedGround() {
  const saved = readWindowState().ground;
  return typeof saved === "string" && /^#[0-9a-f]{6}$/i.test(saved) ? saved : DEFAULT_GROUND;
}

function rememberGround(ground) {
  if (typeof ground !== "string" || !/^#[0-9a-f]{6}$/i.test(ground)) return;
  patchWindowState({ ground }, "ground colour");
}

function loadingPage(message = "Starting the secure local agent…") {
  const escaped = String(message).replace(
    /[&<>"']/g,
    (character) =>
      ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;",
      })[character],
  );
  // Same ground as the window and the app, so the splash-to-app handoff is not
  // a visible colour step -- these were three different darks (#0b1020,
  // #111318, #111214) before. Inline SVG rather than an <img>: the CSP here is
  // `default-src 'none'`, which blocks every resource load, but markup in the
  // document is not a load.
  const ground = rememberedGround();
  // The splash was light text on any ground, so a light theme's splash was
  // near-white on near-white (B-185).
  const { text, track } = readableOn(ground);
  // The mark as FlowLogo.tsx draws it: three waves, the outer two softer.
  const wave = (y, opacity) =>
    `<path d="M7.5 ${y}C10.65 ${y - 3} 12.86 ${y - 3} 16 ${y}S21.36 ${y + 3} 24.5 ${y}" opacity="${opacity}"/>`;
  const mark =
    '<svg width="40" height="40" viewBox="0 0 32 32" fill="none" stroke="#7c83ff" stroke-width="2.2" stroke-linecap="round" aria-hidden="true">' +
    `${wave(11.5, 0.55)}${wave(16, 1)}${wave(20.5, 0.7)}</svg>`;
  // With the system title bar hidden, this strip is what moves the window
  // while the app loads; the system's buttons are drawn over its right end.
  const drag = CUSTOM_TITLE_BAR
    ? `.drag{position:fixed;top:0;left:0;right:0;height:${TITLE_BAR_HEIGHT}px;-webkit-app-region:drag}`
    : ".drag{display:none}";
  const html = `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>Flow</title><style>body{margin:0;background:${ground};color:${text};font:14px system-ui;display:grid;place-items:center;height:100vh}${drag}.wrap{text-align:center;display:grid;gap:16px;justify-items:center}.bar{width:132px;height:2px;border-radius:2px;background:${track};overflow:hidden}.bar i{display:block;width:40%;height:100%;border-radius:inherit;background:#7c83ff;animation:s 1.4s cubic-bezier(.2,0,0,1) infinite}@keyframes s{0%{transform:translateX(-100%)}100%{transform:translateX(250%)}}@media(prefers-reduced-motion:reduce){.bar i{animation:none}}</style><div class="drag"></div><div class="wrap">${mark}<div class="bar"><i></i></div><div>${escaped}</div></div>`;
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
  const binaryName = process.platform === "win32" ? "flow-server.exe" : "flow-server";
  if (isPackaged) {
    const binary = path.join(process.resourcesPath, "backend", binaryName);
    if (!fs.existsSync(binary)) return null;
    return { command: binary, args: [], cwd: path.dirname(binary) };
  }

  const backendDir = path.resolve(__dirname, "..", "..", "backend");
  const frozen = path.join(backendDir, "dist-server", "flow-server", binaryName);
  const venv = path.join(
    backendDir,
    ".venv",
    process.platform === "win32" ? "Scripts" : "bin",
    process.platform === "win32" ? "python.exe" : "python",
  );
  // Development must reflect the checked-out source. A stale frozen binary can
  // otherwise boot successfully while serving an older API contract. Opting in
  // to the frozen checkout binary remains useful for targeted smoke tests.
  if (process.env.FLOW_USE_FROZEN_BACKEND === "1" && fs.existsSync(frozen)) {
    return { command: frozen, args: [], cwd: path.dirname(frozen) };
  }
  const python = fs.existsSync(venv)
    ? venv
    : fs.existsSync(frozen)
      ? frozen
      : process.platform === "win32"
        ? "python"
        : "python3";
  if (python === frozen) return { command: frozen, args: [], cwd: path.dirname(frozen) };
  return { command: python, args: ["-m", "app.server"], cwd: backendDir };
}

/** Where Flow keeps what is the user's: tasks, settings, skills, previous versions. */
function dataFolder() {
  return path.join(app.getPath("userData"), "data");
}

/** Where the packaged app finds the built React files. */
function frontendDir() {
  return isPackaged
    ? path.join(process.resourcesPath, "frontend")
    : path.resolve(__dirname, "..", "..", "frontend", "dist");
}

/** Resolve once the server answers /health; reject on timeout, or as soon as it is gone. */
function waitForHealth(origin, timeoutMs, child = backend) {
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
      if (!child || child.exitCode !== null || child.signalCode !== null) {
        return reject(new Error("the backend stopped before it was ready"));
      }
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
  // No session: authorization runs before the upgrade, so a successful open
  // proves transport access on its own. The server then answers
  // "session_required" and closes. A probe session used to be created and
  // deleted on every launch, and opening it built a model client -- which,
  // before any provider was set up, logged a startup failure each time.
  await new Promise((resolve, reject) => {
    const url = `${origin.replace(/^http/, "ws")}/api/v2/ws`;
    const socket = new WebSocket(url, ["flow.v2", `flow.auth.${authToken}`]);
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
    socket.addEventListener("open", () => finish());
    socket.addEventListener("error", () => {
      finish(new Error("authenticated WebSocket check failed"));
    });
    socket.addEventListener("close", () => {
      if (!settled) finish(new Error("authenticated WebSocket check closed before response"));
    });
  });
}

/**
 * Spawn the backend and resolve with its origin once it's serving.
 *
 * We wait for the explicit handshake line rather than polling a guessed port:
 * the line says where it really listens, whatever `port` asked for, and a
 * startup crash surfaces immediately instead of as a silent timeout.
 */
function startBackend(port = 0) {
  const target = resolveBackend();
  if (!target) throw new Error("backend executable not found in resources");

  shuttingDown = false;
  authToken = crypto.randomBytes(32).toString("base64url");
  const env = {
    ...process.env,
    FRONTEND_DIR: frontendDir(),
    FLOW_AUTH_TOKEN: authToken,
    FLOW_DESKTOP_LOG_PATH: logFile,
  };
  // Persist user data (sessions DB, audit log) beside the app's other state
  // rather than next to the binary, which may sit in Program Files.
  env.DATA_DIR = dataFolder();
  // Installed, the backend reads only what is meant for it: a LOG_LEVEL set for
  // some other program must not keep Flow from starting (config.py).
  if (isPackaged) env.FLOW_INSTALLED = "1";
  else delete env.FLOW_INSTALLED;
  // CRITICAL: this is set in some shells, and it makes a spawned Electron run as
  // plain Node. Harmless for Python, but the child inherits our env and must not
  // pass it on to anything Electron-shaped.
  delete env.ELECTRON_RUN_AS_NODE;

  log("spawning backend:", target.command, target.args.join(" "));
  backend = spawn(target.command, [...target.args, "--port", String(port)], {
    cwd: target.cwd,
    env,
    // A dedicated POSIX process group lets the emergency shutdown path kill
    // ordinary descendants in one signal. Separately-sessioned children (for
    // example an `ollama serve` Flow started) are also found through the
    // process tree below.
    detached: process.platform !== "win32",
    windowsHide: true,
    stdio: ["ignore", "pipe", "pipe"],
  });

  return new Promise((resolve, reject) => {
    let settled = false;
    let buffer = "";
    let startupStderr = "";
    const stderrLines = createRedactedLineWriter((line) => log("backend:", line), {
      knownSecrets: nativeLogSecrets,
    });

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
        const ready = JSON.parse(line.slice(READY_PREFIX.length).trim());
        const { host } = ready;
        if (!Number.isInteger(ready.port) || ready.port < 1 || ready.port > 65_535) {
          throw new Error("backend reported an invalid port");
        }
        if (host !== "127.0.0.1" && host !== "::1") {
          throw new Error("backend reported a non-loopback host");
        }
        settled = true;
        clearTimeout(timer);
        resolve(host === "::1" ? `http://[::1]:${ready.port}` : `http://127.0.0.1:${ready.port}`);
      } catch (err) {
        settled = true;
        clearTimeout(timer);
        void stopBackend();
        reject(new Error(`could not parse readiness line: ${err.message}`));
      }
    });

    backend.stderr.on("data", (chunk) => {
      const text = chunk.toString();
      if (!settled) startupStderr = (startupStderr + text).slice(-16_384);
      stderrLines.write(chunk);
    });
    backend.stderr.on("end", () => stderrLines.end());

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
        const configurationError = startupStderr
          .split(/\r?\n/)
          .find((line) => line.startsWith("Invalid configuration:"));
        reject(
          new Error(
            configurationError
              ? redactText(configurationError, nativeLogSecrets()).slice(0, 2000)
              : `backend exited during startup (code ${code})`,
          ),
        );
      } else if (!shuttingDown) {
        if (serving) void recoverFromCrash(code);
        else backendStoppedEarly(code);
      }
    });
  });
}

/**
 * Start the backend at the address it had last time (see port.cjs), so what
 * the window remembers is still there. Should the port be taken between the
 * check and the bind, the system's choice is better than not starting.
 */
async function launchBackend() {
  const port = await choosePort({
    read: readWindowState,
    remember: (state) => patchWindowState(state, "backend port"),
  });
  try {
    return await startBackend(port);
  } catch (err) {
    if (!port || applicationQuitting || err.message.startsWith("Invalid configuration:")) throw err;
    log(`backend did not start on port ${port}; letting the system choose:`, err.message);
    await stopBackend();
    return startBackend(0);
  }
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

/**
 * Snapshot every POSIX descendant while the backend still owns the tree.
 *
 * Some backend-managed tools deliberately start their own process session, so
 * killing only the backend's process group can leave them running. PPID
 * traversal crosses session boundaries and the group kill below catches any
 * same-group child created after this snapshot.
 */
function posixDescendantPids(rootPid) {
  if (!Number.isInteger(rootPid) || rootPid <= 1) return [];
  let listing;
  try {
    listing = spawnSync("ps", ["-eo", "pid=,ppid="], {
      encoding: "utf8",
      windowsHide: true,
      stdio: ["ignore", "pipe", "ignore"],
      timeout: BACKEND_FORCE_KILL_MS,
      maxBuffer: 4 * 1024 * 1024,
    });
  } catch {
    return [];
  }
  if (listing.error || listing.status !== 0 || typeof listing.stdout !== "string") return [];

  const children = new Map();
  for (const line of listing.stdout.split(/\r?\n/)) {
    const match = /^\s*(\d+)\s+(\d+)\s*$/.exec(line);
    if (!match) continue;
    const pid = Number(match[1]);
    const parentPid = Number(match[2]);
    if (!Number.isSafeInteger(pid) || pid <= 1 || !Number.isSafeInteger(parentPid)) continue;
    const siblings = children.get(parentPid) || [];
    siblings.push(pid);
    children.set(parentPid, siblings);
  }

  const ordered = [];
  const visited = new Set([rootPid]);
  const visit = (parentPid) => {
    for (const pid of children.get(parentPid) || []) {
      if (visited.has(pid)) continue;
      visited.add(pid);
      visit(pid);
      ordered.push(pid);
    }
  };
  visit(rootPid);
  return ordered;
}

function forceTerminatePosixBackendTree(rootPid) {
  if (!Number.isInteger(rootPid) || rootPid <= 1) return;
  for (const pid of posixDescendantPids(rootPid)) {
    try {
      process.kill(pid, "SIGKILL");
    } catch {
      /* exited between the process snapshot and the signal */
    }
  }
  try {
    // startBackend creates a dedicated group whose id is the backend pid.
    process.kill(-rootPid, "SIGKILL");
  } catch {
    try {
      process.kill(rootPid, "SIGKILL");
    } catch {
      /* already gone */
    }
  }
}

function forceTerminateBackendTree(child) {
  if (child.exitCode !== null || child.signalCode !== null || !child.pid) {
    return Promise.resolve();
  }
  if (process.platform !== "win32") {
    forceTerminatePosixBackendTree(child.pid);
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
      try {
        killer?.kill();
      } catch {
        // Cleanup/recovery is best effort when the process or shell is already unavailable.
      }
      finish();
    }, BACKEND_FORCE_KILL_MS);
    try {
      killer = spawn("taskkill.exe", ["/pid", String(child.pid), "/t", "/f"], {
        windowsHide: true,
        stdio: "ignore",
      });
      killer.once("exit", finish);
      killer.once("error", finish);
    } catch {
      finish();
    }
  });
}

// ---- The stop key and the "Flow is using…" indicator (3.0) -----------------
//
// The backend streams what it is doing; the stop key is registered only while
// something runs, and the indicator is shown while computer use drives an app.
// Both reach the same endpoint, which stops every run at once.

/** @type {AbortController | null} */
let activityWatch = null;
/** @type {ReturnType<typeof createIndicator> | null} */
let indicator = null;

async function controlRequest(pathname, body) {
  const origin = backendOrigin;
  const token = authToken;
  if (!origin || !token) throw new Error("the backend is not running");
  const response = await fetch(`${origin}${pathname}`, {
    method: "POST",
    signal: AbortSignal.timeout(2_500),
    headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

async function requestStopAll(source) {
  const started = Date.now();
  try {
    const summary = await controlRequest("/api/v1/runtime/stop-all");
    log(`stop-all (${source}) answered in ${Date.now() - started} ms:`, JSON.stringify(summary));
  } catch (err) {
    log(`stop-all (${source}) failed:`, err.message);
  }
}

function desktopIndicator() {
  if (!indicator) {
    indicator = createIndicator({
      BrowserWindow,
      screen,
      ipcMain,
      onStop: () => void requestStopAll("indicator"),
      onVisible: (visible) => {
        controlRequest("/api/v1/runtime/indicator", { visible }).catch((err) =>
          log("indicator report failed:", err.message),
        );
      },
      log,
    });
  }
  return indicator;
}

/** The key is a way out, so one that does not work is said, not only logged. */
function tellStopKeyRefused(key) {
  const title = "Flow's stop key does not work";
  const body = `Flow could not get ${keyLabel(key)}; another app may be using it. Choose a different one in Settings → Keyboard shortcuts. Until then, use Stop in Flow.`;
  if (notify({ title, body })) return;
  const options = { type: "warning", title: "Flow", message: title, detail: body, noLink: true };
  void (win && !win.isDestroyed()
    ? dialog.showMessageBox(win, options)
    : dialog.showMessageBox(options));
}

const activity = createActivityController(
  {
    registerStopKey: (key) => {
      try {
        return globalShortcut.register(key, () => void requestStopAll("stop key"));
      } catch (err) {
        log("stop key registration failed:", err.message);
        return false;
      }
    },
    unregisterStopKey: (key) => {
      try {
        globalShortcut.unregister(key);
      } catch {
        // Already gone with the app.
      }
    },
    stopKeyRefused: tellStopKeyRefused,
    showIndicator: (appName, key) => desktopIndicator().show(appName, key),
    hideIndicator: () => {
      if (indicator) indicator.hide();
    },
    log,
  },
  desktopPreferences.stop_key,
);

function startActivityWatch() {
  stopActivityWatch();
  const controller = new AbortController();
  activityWatch = controller;
  void watchActivity({
    origin: backendOrigin,
    token: authToken,
    signal: controller.signal,
    onSnapshot: (snapshot) => activity.update(snapshot),
    onDisconnect: () => activity.reset(),
    log,
  });
}

function stopActivityWatch() {
  if (activityWatch) {
    activityWatch.abort();
    activityWatch = null;
  }
  activity.reset();
}

function stopBackend() {
  serving = false;
  stopActivityWatch();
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
      try {
        child.kill("SIGTERM");
      } catch {
        // Cleanup/recovery is best effort when the process or shell is already unavailable.
      }
    }
    const graceMs =
      gracefulRequested || process.platform !== "win32" ? BACKEND_GRACEFUL_SHUTDOWN_MS : 250;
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
  closeConfirmed = false;
  const saved = normalizedWindowState(desktopPreferences.restore_window ? readWindowState() : {});
  win = new BrowserWindow({
    width: saved.width,
    height: saved.height,
    ...(Number.isFinite(saved.x) && Number.isFinite(saved.y) ? { x: saved.x, y: saved.y } : {}),
    minWidth: saved.minWidth,
    minHeight: saved.minHeight,
    // The ground the renderer will paint, so there is no flash before first
    // paint. This used to be a fixed "#0b1020" -- a navy that appears in no
    // theme the app ships, and dark even for someone using a light theme, who
    // therefore got a dark flash instead of a white one. The renderer reports
    // its resolved ground on every appearance change; see rememberGround().
    backgroundColor: rememberedGround(),
    ...(CUSTOM_TITLE_BAR
      ? {
          titleBarStyle: "hidden",
          titleBarOverlay: { ...rememberedTitleBar(), height: TITLE_BAR_HEIGHT },
        }
      : {}),
    show: false,
    icon: path.join(__dirname, "..", "build", "icon.png"),
    title: "Flow",
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      // The renderer is a plain web app that needs no Node access; keeping the
      // isolation defaults means a compromised page can't reach the filesystem.
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      // Windows and macOS check spelling themselves. On Linux Chromium would
      // download a dictionary from Google first, which nobody here agreed to.
      spellcheck: process.platform !== "linux",
    },
  });

  win.once("ready-to-show", () => {
    if (saved.maximized) win?.maximize();
    win?.show();
  });
  win.on("closed", () => {
    win = null;
    // Hidden, the indicator's window still counts as one: left open, the last
    // window never closes, and Flow would run on with nothing to show for it.
    if (indicator) indicator.destroy();
  });
  win.on("close", (event) => {
    saveWindowState();
    if (closeConfirmed || applicationQuitting || !activity.busy) return;
    event.preventDefault();
    void confirmClose();
  });
  // Windows is signing out or shutting down: the backend is about to be ended
  // for us, and a dialog about it would hold that up.
  win.on("session-end", () => {
    applicationQuitting = true;
    shuttingDown = true;
  });

  // External links open in the real browser, never inside the shell.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:/i.test(url) && !isBackendUrl(url)) {
      void shell.openExternal(url);
    }
    return { action: "deny" };
  });

  // `will-navigate` fires only for navigation the *renderer* starts. The splash
  // and failure pages are data: URLs, but every one of them is loaded from the
  // main process via loadURL(), which does not emit this event -- so they never
  // needed an exception here, and the one that used to be on this line only
  // widened the guard. Without it, a compromised renderer could navigate itself
  // to a data: URL and land in an opaque origin, where the app's CSP
  // (connect-src 'self') no longer applies -- discarding the very egress limit
  // that CSP is set for.
  win.webContents.on("will-navigate", (event, url) => {
    if (!isBackendUrl(url)) {
      event.preventDefault();
    }
  });
  win.webContents.on("will-redirect", (event, url) => {
    if (!isBackendUrl(url)) event.preventDefault();
  });

  // No camera, microphone, geolocation, notifications, MIDI, USB, or other
  // ambient browser privileges are part of this local workbench. Writing to
  // the clipboard is: it is what every Copy button does, and only on a click.
  win.webContents.session.setPermissionRequestHandler((contents, permission, callback, details) => {
    callback(permissionAllowed(permission, details?.requestingUrl || contents.getURL()));
  });
  win.webContents.session.setPermissionCheckHandler((_contents, permission, requestingOrigin) =>
    permissionAllowed(permission, requestingOrigin),
  );

  // The system asks where to save; from there on the page only learns that it
  // is done, and may ask for the file to be shown (downloads.cjs).
  win.webContents.session.off("will-download", followDownload);
  win.webContents.session.on("will-download", followDownload);

  win.webContents.on("context-menu", (_event, params) => {
    const template = contextMenuTemplate(params, {
      replaceMisspelling: (word) => win?.webContents.replaceMisspelling(word),
      addToDictionary: (word) => win?.webContents.session.addWordToSpellCheckerDictionary(word),
      copyText: (text) => clipboard.writeText(text),
    });
    if (template.length && win) Menu.buildFromTemplate(template).popup({ window: win });
  });

  win.webContents.on("render-process-gone", (_event, details) => {
    log("renderer gone:", details.reason, String(details.exitCode));
    if (details.reason !== "clean-exit") void recoverRenderer();
  });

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

/** The one browser permission the app uses, and only for its own page. */
function permissionAllowed(permission, url) {
  return permission === "clipboard-sanitized-write" && isBackendUrl(url);
}

/** Ask before closing ends work under way; what it has done is already saved. */
async function confirmClose() {
  if (closePromptOpen || !win || win.isDestroyed()) return;
  closePromptOpen = true;
  try {
    const { response } = await dialog.showMessageBox(win, {
      type: "question",
      title: "Flow",
      message: "Flow is still working",
      detail:
        "Closing Flow stops what is running. What it has done so far is saved, and you can carry on from there next time.",
      buttons: ["Keep working", "Stop and close"],
      defaultId: 0,
      cancelId: 0,
      noLink: true,
    });
    if (response !== 1 || !win || win.isDestroyed()) return;
    closeConfirmed = true;
    win.close();
  } finally {
    closePromptOpen = false;
  }
}

/** When the page's process last had to be started again, newest last. */
let rendererRestarts = [];

/**
 * The page's own process ended (out of memory, a driver fault). The backend
 * and its runs are untouched, so load the page again; if that keeps failing,
 * ask rather than loop.
 */
async function recoverRenderer() {
  if (!serving || applicationQuitting || !win || win.isDestroyed()) return;
  const now = Date.now();
  rendererRestarts = [...rendererRestarts.filter((at) => now - at < 60_000), now];
  if (
    rendererRestarts.length > 2 &&
    !(await offerRecovery(
      "Flow's window stopped working",
      "The window closed unexpectedly more than once. Your tasks are saved, and anything running carries on.",
      "Reload the window",
    ))
  ) {
    return;
  }
  if (win && !win.isDestroyed()) {
    await win
      .loadURL(backendOrigin)
      .catch((err) => log("could not reload the window:", err.message));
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
      timeoutMs,
    );
    rendererReadyWaiters.add(waiter);
  });
}

async function performBackendRestart() {
  if (applicationQuitting) throw new Error("Flow is shutting down");
  if (win && !win.isDestroyed()) await win.loadURL(loadingPage("Restarting the local agent…"));
  await stopBackend();
  if (applicationQuitting) throw new Error("Flow is shutting down");
  backendOrigin = await launchBackend();
  await waitForHealth(backendOrigin, STARTUP_TIMEOUT_MS);
  await verifyAuthenticatedTransport(backendOrigin);
  const settings = await authenticatedRequest(backendOrigin, "/api/v1/settings");
  applyDesktopPreferences(settings.desktop);
  startActivityWatch();
  if (win && !win.isDestroyed()) {
    const rendererReady = waitForRendererReady();
    await Promise.all([win.loadURL(backendOrigin), rendererReady]);
  }
  if (!backendRunning()) throw new Error("the local agent stopped again");
  serving = true;
  return { ok: true, origin: backendOrigin };
}

/**
 * Restart until it works or the user gives up. The page that asked is replaced
 * by the splash while this runs, so a failure has nobody left to report to: it
 * used to leave "Restarting the local agent…" on screen for good.
 */
async function restartUntilServing() {
  for (;;) {
    try {
      return await performBackendRestart();
    } catch (err) {
      log("restart failed:", err.message);
      if (applicationQuitting) throw err;
      if (win && !win.isDestroyed()) {
        await win.loadURL(loadingPage(`Restart failed: ${err.message}`)).catch(() => undefined);
      }
      const retry = await offerRecovery(
        "Flow could not restart",
        `The local agent did not start again.

${err.message}`,
      );
      if (!retry) throw err;
    }
  }
}

function restartBackend() {
  if (!backendRestart) {
    backendRestart = restartUntilServing().finally(() => {
      backendRestart = null;
    });
  }
  return backendRestart;
}

function backendRunning() {
  return Boolean(backend) && backend.exitCode === null && backend.signalCode === null;
}

/**
 * The backend ended after it had started and before Flow was in use. Whoever
 * waits for the page to be ready learns why it never will be, now rather than
 * after half a minute; every other step of a start fails by itself.
 */
function backendStoppedEarly(code) {
  for (const waiter of [...rendererReadyWaiters]) {
    waiter.reject(new Error(`the local agent stopped (code ${code})`));
  }
}

/**
 * From here on a backend that ends is a crash in use. One that ended a moment
 * ago was in neither state, and left a window that could only reconnect.
 */
async function startServing() {
  serving = backendRunning();
  if (!serving && !applicationQuitting) await recoverFromCrash(backend?.exitCode ?? "unknown");
}

/**
 * The backend ended by itself while Flow was in use: say so, and offer the way
 * back, rather than leaving a window that can only say "Reconnecting…".
 */
async function recoverFromCrash(code) {
  serving = false;
  stopActivityWatch();
  if (applicationQuitting || backendRestart) return;
  const retry = await offerRecovery(
    "Flow's local agent stopped",
    `It ended unexpectedly (code ${code}). Your tasks are saved; anything that was running has stopped.`,
    "Restart",
  );
  if (retry) await restartBackend().catch(() => undefined);
}

ipcMain.on("flow:ground", (event, color) => {
  if (!trustedRenderer(event)) return;
  rememberGround(color);
  // Apply it now too, so a theme change mid-session does not leave the window
  // flashing the previous ground on the next resize or restore.
  if (win && !win.isDestroyed() && /^#[0-9a-f]{6}$/i.test(String(color))) {
    try {
      win.setBackgroundColor(String(color));
    } catch {
      /* older Electron on some platforms; the persisted value still applies */
    }
  }
});

/**
 * The colours of the title strip the renderer draws, so the system's buttons
 * sit on the same colour as the strip in every theme (ADR-056). Remembered, so
 * the next launch opens in them.
 */
ipcMain.on("flow:title-bar", (event, value) => {
  if (!trustedRenderer(event) || !CUSTOM_TITLE_BAR || !validTitleBar(value)) return;
  const colours = { color: value.color, symbolColor: value.symbolColor };
  if (win && !win.isDestroyed()) {
    win.setTitleBarOverlay({ ...colours, height: TITLE_BAR_HEIGHT });
  }
  patchWindowState({ titleBar: colours }, "title bar colours");
});

ipcMain.on("flow:renderer-ready", (event) => {
  if (!trustedRenderer(event)) return;
  log("renderer ready");
  for (const waiter of [...rendererReadyWaiters]) waiter.resolve();
});

ipcMain.handle("flow:get-auth-token", (event) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  return authToken;
});

ipcMain.handle("flow:select-workspace", async (event) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  const result = await dialog.showOpenDialog(win, {
    title: "Select a workspace",
    properties: ["openDirectory", "createDirectory"],
  });
  return result.canceled ? null : result.filePaths[0] || null;
});

ipcMain.handle("flow:restart-backend", async (event) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  return restartBackend();
});

ipcMain.handle("flow:open-logs", async (event) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  await shell.showItemInFolder(logFile);
  return true;
});

/** The folders Settings can open, by name; the page sends no path. */
const FLOW_FOLDERS = {
  data: dataFolder,
  skills: () => path.join(dataFolder(), "skills"),
};

ipcMain.handle("flow:open-folder", async (event, which) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  if (!Object.prototype.hasOwnProperty.call(FLOW_FOLDERS, which)) return false;
  const folder = FLOW_FOLDERS[which]();
  try {
    // Nobody has made the skills folder until the first skill is added.
    fs.mkdirSync(folder, { recursive: true });
    if (!fs.statSync(folder).isDirectory()) return false;
  } catch (err) {
    log(`could not open the ${which} folder:`, err.message);
    return false;
  }
  return (await shell.openPath(folder)) === "";
});

const downloads = createDownloads({
  showInFolder: (file) => shell.showItemInFolder(file),
  announce: (done) => {
    if (win && !win.isDestroyed() && isBackendUrl(win.webContents.getURL())) {
      win.webContents.send("flow:download-done", done);
    }
  },
  log,
});

function followDownload(_event, item, contents) {
  if (win && !win.isDestroyed() && contents === win.webContents) downloads.follow(item);
}

ipcMain.handle("flow:show-download", (event, id) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  return downloads.show(id);
});

/** The legal texts the About page can open, by name; nothing else is reachable. */
const LEGAL_FILES = { license: "LICENSE.txt", notices: "THIRD_PARTY_NOTICES.txt" };

ipcMain.handle("flow:open-legal", async (event, which) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  if (!Object.prototype.hasOwnProperty.call(LEGAL_FILES, which)) return false;
  // Packaged, both files sit in resources/ (electron-builder.yml); in
  // development they are at the repository root.
  const folder = isPackaged ? process.resourcesPath : path.join(__dirname, "..", "..");
  const failure = await shell.openPath(path.join(folder, LEGAL_FILES[which]));
  return failure === "";
});

ipcMain.handle("flow:diagnostics", (event) => {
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

ipcMain.handle("flow:export-diagnostics", async (event) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  return saveDiagnostics({ origin: backendOrigin, token: authToken, window: win, dialog, log });
});

ipcMain.handle("flow:apply-desktop-settings", (event, value) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  return applyDesktopPreferences(value);
});

const notify = createNotifier({
  Notification,
  window: () => win,
  openRoute: (route) => {
    if (win && !win.isDestroyed() && isBackendUrl(win.webContents.getURL())) {
      win.webContents.send("flow:open-route", route);
    }
  },
  log,
});

ipcMain.handle("flow:notify", (event, value) => {
  if (!trustedRenderer(event)) throw new Error("untrusted renderer");
  return notify(value);
});

/**
 * Offer a way out of a failed launch instead of dead-ending.
 *
 * The old path showed an error box and left the window on a static `data:`
 * page. That page runs under `default-src 'none'` and has no scripting, so it
 * could not offer a retry: a transient failure (a port still held by a
 * previous run, an antivirus scan delaying the first exec) bricked the launch
 * and the only recourse was to quit and start again. A native message box
 * needs no renderer, so it works even here.
 *
 * @returns true when the user asked to try again.
 */
async function offerRecovery(title, message, retryLabel = "Try again") {
  const { response } = await dialog.showMessageBox({
    type: "error",
    title,
    message: title,
    detail: `${message}

Log: ${logFile}`,
    buttons: [retryLabel, "Open logs", "Quit"],
    defaultId: 0,
    cancelId: 2,
    noLink: true,
  });
  if (response === 1) {
    try {
      shell.showItemInFolder(logFile);
    } catch {
      // Cleanup/recovery is best effort when the process or shell is already unavailable.
    }
    return offerRecovery(title, message, retryLabel);
  }
  if (response === 0) return true;
  applicationQuitting = true;
  app.quit();
  return false;
}

// Guarded by the lock: `app.quit()` above only *requests* a quit, so without
// this a second launch still reaches `ready` and races the first, spawning a
// second Python backend, with its own auth token, against the same database.
if (hasSingleInstanceLock)
  app.whenReady().then(async () => {
    log("app ready; packaged =", String(isPackaged));
    Menu.setApplicationMenu(null);
    createWindow();
    // The address is the same as last time (port.cjs), so a page cached by an
    // earlier version could be served to this one. Files come from this
    // computer; a cache saves nothing here.
    await win?.webContents.session.clearCache().catch(() => undefined);

    // Each pass is driven by the user pressing "Try again", never by a timer.
    for (let attempt = 1; ; attempt += 1) {
      try {
        backendOrigin = await launchBackend();
        log("backend origin", backendOrigin);
        await waitForHealth(backendOrigin, STARTUP_TIMEOUT_MS);
        log("backend healthy");
        await verifyAuthenticatedTransport(backendOrigin);
        log("authenticated transport healthy");
        const settings = await authenticatedRequest(backendOrigin, "/api/v1/settings");
        applyDesktopPreferences(settings.desktop);
        // Only once the app works: an update must never race a failed start.
        startUpdateChecks({ isPackaged, log });
        startActivityWatch();
        break;
      } catch (err) {
        // Closed while it was starting: that is why it failed, and not news.
        if (applicationQuitting) return;
        log(`startup failed (attempt ${attempt}):`, err.message);
        if (desktopPreferences.open_logs_on_error) {
          try {
            shell.showItemInFolder(logFile);
          } catch {
            // Cleanup/recovery is best effort when the process or shell is already unavailable.
          }
        }
        if (win && !win.isDestroyed()) {
          await win.loadURL(loadingPage(`Startup failed: ${err.message}`));
        }
        const retry = await offerRecovery(
          "Flow failed to start",
          `The agent backend could not be started.

${err.message}`,
        );
        if (!retry) return;
        // A half-started backend would otherwise hold the port against the retry.
        await stopBackend().catch(() => undefined);
        if (win && !win.isDestroyed()) {
          await win.loadURL(loadingPage());
        }
      }
    }

    for (;;) {
      try {
        if (win && !win.isDestroyed()) {
          const rendererReady = waitForRendererReady();
          await Promise.all([win.loadURL(backendOrigin), rendererReady]);
        }
        break;
      } catch (err) {
        if (applicationQuitting) return;
        log("renderer startup failed:", err.message);
        // Unlike the backend path, this used to leave the window showing whatever
        // the failed load produced, with no explanation on screen at all.
        if (win && !win.isDestroyed()) {
          await win.loadURL(loadingPage(`Interface failed to load: ${err.message}`));
        }
        const retry = await offerRecovery(
          "Flow failed to load",
          `The desktop interface did not finish starting.

${err.message}`,
        );
        if (!retry) return;
        // Loading the page again cannot help if the backend went down with it.
        if (!backendRunning()) {
          await restartBackend().catch(() => undefined);
          break;
        }
      }
    }
    await startServing();

    // macOS convention; harmless elsewhere.
    app.on("activate", () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow(backendOrigin);
    });
  });

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

app.on("will-quit", () => {
  globalShortcut.unregisterAll();
  if (indicator) indicator.destroy();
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
      spawnSync("taskkill.exe", ["/pid", String(backend.pid), "/t", "/f"], {
        windowsHide: true,
        stdio: "ignore",
        timeout: BACKEND_FORCE_KILL_MS,
      });
    } else if (backend.pid) {
      forceTerminatePosixBackendTree(backend.pid);
    }
  } catch {
    /* the process is already exiting; this is the last-resort cleanup path */
  }
});

app.on("second-instance", () => {
  if (applicationQuitting) {
    // Opened again while the last one is still putting its work away: there is
    // no window left to show, so start afresh once it has gone.
    if (relaunching) return;
    relaunching = true;
    app.relaunch(
      process.env.PORTABLE_EXECUTABLE_FILE
        ? { execPath: process.env.PORTABLE_EXECUTABLE_FILE }
        : undefined,
    );
    return;
  }
  if (win) bringForward(win);
});
