/** What the shell does when something goes wrong, on its real functions. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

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

test("without a saved size the window fits the screen it opens on", () => {
  const { normalizedWindowState } = shell(["normalizedWindowState"], {
    screen: {
      getPrimaryDisplay: () => ({ workArea: { x: 0, y: 0, width: 1366, height: 728 } }),
      getAllDisplays: () => [{ workArea: { x: 0, y: 0, width: 1366, height: 728 } }],
    },
  });
  const fresh = normalizedWindowState({});
  assert.equal(fresh.width, 1366);
  assert.equal(fresh.height, 728);
  // On a monitor that has since been unplugged: the size is kept, not the place.
  const away = normalizedWindowState({ width: 1000, height: 700, x: 3000, y: 50 });
  assert.equal(away.width, 1000);
  assert.equal(away.x, undefined);
});

test("launch at startup is registered only by the installed app", () => {
  const registered = [];
  const run = (isPackaged, env) => {
    const { applyDesktopPreferences } = shell(["applyDesktopPreferences"], {
      desktopPreferences: {},
      desktopPreferencesFile: "unused",
      fs: { writeFileSync: () => undefined, renameSync: () => undefined },
      isPackaged,
      LOGIN_ITEM_NAME: "electron.app.Flow",
      process: { platform: "win32", env, execPath: "C:/Flow/Flow.exe" },
      app: { setLoginItemSettings: (value) => registered.push({ ...value }) },
    });
    applyDesktopPreferences({ launch_on_startup: true });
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
