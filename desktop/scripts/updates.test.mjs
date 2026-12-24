import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const { updateFeed, startUpdateChecks } = require("../electron/updates.cjs");

const none = () => false;

test("no feed means no update checks", () => {
  assert.equal(updateFeed({ env: {}, resourcesPath: "/app/resources", exists: none }), null);
  const logged = [];
  // Unpackaged runs never check, whatever is configured.
  assert.equal(
    startUpdateChecks({ isPackaged: false, log: (...parts) => logged.push(parts) }),
    false,
  );
});

test("a release built with a publish provider uses its app-update.yml", () => {
  const feed = updateFeed({
    env: {},
    resourcesPath: "/app/resources",
    exists: (file) => file.endsWith("app-update.yml"),
  });
  assert.deepEqual(feed, { kind: "file" });
});

/** An updater that counts what it is asked, without a network. */
function fakeUpdater(answer = async () => null) {
  const heard = {};
  return {
    asked: 0,
    heard,
    on: (event, listener) => (heard[event] = listener),
    checkForUpdatesAndNotify() {
      this.asked += 1;
      return answer();
    },
  };
}

test("an app left open looks again once a day, until an update is ready", (t) => {
  t.mock.timers.enable({ apis: ["setInterval"] });
  const updater = fakeUpdater();
  const day = 24 * 60 * 60 * 1000;
  const started = startUpdateChecks({
    isPackaged: true,
    log: () => undefined,
    feedOf: () => ({ kind: "file" }),
    load: () => updater,
  });
  assert.equal(started, true);
  assert.equal(updater.asked, 1);
  t.mock.timers.tick(day - 1);
  assert.equal(updater.asked, 1);
  t.mock.timers.tick(1);
  assert.equal(updater.asked, 2);
  t.mock.timers.tick(day);
  assert.equal(updater.asked, 3);
  // Told once, it installs when Flow closes: no daily reminder.
  updater.heard["update-downloaded"]({ version: "9.9.9" });
  t.mock.timers.tick(5 * day);
  assert.equal(updater.asked, 3);
});

test("a check that fails is logged, and the next day's still runs", async (t) => {
  t.mock.timers.enable({ apis: ["setInterval"] });
  const logged = [];
  const updater = fakeUpdater(async () => {
    throw new Error("offline");
  });
  startUpdateChecks({
    isPackaged: true,
    log: (...parts) => logged.push(parts.join(" ")),
    feedOf: () => ({ kind: "file" }),
    load: () => updater,
  });
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(logged, ["update check failed: offline"]);
  t.mock.timers.tick(24 * 60 * 60 * 1000);
  assert.equal(updater.asked, 2);
});

test("with update checks off nothing is ever asked", (t) => {
  t.mock.timers.enable({ apis: ["setInterval"] });
  const load = () => assert.fail("the updater was loaded");
  assert.equal(
    startUpdateChecks({ isPackaged: true, log: () => undefined, feedOf: () => null, load }),
    false,
  );
  t.mock.timers.tick(7 * 24 * 60 * 60 * 1000);
});

test("the portable version never loads the updater, which would run Setup", () => {
  const logged = [];
  assert.equal(
    startUpdateChecks({
      isPackaged: true,
      env: { PORTABLE_EXECUTABLE_FILE: "D:/Flow-portable.exe" },
      log: (...parts) => logged.push(parts.join(" ")),
      feedOf: () => ({ kind: "file" }),
      load: () => assert.fail("the updater was loaded"),
    }),
    false,
  );
  assert.match(logged[0], /portable/);
});

test("an explicit feed must be https", () => {
  assert.deepEqual(
    updateFeed({
      env: { FLOW_UPDATE_URL: "https://updates.example.org/win/" },
      exists: none,
    }),
    { kind: "url", url: "https://updates.example.org/win/" },
  );
  assert.throws(
    () => updateFeed({ env: { FLOW_UPDATE_URL: "http://updates.example.org/" }, exists: none }),
    /must use https/,
  );
  assert.throws(
    () => updateFeed({ env: { FLOW_UPDATE_URL: "not a url" }, exists: none }),
    /not a valid URL/,
  );
});
