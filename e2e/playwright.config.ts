import { defineConfig } from "@playwright/test";
import { cpSync, existsSync, mkdirSync } from "node:fs";
import path from "node:path";
import { BACKEND_PORT, LLM_PORT, SEARCH_PORT, TOKEN } from "./support/ports";

const root = path.resolve(__dirname, "..");
const python =
  process.env.E2E_BACKEND_PYTHON ??
  (process.platform === "win32"
    ? path.join(root, "backend", ".venv", "Scripts", "python.exe")
    : path.join(root, "backend", ".venv", "bin", "python"));

// The suite serves the production build. `npm run test:dev` points it at a
// development build instead, where React reports warnings production hides.
const frontendDir = process.env.E2E_FRONTEND_DIR
  ? path.resolve(process.env.E2E_FRONTEND_DIR)
  : path.join(root, "frontend", "dist");
if (!existsSync(path.join(frontendDir, "index.html"))) {
  throw new Error(
    process.env.E2E_FRONTEND_DIR
      ? `No build in ${frontendDir}. Run \`npm run test:dev\`, which builds it first.`
      : "The e2e suite serves the built app. Run `npm --prefix frontend run build` first.",
  );
}
if (!existsSync(python)) {
  throw new Error(
    `Backend virtualenv not found at ${python}. Run scripts/setup.ps1 (Windows) or scripts/setup.sh (Linux) first.`,
  );
}

// Every run gets its own data and workspace directories, so no test depends on
// what an earlier run left behind. The config is also loaded by each worker;
// the environment variable set here by the main process is inherited, so
// workers and servers all agree on the same run directory.
if (!process.env.E2E_RUN_DIR) {
  const stamp = new Date().toISOString().replace(/[:.]/g, "-");
  // The port too: parts of the suite started together get the same time.
  const runDir = path.join(__dirname, ".runs", `${stamp}-${BACKEND_PORT}`);
  mkdirSync(path.join(runDir, "data"), { recursive: true });
  cpSync(path.join(__dirname, "fixtures", "workspace"), path.join(runDir, "workspace"), {
    recursive: true,
  });
  process.env.E2E_RUN_DIR = runDir;
}
const runDir = process.env.E2E_RUN_DIR;

export default defineConfig({
  testDir: "./specs",
  outputDir: "./test-results",
  globalTeardown: "./support/check-backend-log.ts",
  timeout: 120_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${BACKEND_PORT}`,
    trace: "retain-on-failure",
    // Without these, a click on an element something else covers retries until
    // the test times out instead of failing with the reason.
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
  },
  webServer: [
    {
      command: `"${python}" fakes/fake_llm.py ${LLM_PORT}`,
      url: `http://127.0.0.1:${LLM_PORT}/api/version`,
      reuseExistingServer: false,
      stdout: "ignore",
      stderr: "pipe",
    },
    {
      command: `"${python}" fakes/fake_search.py ${SEARCH_PORT}`,
      url: `http://127.0.0.1:${SEARCH_PORT}/calls`,
      reuseExistingServer: false,
      stdout: "ignore",
      stderr: "pipe",
    },
    {
      command: `"${python}" -m app.server --port ${BACKEND_PORT}`,
      cwd: path.join(root, "backend"),
      url: `http://127.0.0.1:${BACKEND_PORT}/health`,
      reuseExistingServer: false,
      timeout: 120_000,
      stdout: "ignore",
      stderr: "pipe",
      env: {
        DATA_DIR: path.join(runDir, "data"),
        FRONTEND_DIR: frontendDir,
        WORKSPACE_DIR: path.join(runDir, "workspace"),
        FLOW_AUTH_TOKEN: TOKEN,
        PYTHONIOENCODING: "utf-8",
      },
    },
  ],
  projects: [
    {
      name: "browser",
      testIgnore: "**/electron-shell.spec.ts",
      // Playwright's own Chromium, or an installed browser: E2E_BROWSER_CHANNEL=chrome or msedge.
      use: { browserName: "chromium", channel: process.env.E2E_BROWSER_CHANNEL },
    },
    ...(process.platform === "win32"
      ? [{ name: "electron", testMatch: "**/electron-shell.spec.ts" }]
      : []),
  ],
});
