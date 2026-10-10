/**
 * Build the standalone backend binary with PyInstaller.
 *
 * Run from the desktop workspace so `npm run dist` is a single command; the spec
 * file itself (backend/open-friday-server.spec) owns what goes in and what stays
 * out.
 */

import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const backendDir = path.resolve(here, "..", "..", "backend");

const isWindows = process.platform === "win32";
const releasePython = path.join(
  backendDir,
  ".release-venv",
  isWindows ? "Scripts" : "bin",
  isWindows ? "python.exe" : "python",
);
if (!existsSync(releasePython)) {
  console.error(
    `[build-backend] verified release environment missing: ${releasePython}\n` +
      `[build-backend] run "npm run prepare:backend" from desktop first.`,
  );
  process.exit(1);
}

console.log("[build-backend] freezing the backend with PyInstaller…");
const preflight = spawnSync(
  releasePython,
  [
    "-c",
    [
      "import os",
      "import fastapi, fastembed, httpx, pydantic, pypdf, qdrant_client, reportlab, uvicorn",
      "from app.settings import build_secret_store",
      "store = build_secret_store(service_name='OPEN_FRIDAY_BUILD_PREFLIGHT')",
      "assert os.name != 'nt' or store.durable, 'Windows Credential Manager is unavailable'",
    ].join("; "),
  ],
  { cwd: backendDir, stdio: "inherit" },
);

if (preflight.status !== 0) {
  console.error(
    "[build-backend] dependency/credential preflight failed; install the backend project before packaging.",
  );
  process.exit(preflight.status ?? 1);
}

const result = spawnSync(
  releasePython,
  [
    "-m",
    "PyInstaller",
    "open-friday-server.spec",
    "--clean",
    "--noconfirm",
    "--distpath",
    "dist-server",
    "--workpath",
    "build-server",
  ],
  { cwd: backendDir, stdio: "inherit" },
);

if (result.status !== 0) {
  console.error("[build-backend] PyInstaller failed.");
  process.exit(result.status ?? 1);
}

const binaryName = isWindows ? "open-friday-server.exe" : "open-friday-server";
const out = path.join(backendDir, "dist-server", "open-friday-server", binaryName);
if (!existsSync(out)) {
  console.error(`[build-backend] expected binary missing: ${out}`);
  process.exit(1);
}

// Package data, grammars loaded by name and native extensions fail only when
// first used; exercise them in the frozen binary now rather than on a user's
// machine.
const selfCheck = spawnSync(out, ["--self-check"], { cwd: backendDir, stdio: "inherit" });
if (selfCheck.status !== 0) {
  console.error("[build-backend] the frozen backend failed its self-check.");
  process.exit(selfCheck.status ?? 1);
}

console.log(`[build-backend] ok -> ${out}`);
