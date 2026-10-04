import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import { runInNewContext } from "node:vm";

const require = createRequire(import.meta.url);
const { downloadDiagnostics, saveDiagnostics, MAX_BYTES } = require("../electron/diagnostics.cjs");

test("diagnostics only downloads the authenticated fixed loopback endpoint", async () => {
  const calls = [];
  const fetchBundle = async (url, options) => {
    calls.push({ url: String(url), options });
    return new Response(Buffer.from([0x50, 0x4b, 0x03, 0x04]), {
      headers: { "content-type": "application/zip" },
    });
  };
  await downloadDiagnostics("http://127.0.0.1:12345", "test-token", fetchBundle);
  assert.equal(calls[0].url, "http://127.0.0.1:12345/api/v1/diagnostics/export");
  assert.equal(calls[0].options.headers.Authorization, "Bearer test-token");
  assert.equal(calls[0].options.redirect, "error");
  for (const origin of [
    "https://example.com",
    "http://127.0.0.1:12345/other",
    "http://private@127.0.0.1:12345",
  ]) {
    await assert.rejects(downloadDiagnostics(origin, "test-token", fetchBundle));
  }
  assert.equal(calls.length, 1);
});

test("diagnostics rejects oversized and non-archive responses", async () => {
  const oversized = () =>
    Promise.resolve(
      new Response("too large", {
        headers: { "content-type": "application/zip", "content-length": String(MAX_BYTES + 1) },
      }),
    );
  await assert.rejects(downloadDiagnostics("http://127.0.0.1:12345", "test", oversized), /limit/);
  const invalid = () =>
    Promise.resolve(
      new Response("not a zip", {
        headers: { "content-type": "application/zip" },
      }),
    );
  await assert.rejects(downloadDiagnostics("http://127.0.0.1:12345", "test", invalid), /invalid/);
});

test("cancelling the native dialog neither downloads nor writes", async () => {
  const result = await saveDiagnostics({
    origin: "unused",
    token: "unused",
    window: null,
    dialog: { showSaveDialog: async () => ({ canceled: true }) },
    log: () => {},
  });
  assert.deepEqual(result, { saved: false });
});

test("diagnostics stops a streamed response that exceeds the limit", async () => {
  let cancelled = false;
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(new Uint8Array(MAX_BYTES + 1));
    },
    cancel() {
      cancelled = true;
    },
  });
  const fetchBundle = async () =>
    new Response(body, { headers: { "content-type": "application/zip" } });
  await assert.rejects(downloadDiagnostics("http://127.0.0.1:12345", "test", fetchBundle), /limit/);
  assert.equal(cancelled, true);
});

test("the actual diagnostics IPC handler rejects untrusted renderers", async () => {
  const source = readFileSync(new URL("../electron/main.cjs", import.meta.url), "utf8");
  const start = source.indexOf('ipcMain.handle("open-friday:export-diagnostics"');
  const end = source.indexOf('ipcMain.handle("open-friday:apply-desktop-settings"', start);
  let handler;
  let downloads = 0;
  runInNewContext(source.slice(start, end), {
    ipcMain: {
      handle: (_name, callback) => {
        handler = callback;
      },
    },
    trustedRenderer: (event) => event.trusted === true,
    saveDiagnostics: async () => {
      downloads += 1;
      return { saved: true };
    },
    backendOrigin: "http://127.0.0.1:12345",
    authToken: "test",
    win: {},
    dialog: {},
    log: () => {},
  });
  await assert.rejects(handler({ trusted: false }), /untrusted/);
  assert.equal(downloads, 0);
  assert.equal((await handler({ trusted: true })).saved, true);
  assert.equal(downloads, 1);
});
