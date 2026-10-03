import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { ensureFrontend } from "./ensure-frontend.mjs";

function fixture(t) {
  const root = mkdtempSync(path.join(os.tmpdir(), "Friday setup with spaces "));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  return root;
}

test("builds a missing renderer at a path with spaces before launching", (t) => {
  const root = fixture(t);
  const calls = [];
  ensureFrontend(root, (directory) => {
    calls.push(directory);
    mkdirSync(path.join(root, "dist"));
    writeFileSync(path.join(root, "dist", "index.html"), "<!doctype html>");
  });
  assert.deepEqual(calls, [root]);
});

test("leaves an existing renderer alone", (t) => {
  const root = fixture(t);
  mkdirSync(path.join(root, "dist"));
  writeFileSync(path.join(root, "dist", "index.html"), "<!doctype html>");
  ensureFrontend(root, () => assert.fail("an existing build should not rebuild"));
});

test("fails clearly when the build fails or produces no entrypoint", (t) => {
  const root = fixture(t);
  assert.throws(
    () =>
      ensureFrontend(root, () => {
        throw new Error("compiler failed");
      }),
    /compiler failed/,
  );
  assert.throws(() => ensureFrontend(root, () => {}), /dist.*index.html/);
});
