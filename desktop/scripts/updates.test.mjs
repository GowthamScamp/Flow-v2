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

test("an explicit feed must be https", () => {
  assert.deepEqual(
    updateFeed({
      env: { OPEN_FRIDAY_UPDATE_URL: "https://updates.example.org/win/" },
      exists: none,
    }),
    { kind: "url", url: "https://updates.example.org/win/" },
  );
  assert.throws(
    () =>
      updateFeed({ env: { OPEN_FRIDAY_UPDATE_URL: "http://updates.example.org/" }, exists: none }),
    /must use https/,
  );
  assert.throws(
    () => updateFeed({ env: { OPEN_FRIDAY_UPDATE_URL: "not a url" }, exists: none }),
    /not a valid URL/,
  );
});
