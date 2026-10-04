/**
 * The desktop shell end to end: Electron boots its own backend, hands the
 * renderer a launch token through the preload bridge, completes onboarding
 * against the scripted model, runs one chat turn, reports diagnostics, and
 * stops the backend on quit. Screenshots and console problems go to
 * qa-artifacts/<AUDIT_LABEL>/electron/.
 */
import { _electron as electron, expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { watchProblems } from "../support/app";
import { LLM_BASE_URL } from "../support/ports";

const LABEL = process.env.AUDIT_LABEL ?? "before";
const OUT = path.resolve(__dirname, "..", "..", "qa-artifacts", LABEL, "electron");
// Exercise README-only installation in an isolated clone without changing the
// scripted model or the shell acceptance flow.
const DESKTOP = process.env.E2E_DESKTOP_DIR
  ? path.resolve(process.env.E2E_DESKTOP_DIR)
  : path.resolve(__dirname, "..", "..", "desktop");

function electronBinary(): string {
  const pointer = path.join(DESKTOP, "node_modules", "electron", "path.txt");
  if (!existsSync(pointer)) {
    throw new Error(
      "Electron is not downloaded yet: run `npm start` in desktop/ once, or `npx install-electron`.",
    );
  }
  return path.join(
    DESKTOP,
    "node_modules",
    "electron",
    "dist",
    readFileSync(pointer, "utf8").trim(),
  );
}

function shellEnvironment(userData: string): Record<string, string> {
  const env: Record<string, string> = {};
  for (const [key, value] of Object.entries(process.env)) {
    // ELECTRON_RUN_AS_NODE makes the binary run as plain Node (see desktop/scripts/dev.mjs).
    if (value !== undefined && key !== "ELECTRON_RUN_AS_NODE") env[key] = value;
  }
  env.OPEN_FRIDAY_SMOKE_USER_DATA = userData;
  return env;
}

function processAlive(pid: number): boolean {
  if (process.platform !== "win32") {
    try {
      process.kill(pid, 0);
      return true;
    } catch {
      return false;
    }
  }
  const listing = execFileSync("tasklist", ["/FI", `PID eq ${pid}`, "/NH"], { encoding: "utf8" });
  return listing.includes(String(pid));
}

test("the desktop shell boots, onboards, chats, reports diagnostics, and stops its backend", async () => {
  test.setTimeout(300_000);
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir)
    throw new Error("E2E_RUN_DIR is set by playwright.config.ts; run through Playwright.");
  const userData = path.join(runDir, "electron-user-data");
  mkdirSync(userData, { recursive: true });
  mkdirSync(OUT, { recursive: true });

  const app = await electron.launch({
    executablePath: electronBinary(),
    args: [DESKTOP],
    env: shellEnvironment(userData),
    timeout: 120_000,
  });
  const win = await app.firstWindow();
  const problems = watchProblems(win);
  const shot = (name: string) => win.screenshot({ path: path.join(OUT, `${name}.png`) });

  await win
    .getByText(/Connect a model/i)
    .first()
    .waitFor({ timeout: 120_000 });
  const bridge = await win.evaluate(async () => {
    const desktop = (
      window as unknown as {
        openFridayDesktop?: { isDesktop?: boolean; getAuthToken?: () => Promise<string> };
      }
    ).openFridayDesktop;
    return {
      isDesktop: desktop?.isDesktop ?? false,
      hasToken: Boolean(await desktop?.getAuthToken?.()),
    };
  });
  expect(bridge).toEqual({ isDesktop: true, hasToken: true });
  await shot("01-onboarding");

  await win.getByRole("button", { name: /vLLM/ }).click();
  await win.getByLabel("Runtime mode").selectOption("external");
  await win.getByLabel("Base URL").fill(LLM_BASE_URL);
  await win.getByLabel("Served model name").fill("fake-model");
  await win.getByRole("button", { name: "Save and continue" }).click();
  await win.getByText("Open a project folder").waitFor();
  await win.getByRole("button", { name: "Configure later" }).click();
  await win.getByRole("button", { name: "Open workbench" }).click();
  await win.getByText("What would you like to work on?").waitFor();
  await shot("02-landing");

  // A new provider must pass a connection test before it can run a turn.
  await win.evaluate(() => {
    window.history.pushState(null, "", "/?settings=providers");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await win
    .locator("article.settings-card", { hasText: "fake-model" })
    .getByRole("button", { name: "Test" })
    .click();
  await win.getByText("Connected successfully").waitFor({ timeout: 60_000 });
  await win.keyboard.press("Escape");

  await win.evaluate(() => {
    window.history.pushState(null, "", "/chat/new");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  const box = win.locator("textarea.composer-input");
  await box.fill("Hello from the desktop app, think about it.");
  await box.press("Enter");
  await win
    .locator(".composer-stop")
    .waitFor({ timeout: 15_000 })
    .catch(() => undefined);
  await win.waitForFunction(() => !document.querySelector(".composer-stop"), null, {
    timeout: 60_000,
  });
  await expect(win.locator(".markdown-message").first()).toBeVisible();
  await shot("03-chat");

  await win.evaluate(() => {
    window.history.pushState(null, "", "/?settings=diagnostics");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await win.getByRole("button", { name: "Collect diagnostics" }).click();
  await win.locator(".diagnostics-report").waitFor({ timeout: 15_000 });
  await shot("04-diagnostics");
  appendFileSync(
    path.join(userData, "desktop.log"),
    "\nAuthorization: Bearer diagnostics-secret-fixture\n",
  );
  const exportPath = path.join(userData, "diagnostics-export.zip");
  await app.evaluate(({ dialog }, destination) => {
    dialog.showSaveDialog = async () => ({ canceled: false, filePath: destination });
  }, exportPath);
  await win.getByRole("button", { name: "Export diagnostics" }).click();
  await win.getByText("Diagnostics saved.", { exact: true }).waitFor();
  expect(readFileSync(exportPath).subarray(0, 4)).toEqual(Buffer.from([0x50, 0x4b, 0x03, 0x04]));
  const python =
    process.env.E2E_BACKEND_PYTHON ??
    path.resolve(DESKTOP, "..", "backend", ".venv", "Scripts", "python.exe");
  execFileSync(python, [
    "-c",
    "import sys,zipfile; z=zipfile.ZipFile(sys.argv[1]); assert {'versions.json','settings.json','health.json','runs.json','logs/desktop.log'} <= set(z.namelist()); assert not any(n.endswith('.db') for n in z.namelist()); assert all(b'diagnostics-secret-fixture' not in z.read(n) for n in z.namelist())",
    exportPath,
  ]);
  const diagnostics = await win.evaluate(async () => {
    const desktop = (
      window as unknown as {
        openFridayDesktop: { getDiagnostics: () => Promise<{ backendPid: number }> };
      }
    ).openFridayDesktop;
    return desktop.getDiagnostics();
  });

  writeFileSync(path.join(OUT, "report.json"), JSON.stringify({ problems }, null, 2));
  await app.close();
  await new Promise((resolve) => setTimeout(resolve, 3_000));
  expect(processAlive(diagnostics.backendPid), "the backend must stop when the app quits").toBe(
    false,
  );
});
