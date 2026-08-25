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
import { existsSync, mkdtempSync, readFileSync } from "node:fs";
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
      `open Friday-${process.env.npm_package_version ?? "2.0.0"}-portable.exe`
    );
    if (!existsSync(executable)) {
      console.error(`[boot-check] portable app not found: ${executable}\nRun "npm run dist:win" first.`);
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
// A smoke run must not contend with an installed open Friday/CODE_CHAT instance for
// the single-instance lock or Chromium caches.
const smokeUserData = mkdtempSync(path.join(os.tmpdir(), "open-friday-smoke-"));
env.OPEN_FRIDAY_SMOKE_USER_DATA = smokeUserData;

const targetLabel = explicitTarget ? "release artifact" : portable ? "portable" : packaged ? "packaged" : "dev";
console.log(`[boot-check] launching ${targetLabel} app…`);
const child = spawn(command, args, { cwd: projectDir, env, stdio: ["ignore", "pipe", "pipe"] });

const seen = { spawned: false, origin: false, healthy: false, transport: false, renderer: false };
let output = "";
let portableLogOffset = 0;
let portableLogPoll = null;

function finish(ok, reason) {
  if (portableLogPoll) clearInterval(portableLogPoll);
  try {
    if (process.platform === "win32" && child.pid) {
      spawnSync("taskkill", ["/pid", String(child.pid), "/t", "/f"], {
        windowsHide: true,
        stdio: "ignore",
      });
    } else {
      child.kill();
    }
  } catch {
    /* already gone */
  }
  if (ok) {
    // Name the target in the verdict. `npm run boot-check -- --packaged` loses
    // the flag under some shells and silently falls back to the dev launcher, so
    // an unqualified PASS could be mistaken for evidence about a shipped binary.
    console.log(
      `[boot-check] PASS (${targetLabel}) — backend, authenticated transport, and renderer are ready.`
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

setTimeout(() => finish(false, `timed out after ${TIMEOUT_MS / 1000}s`), TIMEOUT_MS);
