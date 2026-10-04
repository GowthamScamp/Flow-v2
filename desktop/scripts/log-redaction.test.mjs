import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const require = createRequire(import.meta.url);
const { redactText, createRedactedLineWriter } = require("../electron/log-security.cjs");
const key = "sk-or-" + "redaction-fixture-123456789";

test("the actual native log function protects both its file and stdout", () => {
  const source = readFileSync(new URL("../electron/main.cjs", import.meta.url), "utf8");
  const start = source.indexOf("function log(...parts)");
  const end = source.indexOf("/** The default dark ground", start);
  const file = [];
  const stdout = [];
  const secret = "opaque-native-fixture-123456789";
  const log = runInNewContext(`${source.slice(start, end)}\nlog`, {
    redactText,
    authToken: secret,
    DESKTOP_LOG_ENTRY_MAX_CHARS: 65_536,
    DESKTOP_LOG_MAX_BYTES: 5_242_880,
    logFile: "desktop.log",
    fs: { statSync: () => ({ size: 0 }), appendFileSync: (_path, line) => file.push(line) },
    process: { env: {}, stdout: { write: (line) => stdout.push(line) } },
    Buffer,
  });
  log("provider error", key, secret);
  assert.ok(!file.join("").includes(key));
  assert.ok(!file.join("").includes(secret));
  assert.deepEqual(stdout, file);
});

test("native logs redact provider keys, headers, JSON and known launch credentials", () => {
  const secret = "opaque-launch-fixture-928173645";
  const value = redactText(
    `${key} Bearer ${secret} Authorization: Basic dXNlcjpwYXNz\n` +
      '{"api_key": "private-json-value"}\nCookie: session=private-cookie',
    [secret],
  );
  for (const token of [key, secret, "dXNlcjpwYXNz", "private-json-value", "private-cookie"])
    assert.ok(!value.includes(token), token);
  assert.ok(value.includes("[REDACTED]"));
});

test("backend stderr split at every key position remains redacted", () => {
  for (let split = 1; split < key.length; split += 1) {
    const lines = [];
    const writer = createRedactedLineWriter((line) => lines.push(line));
    writer.write(Buffer.from(`failed ${key.slice(0, split)}`));
    assert.equal(lines.length, 0);
    writer.write(Buffer.from(`${key.slice(split)}\nnext line`));
    writer.end();
    assert.ok(!lines.join("\n").includes(key));
    assert.deepEqual(lines, ["failed [REDACTED]", "next line"]);
  }
});

test("oversized lines cannot bypass redaction at the buffer boundary", () => {
  const lines = [];
  const writer = createRedactedLineWriter((line) => lines.push(line), { maxChars: 32 });
  writer.write(Buffer.from("x".repeat(30) + key.slice(0, 5)));
  writer.write(Buffer.from(key.slice(5) + "\nsafe line\n"));
  writer.end();
  assert.deepEqual(lines, ["[discarded oversized backend log line]", "safe line"]);
});

test("split UTF-8 and an unterminated final stderr line are preserved safely", () => {
  const lines = [];
  const writer = createRedactedLineWriter((line) => lines.push(line));
  const bytes = Buffer.from("模型 " + key);
  writer.write(bytes.subarray(0, 1));
  writer.write(bytes.subarray(1));
  writer.end();
  assert.deepEqual(lines, ["模型 [REDACTED]"]);
});
