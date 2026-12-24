/** What the shell does when something goes wrong, on its real functions. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import { runInNewContext } from "node:vm";

const require = createRequire(import.meta.url);
const { stopKeyFrom, keyLabel } = require("../electron/activity.cjs");

const source = readFileSync(new URL("../electron/main.cjs", import.meta.url), "utf8");

/** Run top-level functions of main.cjs together, with the given globals. */
function shell(names, globals = {}) {
  const parts = names.map((name) => {
    const start = [`async function ${name}(`, `function ${name}(`]
      .map((head) => source.indexOf(`\n${head}`))
      .find((index) => index >= 0);
    assert.ok(start !== undefined, `${name} exists`);
    return source.slice(start, source.indexOf("\n}\n", start) + 2);
  });
  const context = { log: () => undefined, applicationQuitting: false, ...globals };
  runInNewContext(parts.join("\n"), context);
  return context;
}

test("only the clipboard, and only for the app's own page, is permitted", () => {
  const { permissionAllowed } = shell(["permissionAllowed", "isBackendUrl"], {
    URL,
    backendOrigin: "http://127.0.0.1:21000",
  });
  // Denying this one too made every Copy button in the app do nothing.
  assert.equal(permissionAllowed("clipboard-sanitized-write", "http://127.0.0.1:21000/"), true);
  assert.equal(permissionAllowed("clipboard-sanitized-write", "https://example.com/"), false);
  assert.equal(permissionAllowed("clipboard-sanitized-write", "http://127.0.0.1:21001/"), false);
  for (const permission of ["clipboard-read", "media", "geolocation", "notifications", "usb"]) {
    assert.equal(permissionAllowed(permission, "http://127.0.0.1:21000/"), false, permission);
  }
});

test("a restart that fails asks, and tries again, instead of leaving the splash", async () => {
  let attempts = 0;
  const asked = [];
  const pages = [];
  const { restartUntilServing } = shell(["restartUntilServing"], {
    performBackendRestart: async () => {
      attempts += 1;
      if (attempts < 3) throw new Error(`no start ${attempts}`);
      return { ok: true };
    },
    offerRecovery: async (title, message) => {
      asked.push(`${title}: ${message}`);
      return true;
    },
    loadingPage: (message) => message,
    win: { isDestroyed: () => false, loadURL: async (page) => pages.push(page) },
  });
  assert.equal((await restartUntilServing()).ok, true);
  assert.equal(attempts, 3);
  assert.equal(asked.length, 2);
  assert.match(asked[1], /could not restart[\s\S]*no start 2/);
  assert.deepEqual(pages, ["Restart failed: no start 1", "Restart failed: no start 2"]);
});

test("a restart stopped by quitting asks nothing", async () => {
  const context = shell(["restartUntilServing"], {
    performBackendRestart: async () => {
      context.applicationQuitting = true;
      throw new Error("Flow is shutting down");
    },
    offerRecovery: async () => assert.fail("asked while quitting"),
    win: null,
  });
  await assert.rejects(context.restartUntilServing(), /shutting down/);
});

test("a backend that crashed in use offers a restart, once", async () => {
  let restarts = 0;
  const context = shell(["recoverFromCrash"], {
    serving: true,
    backendRestart: null,
    stopActivityWatch: () => undefined,
    offerRecovery: async (_title, message, label) => {
      assert.match(message, /code 3/);
      assert.equal(label, "Restart");
      return true;
    },
    restartBackend: async () => {
      restarts += 1;
    },
  });
  await context.recoverFromCrash(3);
  assert.equal(restarts, 1);
  assert.equal(context.serving, false);
  context.backendRestart = Promise.resolve();
  await context.recoverFromCrash(3);
  assert.equal(restarts, 1, "a restart already under way is left alone");
});

test("a backend that dies while the page loads is news at once", async () => {
  const child = { exitCode: null, signalCode: null };
  const context = shell(["backendStoppedEarly", "waitForRendererReady", "backendRunning"], {
    setTimeout,
    clearTimeout,
    rendererReadyWaiters: new Set(),
    backend: child,
  });
  // The page can never say it is ready: it used to be waited for 30 seconds.
  const ready = context.waitForRendererReady(60_000);
  child.exitCode = 3;
  context.backendStoppedEarly(3);
  await assert.rejects(ready, /local agent stopped \(code 3\)/);
  assert.equal(context.rendererReadyWaiters.size, 0);
  const exit = source.slice(source.indexOf('backend.on("exit"'));
  assert.match(
    exit.slice(0, exit.indexOf("\n    });\n")),
    /else if \(!shuttingDown\) \{\s*if \(serving\) void recoverFromCrash\(code\);[\s\S]*else backendStoppedEarly\(code\);/,
  );
});

test("a backend gone just as the page was ready still offers a restart", async () => {
  const asked = [];
  const context = shell(["startServing", "backendRunning"], {
    serving: false,
    backend: { exitCode: 7, signalCode: null },
    recoverFromCrash: async (code) => asked.push(code),
  });
  await context.startServing();
  assert.equal(context.serving, false);
  assert.deepEqual(asked, [7]);

  context.backend = { exitCode: null, signalCode: null };
  await context.startServing();
  assert.equal(context.serving, true);
  assert.deepEqual(asked, [7]);

  // Closed meanwhile: nothing to offer.
  context.backend = null;
  context.applicationQuitting = true;
  await context.startServing();
  assert.deepEqual(asked, [7]);
});

test("a restart whose backend dies again is not called a success", async () => {
  const context = shell(["performBackendRestart", "backendRunning"], {
    serving: false,
    backend: null,
    backendOrigin: "",
    STARTUP_TIMEOUT_MS: 1,
    win: { isDestroyed: () => false, loadURL: async () => undefined },
    loadingPage: () => "",
    stopBackend: async () => undefined,
    launchBackend: async () => "http://127.0.0.1:21000",
    waitForHealth: async () => undefined,
    verifyAuthenticatedTransport: async () => undefined,
    authenticatedRequest: async () => ({ desktop: {} }),
    applyDesktopPreferences: () => undefined,
    startActivityWatch: () => undefined,
    waitForRendererReady: async () => {
      context.backend = { exitCode: 5, signalCode: null };
    },
  });
  await assert.rejects(context.performBackendRestart(), /stopped again/);
  assert.equal(context.serving, false);
});

test("a lost page is loaded again, and a page that keeps failing asks", async () => {
  const loads = [];
  let asked = 0;
  const context = shell(["recoverRenderer"], {
    Date,
    serving: true,
    rendererRestarts: [],
    backendOrigin: "http://127.0.0.1:21000",
    offerRecovery: async () => {
      asked += 1;
      return false;
    },
    win: { isDestroyed: () => false, loadURL: async (url) => loads.push(url) },
  });
  await context.recoverRenderer();
  await context.recoverRenderer();
  assert.equal(loads.length, 2);
  assert.equal(asked, 0);
  await context.recoverRenderer();
  assert.equal(asked, 1);
  assert.equal(loads.length, 2);
});

test("closing while something runs asks first, and closes only when told to", async () => {
  let answer = 0;
  let closed = 0;
  const context = shell(["confirmClose"], {
    closePromptOpen: false,
    closeConfirmed: false,
    dialog: {
      showMessageBox: async (_win, options) => {
        assert.equal(options.buttons[options.defaultId], "Keep working");
        return { response: answer };
      },
    },
    win: { isDestroyed: () => false, close: () => (closed += 1) },
  });
  await context.confirmClose();
  assert.equal(closed, 0);
  assert.equal(context.closeConfirmed, false);
  answer = 1;
  await context.confirmClose();
  assert.equal(closed, 1);
  assert.equal(context.closeConfirmed, true);
  assert.match(
    source,
    /if \(closeConfirmed \|\| applicationQuitting \|\| !activity\.busy\) return;\s*event\.preventDefault\(\);/,
  );
});

test("a backend that dies while starting fails at once, not after a minute", async () => {
  const child = { exitCode: 1, signalCode: null };
  const { waitForHealth } = shell(["waitForHealth"], {
    Date,
    setTimeout,
    backend: child,
    http: {
      get: () => {
        const request = {
          on: (name, callback) => name === "error" && queueMicrotask(callback),
          setTimeout: () => undefined,
        };
        return request;
      },
    },
  });
  await assert.rejects(waitForHealth("http://127.0.0.1:1", 60_000), /stopped before it was ready/);
});

test("the remembered port is dropped for this launch when the backend cannot have it", async () => {
  const asked = [];
  const context = shell(["launchBackend"], {
    choosePort: async () => 21_005,
    readWindowState: () => ({}),
    patchWindowState: () => undefined,
    stopBackend: async () => undefined,
    startBackend: async (port) => {
      asked.push(port);
      if (port) throw new Error("backend exited during startup (code 1)");
      return "http://127.0.0.1:50000";
    },
  });
  assert.equal(await context.launchBackend(), "http://127.0.0.1:50000");
  assert.deepEqual(asked, [21_005, 0]);

  asked.length = 0;
  context.startBackend = async (port) => {
    asked.push(port);
    throw new Error("Invalid configuration: LLM_TEMPERATURE");
  };
  await assert.rejects(context.launchBackend(), /LLM_TEMPERATURE/);
  assert.deepEqual(asked, [21_005], "a setting that is wrong is not tried twice");
});

/** The window's size and place with these monitors, the first one the main one. */
function windowOn(...workAreas) {
  const displays = workAreas.map((workArea) => ({ workArea }));
  const { normalizedWindowState } = shell(["normalizedWindowState", "monitorOf"], {
    MIN_WINDOW: { width: 900, height: 600 },
    TITLE_BAR_HEIGHT: 36,
    screen: { getPrimaryDisplay: () => displays[0], getAllDisplays: () => displays },
  });
  // Through JSON: objects made inside the VM have another realm's prototype.
  return (saved) => JSON.parse(JSON.stringify(normalizedWindowState(saved)));
}

test("without a saved size the window fits the screen it opens on", () => {
  const normalizedWindowState = windowOn({ x: 0, y: 0, width: 1366, height: 728 });
  const fresh = normalizedWindowState({});
  assert.equal(fresh.width, 1366);
  assert.equal(fresh.height, 728);
  // On a monitor that has since been unplugged: the size is kept, not the place.
  const away = normalizedWindowState({ width: 1000, height: 700, x: 3000, y: 50 });
  assert.equal(away.width, 1000);
  assert.equal(away.x, undefined);
});

test("a window on a larger second monitor comes back at its own size", () => {
  const main = { x: 0, y: 0, width: 1536, height: 816 };
  const second = { x: 1536, y: 0, width: 2560, height: 1392 };
  const saved = { x: 1700, y: 40, width: 2200, height: 1300 };
  const { minWidth, minHeight, maximized, ...back } = windowOn(main, second)(saved);
  assert.deepEqual(back, saved);
  assert.deepEqual([minWidth, minHeight, maximized], [900, 600, false]);
  // Unplugged since: the main screen, as large as that one allows.
  const moved = windowOn(main)(saved);
  assert.deepEqual([moved.width, moved.height, moved.x], [1536, 816, undefined]);
});

test("a window whose title bar no screen shows any more is not put back there", () => {
  const main = { x: 0, y: 0, width: 1920, height: 1040 };
  // It was on a monitor above: its lower edge alone would still reach the main one.
  assert.equal(windowOn(main)({ x: 200, y: -800, width: 1200, height: 900 }).y, undefined);
  // Hanging off an edge is the user's own choice, as long as it can be moved back.
  assert.equal(windowOn(main)({ x: -300, y: 900, width: 1200, height: 900 }).y, 900);
  assert.equal(windowOn(main)({ x: 1900, y: 100, width: 1200, height: 900 }).x, undefined);
});

test("with high scaling the window is no taller than the screen, at its smallest too", () => {
  // 1920x1080 at 175 %.
  const small = windowOn({ x: 0, y: 0, width: 1097, height: 577 })({});
  assert.deepEqual(
    [small.width, small.height, small.minWidth, small.minHeight],
    [1097, 577, 900, 577],
  );
});

/** applyDesktopPreferences with a Windows that remembers its login entries. */
function loginItems({ isPackaged = true, env = {}, execPath = "C:/Flow/Flow.exe" } = {}) {
  const calls = [];
  let items = [];
  const keys = [];
  const { applyDesktopPreferences } = shell(
    ["applyDesktopPreferences", "desktopPreferencesFrom", "startsAtLogin"],
    {
      desktopPreferences: {},
      desktopPreferencesFile: "unused",
      fs: { writeFileSync: () => undefined, renameSync: () => undefined },
      isPackaged,
      LOGIN_ITEM_NAME: "electron.app.Flow",
      stopKeyFrom,
      activity: { setStopKey: (key) => keys.push(key) > 0 },
      process: { platform: "win32", env, execPath },
      app: {
        setLoginItemSettings: (value) => {
          calls.push({ ...value });
          items = value.openAtLogin ? [{ name: value.name, line: value.path }] : [];
        },
        // As Electron does it: an unquoted line is cut at its spaces, and found
        // only when it is asked for unquoted too.
        getLoginItemSettings: ({ path: asked }) => {
          const cut = (line) => (line.startsWith('"') ? [line.slice(1, -1)] : line.split(" "));
          return {
            launchItems: items
              .map(({ name, line }) => ({ name, path: cut(line)[0], args: cut(line).slice(1) }))
              .filter((item) => item.path === cut(asked)[0]),
          };
        },
      },
    },
  );
  return { applyDesktopPreferences, calls, keys, forget: () => (items = []) };
}

test("what the user disabled in Task Manager stays disabled", () => {
  for (const execPath of ["C:/Flow/Flow.exe", "C:/Users/A B/Programs/Flow/Flow.exe"]) {
    const { applyDesktopPreferences, calls, forget } = loginItems({ execPath });
    applyDesktopPreferences({ launch_on_startup: true });
    applyDesktopPreferences({ launch_on_startup: true });
    // Setting it again would switch the entry back on (Electron's `enabled`).
    assert.equal(calls.length, 1, execPath);
    // Gone altogether is another matter: the setting still says to start.
    forget();
    applyDesktopPreferences({ launch_on_startup: true });
    assert.equal(calls.length, 2);
    // Turned off and on again in Flow: the user means it.
    applyDesktopPreferences({ launch_on_startup: false });
    applyDesktopPreferences({ launch_on_startup: true });
    assert.deepEqual(
      calls.map((call) => call.openAtLogin),
      [true, true, false, true],
    );
  }
});

test("the stop key from Settings reaches the shell, and only a valid one", () => {
  const { applyDesktopPreferences, keys } = loginItems();
  const applied = applyDesktopPreferences({ stop_key: "Control+Alt+K" });
  assert.equal(applied.stop_key, "Control+Alt+K");
  assert.equal(applied.stop_key_works, true);
  assert.equal(applyDesktopPreferences({ stop_key: "F1" }).stop_key, "Control+Alt+Shift+S");
  assert.deepEqual(keys, ["Control+Alt+K", "Control+Alt+Shift+S"]);
  // The one that registers is the controller's, not a fixed one.
  assert.match(source, /globalShortcut\.register\(key, /);
  assert.match(source, /desktopPreferences\.stop_key,\n\);/);
});

test("the user is told of a stop key that does not work, whatever Windows allows", () => {
  const shown = [];
  const context = shell(["tellStopKeyRefused"], {
    keyLabel,
    notify: (value) => shown.push(value) > 0,
    dialog: { showMessageBox: async (...args) => shown.push(args.at(-1)) },
    win: null,
  });
  context.tellStopKeyRefused("Control+Super+K");
  assert.match(shown[0].body, /Ctrl\+Win\+K[\s\S]*Settings → Keyboard shortcuts/);
  // No notifications on this computer: a message instead of nothing.
  context.notify = () => false;
  context.tellStopKeyRefused("Control+Super+K");
  assert.equal(shown.length, 2);
  assert.match(shown[1].message, /stop key does not work/);
});

test("launch at startup is registered only by the installed app", () => {
  const registered = [];
  const run = (isPackaged, env) => {
    const { applyDesktopPreferences, calls } = loginItems({ isPackaged, env });
    applyDesktopPreferences({ launch_on_startup: true });
    registered.push(...calls);
  };
  run(false, {});
  run(true, { FLOW_SMOKE_USER_DATA: "temp" });
  assert.deepEqual(registered, []);
  run(true, {});
  run(true, { PORTABLE_EXECUTABLE_FILE: "D:/Flow-portable.exe" });
  assert.deepEqual(
    registered.map((item) => item.path),
    ["C:/Flow/Flow.exe", "D:/Flow-portable.exe"],
  );
  assert.ok(registered.every((item) => item.name === "electron.app.Flow" && item.openAtLogin));
});

test("a Flow opened while the last one is closing starts once it has gone", () => {
  const start = source.indexOf('app.on("second-instance"');
  let handler;
  const relaunched = [];
  const context = {
    app: {
      on: (_name, callback) => (handler = callback),
      relaunch: (options) => relaunched.push(options),
    },
    process: { env: {} },
    applicationQuitting: true,
    relaunching: false,
    win: null,
    bringForward: () => assert.fail("there is no window to show"),
  };
  runInNewContext(source.slice(start), context);
  handler();
  handler();
  assert.equal(relaunched.length, 1);
});

test("the indicator's hidden window does not keep a closed Flow running", () => {
  const start = source.indexOf('win.on("closed"');
  const body = source.slice(start, source.indexOf("});", start));
  assert.match(body, /if \(indicator\) indicator\.destroy\(\);/);
});
