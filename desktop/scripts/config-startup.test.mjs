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

test("startup configuration errors survive split stderr chunks", async () => {
  const child = new EventEmitter();
  child.stdout = new EventEmitter();
  child.stderr = new EventEmitter();
  const start = shellFunction("startBackend", "\nfunction waitForChildExit", {
    resolveBackend: () => ({ command: "python", args: [], cwd: "." }),
    app: { getPath: () => "." },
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
    spawn: () => {
      queueMicrotask(() => {
        child.stderr.emit("data", Buffer.from("Invalid config"));
        child.stderr.emit("data", Buffer.from("uration: LLM_TEMPERATURE: use a finite value\n"));
        child.emit("exit", 2);
      });
      return child;
    },
  });
  await assert.rejects(start(), /LLM_TEMPERATURE: use a finite value/);
});
