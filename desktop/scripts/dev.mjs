/**
 * Launch the desktop app from a checkout (no packaging step).
 *
 * Exists solely because of the ELECTRON_RUN_AS_NODE gotcha below — otherwise
 * this would just be `electron .`.
 */

import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import electron from "electron";

const here = path.dirname(fileURLToPath(import.meta.url));
const projectDir = path.resolve(here, "..");

const env = { ...process.env };
// CRITICAL: this variable is set in this environment, and it makes the electron
// binary run as plain Node — `require("electron")` then returns a path string
// instead of the API, and startup dies on `app.isPackaged` of undefined.
delete env.ELECTRON_RUN_AS_NODE;

const child = spawn(electron, [projectDir], { stdio: "inherit", env });
child.on("exit", (code) => process.exit(code ?? 0));
