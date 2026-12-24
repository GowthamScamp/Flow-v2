/** Execute the real shell functions with process/socket doubles, without Electron. */
import assert from "node:assert/strict";
import crypto from "node:crypto";
import { EventEmitter } from "node:events";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { runInNewContext } from "node:vm";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { redactText, createRedactedLineWriter } = require("../electron/log-security.cjs");

const source = readFileSync(new URL("../electron/main.cjs", import.meta.url), "utf8");
function shellFunction(name, endMarker, globals) {
  const start =
    source.indexOf(`async function ${name}`) >= 0
      ? source.indexOf(`async function ${name}`)
      : source.indexOf(`function ${name}`);
  assert.ok(start >= 0);
  const end = source.indexOf(endMarker, start);
  assert.ok(end > start);
  return runInNewContext(`${source.slice(start, end)}\n${name}`, {
    setTimeout,
    clearTimeout,
    ...globals,
  });
}

function probe(upgradeAllowed) {
  const calls = [];
  class Socket {
    handlers = new Map();
    closed = false;
    constructor(_url, protocols) {
      assert.deepEqual(Array.from(protocols), ["flow.v2", "flow.auth.test-token"]);
      queueMicrotask(() => {
        if (upgradeAllowed) {
          this.emit("open");
          this.emit("message", {
            data: JSON.stringify({ type: "error", payload: { message: "No provider configured" } }),
          });
          this.close();
        } else this.emit("error");
      });
    }
    addEventListener(name, callback) {
      this.handlers.set(name, callback);
    }
    emit(name, event) {
      this.handlers.get(name)?.(event);
    }
    close() {
      if (this.closed) return;
      this.closed = true;
      this.emit("close");
    }
  }
  const verify = shellFunction("verifyAuthenticatedTransport", "\n/**", {
    WebSocket: Socket,
    authToken: "test-token",
    authenticatedRequest: async (_origin, route, options = {}) => {
      calls.push({ route, method: options.method ?? "GET" });
      return { id: "probe" };
    },
  });
  return { verify, calls };
}

test("a permitted authenticated upgrade does not require a configured model", async () => {
  const { verify, calls } = probe(true);
  await verify("http://127.0.0.1:8000");
  // No probe session: opening one built a model client before onboarding.
  assert.deepEqual(calls, [{ route: "/api/v1/bootstrap", method: "GET" }]);
});

test("an unauthorized upgrade fails without leaving anything behind", async () => {
  const { verify, calls } = probe(false);
  await assert.rejects(verify("http://127.0.0.1:8000"), /check failed/);
  assert.ok(calls.every((call) => !call.route.startsWith("/api/v1/sessions")));
});

/** startBackend with the given globals; `answer` plays the process it spawns. */
function backendStart(answer, globals = {}) {
  const child = new EventEmitter();
  child.stdout = new EventEmitter();
  child.stderr = new EventEmitter();
  return shellFunction("startBackend", "\nfunction waitForChildExit", {
    resolveBackend: () => ({ command: "python", args: [], cwd: "." }),
    dataFolder: () => "data",
    isPackaged: false,
    frontendDir: () => ".",
    process: { env: {}, platform: "win32" },
    crypto,
    path,
    backend: null,
    shuttingDown: false,
    authToken: "",
    logFile: path.resolve("desktop.log"),
    log: () => {},
    redactText,
    createRedactedLineWriter,
    nativeLogSecrets: () => [],
    stopBackend: async () => {},
    STARTUP_TIMEOUT_MS: 30_000,
    READY_PREFIX: "FLOW_READY",
    spawn: (_command, _args, options) => {
      queueMicrotask(() => answer(child, options));
      return child;
    },
    ...globals,
  });
}

test("startup configuration errors survive split stderr chunks", async () => {
  const start = backendStart((child) => {
    child.stderr.emit("data", Buffer.from("Invalid config"));
    child.stderr.emit("data", Buffer.from("uration: LLM_TEMPERATURE: use a finite value\n"));
    child.emit("exit", 2);
  });
  await assert.rejects(start(), /LLM_TEMPERATURE: use a finite value/);
});

test("only the installed app tells the backend to leave other programs' variables alone", async () => {
  const environmentOf = async (isPackaged) => {
    let env;
    const start = backendStart(
      (child, options) => {
        env = options.env;
        child.stdout.emit("data", Buffer.from('FLOW_READY {"port":21000,"host":"127.0.0.1"}\n'));
      },
      {
        isPackaged,
        process: { env: { LOG_LEVEL: "warn", FLOW_INSTALLED: "1" }, platform: "win32" },
      },
    );
    assert.equal(await start(), "http://127.0.0.1:21000");
    return env;
  };
  // The user's own commands still need LOG_LEVEL, so it is passed on either way.
  const installed = await environmentOf(true);
  assert.equal(installed.FLOW_INSTALLED, "1");
  assert.equal(installed.LOG_LEVEL, "warn");
  assert.equal((await environmentOf(false)).FLOW_INSTALLED, undefined);
});
