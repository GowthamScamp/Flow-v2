/**
 * Headless boot verification.
 *
 * Launches the real Electron app, watches its log for the backend to come up and
 * the window to load, then kills it. This is what turns "it built" into "it
 * runs" — a packaged app can build perfectly and still die on a missing hidden
 * import or a bad resource path.
 *
 *   node scripts/boot-check.mjs            # from the checkout
 *   node scripts/boot-check.mjs --packaged # the built platform-unpacked app
 *   node scripts/boot-check.mjs --target /path/to/open-friday # installed artifact
 *
 * Prefer the `smoke:packaged` / `smoke:portable` npm scripts over passing flags
 * through `npm run boot-check -- …`: `--` forwarding is shell-dependent, and a
 * dropped flag silently downgrades the run to the dev launcher.
 */

import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const projectDir = path.resolve(here, "..");
const packaged = process.argv.includes("--packaged");
const portable = process.argv.includes("--portable");
const targetIndex = process.argv.indexOf("--target");
const explicitTarget = targetIndex >= 0 ? process.argv[targetIndex + 1] : null;

if (targetIndex >= 0 && (!explicitTarget || explicitTarget.startsWith("--"))) {
  console.error("[boot-check] --target requires an executable path");
  process.exit(2);
}

const TIMEOUT_MS = 90_000;
const GRACEFUL_SHUTDOWN_MS = 5_000;
const FORCE_KILL_WAIT_MS = 1_000;

function resolveTarget() {
  if (explicitTarget) {
    const executable = path.resolve(explicitTarget);
    if (!existsSync(executable)) {
      console.error(`[boot-check] target app not found: ${executable}`);
      process.exit(1);
    }
    return { command: executable, args: [] };
  }
  if (portable) {
    const executable = path.join(
      projectDir,
      "release",
      `open Friday-${process.env.npm_package_version ?? "2.1.3"}-portable.exe`,
    );
    if (!existsSync(executable)) {
      console.error(
        `[boot-check] portable app not found: ${executable}\nRun "npm run dist:win" first.`,
      );
      process.exit(1);
    }
    return { command: executable, args: [] };
  }
  if (!packaged) {
    return { command: process.env.npm_node_execpath ?? "node", args: [path.join(here, "dev.mjs")] };
  }
  const unpackedDirectory = process.platform === "win32" ? "win-unpacked" : "linux-unpacked";
  const executableName = process.platform === "win32" ? "open Friday.exe" : "open-friday";
  const executable = path.join(projectDir, "release", unpackedDirectory, executableName);
  if (!existsSync(executable)) {
    console.error(`[boot-check] packaged app not found: ${executable}\nRun "npm run dist" first.`);
    process.exit(1);
  }
  return { command: executable, args: [] };
}

const { command, args } = resolveTarget();
const env = { ...process.env };
delete env.ELECTRON_RUN_AS_NODE; // see dev.mjs
// A smoke run must not contend with an installed open Friday instance for the
// single-instance lock or Chromium caches.
const smokeUserData = mkdtempSync(path.join(os.tmpdir(), "open-friday-smoke-"));
env.OPEN_FRIDAY_SMOKE_USER_DATA = smokeUserData;

const targetLabel = explicitTarget
  ? "release artifact"
  : portable
    ? "portable"
    : packaged
      ? "packaged"
      : "dev";
console.log(`[boot-check] launching ${targetLabel} app…`);
const child = spawn(command, args, {
  cwd: projectDir,
  env,
  // Put the smoke target in its own POSIX process group. This makes the
  // emergency cleanup safe: signalling -pid cannot hit the CI shell running
  // this verifier. The backend deliberately starts a second process group, so
  // descendants are tracked separately below as well.
  detached: process.platform !== "win32",
  stdio: ["ignore", "pipe", "pipe"],
});

const seen = { spawned: false, origin: false, healthy: false, transport: false, renderer: false };
let output = "";
let portableLogOffset = 0;
let portableLogPoll = null;
let finishing = false;
let resultTimeout = null;
const trackedPosixDescendants = new Set();

function posixDescendantPids(rootPid) {
  if (process.platform === "win32" || !Number.isInteger(rootPid) || rootPid <= 1) return [];
  let listing;
  try {
    listing = spawnSync("ps", ["-eo", "pid=,ppid="], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
      timeout: FORCE_KILL_WAIT_MS,
      maxBuffer: 4 * 1024 * 1024,
    });
  } catch {
    return [];
  }
  if (listing.error || listing.status !== 0 || typeof listing.stdout !== "string") return [];

  const children = new Map();
  for (const line of listing.stdout.split(/\r?\n/)) {
    const match = /^\s*(\d+)\s+(\d+)\s*$/.exec(line);
    if (!match) continue;
    const pid = Number(match[1]);
    const parentPid = Number(match[2]);
    if (!Number.isSafeInteger(pid) || pid <= 1 || !Number.isSafeInteger(parentPid)) continue;
    const siblings = children.get(parentPid) || [];
    siblings.push(pid);
    children.set(parentPid, siblings);
  }

  // Leaves first, so a child cannot be reparented before we record it.
  const descendants = [];
  const visited = new Set([rootPid]);
  const visit = (parentPid) => {
    for (const pid of children.get(parentPid) || []) {
      if (visited.has(pid)) continue;
      visited.add(pid);
      visit(pid);
      descendants.push(pid);
    }
  };
  visit(rootPid);
  return descendants;
}

function trackPosixDescendants() {
  if (!child.pid) return;
  for (const pid of posixDescendantPids(child.pid)) trackedPosixDescendants.add(pid);
}

const posixProcessPoll =
  process.platform === "win32" ? null : setInterval(trackPosixDescendants, 250);

function waitForChildExit(timeoutMs) {
  if (child.exitCode !== null || child.signalCode !== null) return Promise.resolve();
  return new Promise((resolve) => {
    const timer = setTimeout(done, timeoutMs);
    function done() {
      clearTimeout(timer);
      child.off("exit", done);
      resolve();
    }
    child.once("exit", done);
  });
}

async function stopSmokeTarget() {
  if (process.platform === "win32") {
    if (child.pid) {
      spawnSync("taskkill", ["/pid", String(child.pid), "/t", "/f"], {
        windowsHide: true,
        stdio: "ignore",
        timeout: GRACEFUL_SHUTDOWN_MS,
      });
      await waitForChildExit(GRACEFUL_SHUTDOWN_MS);
      // taskkill can return before Chromium releases its profile handles. Give
      // Windows a short, bounded grace period so repeated smoke runs do not
      // accumulate otherwise-unreferenced temporary profiles.
      await new Promise((resolve) => setTimeout(resolve, 500));
    }
    return;
  }

  trackPosixDescendants();
  try {
    child.kill("SIGTERM");
  } catch {
    /* already gone */
  }
  await waitForChildExit(GRACEFUL_SHUTDOWN_MS);
  trackPosixDescendants();
  if (posixProcessPoll) clearInterval(posixProcessPoll);

  // The Electron process group contains its Chromium helpers. The Python
  // backend owns another group, but remains in trackedPosixDescendants even if
  // Electron exits and the OS reparents it during shutdown.
  if (child.pid) {
    try {
      process.kill(-child.pid, "SIGKILL");
    } catch {
      /* the application process group is already gone */
    }
  }
  for (const pid of trackedPosixDescendants) {
    try {
      process.kill(pid, "SIGKILL");
    } catch {
      /* exited after the process snapshot */
    }
  }
  await new Promise((resolve) => setTimeout(resolve, FORCE_KILL_WAIT_MS));
}

async function finish(ok, reason) {
  if (finishing) return;
  finishing = true;
  if (portableLogPoll) clearInterval(portableLogPoll);
  if (resultTimeout) clearTimeout(resultTimeout);
  try {
    await stopSmokeTarget();
  } catch {
    /* already gone */
  }
  if (posixProcessPoll) clearInterval(posixProcessPoll);
  try {
    rmSync(smokeUserData, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  } catch (error) {
    // Cleanup should not hide the actual smoke result, but make a leak visible
    // instead of silently accumulating a new profile on every CI run.
    console.warn(`[boot-check] could not remove temporary profile: ${error.message}`);
  }
  if (ok) {
    // Name the target in the verdict. `npm run boot-check -- --packaged` loses
    // the flag under some shells and silently falls back to the dev launcher, so
    // an unqualified PASS could be mistaken for evidence about a shipped binary.
    console.log(
      `[boot-check] PASS (${targetLabel}) — backend, authenticated transport, and renderer are ready.`,
    );
    process.exit(0);
  }
  console.error(`[boot-check] FAIL (${targetLabel}) — ${reason}`);
  console.error("--- output ---\n" + output.slice(-4000));
  process.exit(1);
}

function inspect(chunk) {
  const text = chunk.toString();
  output += text;
  process.stdout.write(text);

  if (text.includes("spawning backend")) seen.spawned = true;
  if (text.includes("backend origin")) seen.origin = true;
  if (text.includes("backend healthy")) seen.healthy = true;
  if (text.includes("authenticated transport healthy")) seen.transport = true;
  if (text.includes("renderer ready")) seen.renderer = true;
  if (text.includes("startup failed")) finish(false, "the app reported a startup failure");

  // Health is the meaningful gate: it means the server bound a port, loaded the
  // app, and answered a real request.
  if (seen.spawned && seen.origin && seen.healthy && seen.transport && seen.renderer) {
    setTimeout(() => finish(true), 500);
  }
}

child.stdout.on("data", inspect);
child.stderr.on("data", inspect);
child.on("error", (err) => finish(false, `could not launch: ${err.message}`));
child.on("exit", (code) => {
  if (!seen.healthy) finish(false, `app exited early (code ${code})`);
});

// electron-builder's portable launcher does not forward Electron stdout.
// Poll the app's own bounded startup log so portable and unpacked checks use
// the same readiness gates.
if (portable) {
  const portableLog = path.join(smokeUserData, "desktop.log");
  portableLogPoll = setInterval(() => {
    try {
      const content = readFileSync(portableLog, "utf8");
      if (content.length > portableLogOffset) {
        const next = content.slice(portableLogOffset);
        portableLogOffset = content.length;
        inspect(next);
      }
    } catch {
      // The portable archive may still be extracting.
    }
  }, 250);
}

resultTimeout = setTimeout(
  () => void finish(false, `timed out after ${TIMEOUT_MS / 1000}s`),
  TIMEOUT_MS,
);
