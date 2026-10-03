/**
 * Launch the desktop app from a checkout (no packaging step).
 *
 * Build a missing renderer first and clear ELECTRON_RUN_AS_NODE for Electron.
 */

import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import electron from "electron";
import { ensureFrontend } from "./ensure-frontend.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const projectDir = path.resolve(here, "..");

try {
  ensureFrontend(path.resolve(projectDir, "..", "frontend"));
} catch (error) {
  console.error(`[dev] ${error instanceof Error ? error.message : String(error)}`);
  process.exit(1);
}

const env = { ...process.env };
// CRITICAL: this variable is set in this environment, and it makes the electron
// binary run as plain Node — `require("electron")` then returns a path string
// instead of the API, and startup dies on `app.isPackaged` of undefined.
delete env.ELECTRON_RUN_AS_NODE;

const child = spawn(electron, [projectDir], { stdio: "inherit", env });
child.on("error", (error) => {
  console.error(`[dev] Unable to launch Electron: ${error.message}`);
  process.exit(1);
});
child.on("exit", (code) => process.exit(code ?? 0));
