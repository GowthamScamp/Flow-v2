/**
 * The main-flow specs against a development build of the frontend.
 *
 * Production React drops its warnings (missing keys, state updates during
 * render, effects that misbehave under StrictMode's double mount), so a clean
 * console in the production suite says nothing about them. This builds the
 * app with NODE_ENV=development into frontend/dist-dev and serves that instead.
 * Extra arguments go to Playwright.
 */
import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const e2e = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const frontend = path.resolve(e2e, "..", "frontend");
const outDir = path.join(frontend, "dist-dev");
const SPECS = [
  "specs/console-clean.spec.ts",
  "specs/smoke.spec.ts",
  "specs/streaming-reliability.spec.ts",
  "specs/audit-repros.spec.ts",
  "specs/acceptance.spec.ts",
  "specs/everyday-use.spec.ts",
];

function run(args, cwd, env) {
  const result = spawnSync(process.execPath, args, { cwd, env, stdio: "inherit" });
  if (result.status !== 0) process.exit(result.status ?? 1);
}

run(
  [
    path.join(frontend, "node_modules", "vite", "bin", "vite.js"),
    "build",
    "--mode",
    "development",
    "--outDir",
    outDir,
    "--emptyOutDir",
  ],
  frontend,
  { ...process.env, NODE_ENV: "development" },
);
run(
  [
    path.join(e2e, "node_modules", "@playwright", "test", "cli.js"),
    "test",
    "--project=browser",
    ...SPECS,
    ...process.argv.slice(2),
  ],
  e2e,
  { ...process.env, E2E_FRONTEND_DIR: outDir },
);
