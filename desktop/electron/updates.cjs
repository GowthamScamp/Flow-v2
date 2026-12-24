"use strict";

/**
 * Optional update checks.
 *
 * Off unless a release feed is configured, so a default build never contacts
 * an update server. A feed comes from one of two places:
 *
 *  - a `publish` provider in the release's electron-builder config, which
 *    writes `app-update.yml` into the app's resources; or
 *  - `FLOW_UPDATE_URL`, an https URL of a generic update feed (the
 *    directory holding `latest.yml` and the installers), for a self-hosted
 *    channel or for testing one.
 *
 * electron-updater is loaded only when a feed exists. Updates download in the
 * background and install when the app quits; the user is told by a system
 * notification. Failures are logged, never shown as errors: being offline is
 * not a fault. An app left open looks again once a day until one is ready.
 */

const path = require("node:path");
const fs = require("node:fs");

const CHECK_EVERY_MS = 24 * 60 * 60 * 1000;

/**
 * The configured feed, or null.
 *
 * @param {{ env?: NodeJS.ProcessEnv, resourcesPath?: string, exists?: (file: string) => boolean }} options
 * @returns {{ kind: "file" } | { kind: "url", url: string } | null}
 */
function updateFeed({
  env = process.env,
  resourcesPath = process.resourcesPath,
  exists = fs.existsSync,
} = {}) {
  const override = (env.FLOW_UPDATE_URL || "").trim();
  if (override) {
    let parsed;
    try {
      parsed = new URL(override);
    } catch {
      throw new Error("FLOW_UPDATE_URL is not a valid URL");
    }
    if (parsed.protocol !== "https:") {
      throw new Error("FLOW_UPDATE_URL must use https");
    }
    return { kind: "url", url: parsed.toString() };
  }
  if (resourcesPath && exists(path.join(resourcesPath, "app-update.yml"))) {
    return { kind: "file" };
  }
  return null;
}

/**
 * Start background update checks when a feed is configured.
 *
 * @param {{ isPackaged: boolean, log: (...parts: string[]) => void, env?: NodeJS.ProcessEnv, feedOf?: typeof updateFeed, load?: () => import("electron-updater").AppUpdater }} options
 * @returns {boolean} whether checks were started
 */
function startUpdateChecks({
  isPackaged,
  log,
  env = process.env,
  feedOf = updateFeed,
  load = () => require("electron-updater").autoUpdater,
}) {
  if (!isPackaged) return false;
  if (env.PORTABLE_EXECUTABLE_FILE) {
    // An update runs Setup: the portable file would stay as it is, and Flow
    // would be installed on a computer where it was only meant to be run.
    log("updates: the portable version does not update itself");
    return false;
  }
  let feed;
  try {
    feed = feedOf();
  } catch (error) {
    log("update feed ignored:", error.message);
    return false;
  }
  if (!feed) {
    log("updates: no feed configured; update checks are off");
    return false;
  }
  const autoUpdater = load();
  autoUpdater.autoDownload = true;
  autoUpdater.autoInstallOnAppQuit = true;
  autoUpdater.logger = {
    info: (message) => log("updates:", String(message)),
    warn: (message) => log("updates warning:", String(message)),
    error: (message) => log("updates error:", String(message)),
    debug: () => undefined,
  };
  if (feed.kind === "url") {
    autoUpdater.setFeedURL({ provider: "generic", url: feed.url });
  }
  const check = () => {
    autoUpdater.checkForUpdatesAndNotify().catch((error) => {
      log("update check failed:", error instanceof Error ? error.message : String(error));
    });
  };
  const daily = setInterval(check, CHECK_EVERY_MS);
  daily.unref?.();
  // The user has been told, and it installs when Flow closes. Asking on would
  // tell them again every day.
  autoUpdater.on("update-downloaded", () => clearInterval(daily));
  check();
  return true;
}

module.exports = { updateFeed, startUpdateChecks };
