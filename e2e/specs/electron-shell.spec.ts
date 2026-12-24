/**
 * The desktop shell end to end: Electron boots its own backend, hands the
 * renderer a launch token through the preload bridge, completes onboarding
 * against the scripted model, runs one chat turn, asks before closing on one
 * that is still going, reports diagnostics, and stops the backend on quit.
 * Screenshots and console problems go to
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
  env.FLOW_SMOKE_USER_DATA = userData;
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
        flowDesktop?: { isDesktop?: boolean; getAuthToken?: () => Promise<string> };
      }
    ).flowDesktop;
    return {
      isDesktop: desktop?.isDesktop ?? false,
      hasToken: Boolean(await desktop?.getAuthToken?.()),
    };
  });
  expect(bridge).toEqual({ isDesktop: true, hasToken: true });
  // Every Copy button needs the first; nothing in the app needs the others.
  const permissions = await win.evaluate(async () => {
    const state = async (name: string) =>
      (await navigator.permissions.query({ name: name as PermissionName })).state;
    return {
      copy: await state("clipboard-write"),
      paste: await state("clipboard-read"),
      microphone: await state("microphone"),
    };
  });
  expect(permissions).toEqual({ copy: "granted", paste: "denied", microphone: "denied" });
  await shot("01-onboarding");

  await win.getByRole("button", { name: /Ollama/ }).click();
  await win.getByLabel("Base URL").fill(LLM_BASE_URL);
  // Exact: the onboarding card itself is labelled "Connect a model…".
  await win.getByLabel("Model", { exact: true }).fill("fake-model");
  await win.getByRole("button", { name: "Save and continue" }).click();
  await win.getByText("Open a project folder").waitFor();
  await win.getByRole("button", { name: "Configure later" }).click();
  await win.getByRole("button", { name: "Open workbench" }).click();
  // There is no opening page (ADR-074): Flow opens on a new task.
  await win
    .getByRole("heading", { level: 1, name: /What should we work on\?|Connect a model to begin/ })
    .waitFor();
  await shot("02-new-task");

  // The app draws its own title bar (ADR-056): a strip in its own colours that
  // moves the window, with the system's buttons drawn over its right end.
  const strip = win.locator(".title-bar");
  await expect(strip).toBeVisible();
  const stripBox = await strip.boundingBox();
  // Display scaling can leave a fraction of a pixel.
  expect([stripBox?.x, stripBox?.y, stripBox?.height].map((n) => Math.round(n ?? -1))).toEqual([
    0, 0, 36,
  ]);
  const titleBar = await win.evaluate(() => {
    const element = document.querySelector(".title-bar") as HTMLElement;
    const style = getComputedStyle(element) as CSSStyleDeclaration & {
      webkitAppRegion?: string;
    };
    const overlay = (navigator as Navigator & { windowControlsOverlay?: { visible: boolean } })
      .windowControlsOverlay;
    return {
      region: style.webkitAppRegion ?? style.getPropertyValue("-webkit-app-region"),
      overlay: overlay?.visible ?? null,
      windowTop: getComputedStyle(document.documentElement).getPropertyValue("--window-top"),
    };
  });
  expect(titleBar.region).toBe("drag");
  expect(titleBar.overlay).toBe(true);
  expect(titleBar.windowTop.trim()).toBe("36px");

  // Settings -> About & license opens the legal files through the shell, and
  // nothing else (ADR-055). openPath is replaced so no viewer opens.
  await app.evaluate(({ shell }) => {
    const opened: string[] = [];
    (globalThis as unknown as { opened: string[] }).opened = opened;
    shell.openPath = async (target: string) => {
      opened.push(target);
      return "";
    };
  });
  await win.evaluate(() => {
    window.history.pushState(null, "", "/?settings=about");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await expect(win.getByRole("region", { name: "License agreement" })).toContainText(
    "END USER LICENSE AGREEMENT",
  );
  // Settings starts below the 36px strip (a centred window since ADR-074, with
  // a margin above it), so its close button never sits under the window's own
  // buttons.
  expect(
    Math.round((await win.locator(".settings-drawer").boundingBox())?.y ?? -1),
  ).toBeGreaterThanOrEqual(36);
  await shot("02b-about");
  await win.getByRole("button", { name: "Open third-party notices" }).click();
  await expect
    .poll(() => app.evaluate(() => (globalThis as unknown as { opened: string[] }).opened))
    .toEqual([expect.stringMatching(/THIRD_PARTY_NOTICES\.txt$/)]);
  const refused = await win.evaluate(() =>
    (
      window as unknown as { flowDesktop: { openLegal: (which: string) => Promise<boolean> } }
    ).flowDesktop.openLegal("../../secrets"),
  );
  expect(refused).toBe(false);
  // The two folders it can open are named, never given as a path.
  const folders = await win.evaluate(async () => {
    const { openFolder } = (
      window as unknown as { flowDesktop: { openFolder: (which: string) => Promise<boolean> } }
    ).flowDesktop;
    return [await openFolder("skills"), await openFolder("data"), await openFolder("C:/Windows")];
  });
  expect(folders).toEqual([true, true, false]);
  const opened = await app.evaluate(() => (globalThis as unknown as { opened: string[] }).opened);
  expect(opened.slice(1)).toEqual([
    path.join(userData, "data", "skills"),
    path.join(userData, "data"),
  ]);
  expect(existsSync(opened[1])).toBe(true);
  await win.keyboard.press("Escape");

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
    window.history.pushState(null, "", "/work/new");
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

  // A saved file offers to show itself. The path stays with the shell; the
  // question where to save is answered here, as no test can click that window.
  const saved = path.join(userData, "saved.md");
  await app.evaluate(({ session, shell }, target) => {
    const shown: string[] = [];
    (globalThis as unknown as { shown: string[] }).shown = shown;
    shell.showItemInFolder = (file: string) => void shown.push(file);
    session.defaultSession.once(
      "will-download",
      (_event: unknown, item: { setSavePath: (file: string) => void }) => item.setSavePath(target),
    );
  }, saved);
  await win.evaluate(() => {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob(["# Saved"]));
    link.download = "saved.md";
    link.click();
  });
  await win.getByRole("button", { name: "Show in folder" }).click();
  await expect
    .poll(() => app.evaluate(() => (globalThis as unknown as { shown: string[] }).shown))
    .toEqual([saved]);

  // The stop key chosen in Settings is the one held while something runs.
  const chosen = "Control+Alt+Shift+Y";
  const applied = await win.evaluate((stop_key) => {
    const { applyDesktopSettings } = (
      window as unknown as {
        flowDesktop: { applyDesktopSettings: (value: object) => Promise<Record<string, unknown>> };
      }
    ).flowDesktop;
    return applyDesktopSettings({ restore_window: true, stop_key });
  }, chosen);
  expect(applied).toMatchObject({ stop_key: chosen, stop_key_works: true });
  const held = () =>
    app.evaluate(
      ({ globalShortcut }, key) => [
        globalShortcut.isRegistered(key),
        globalShortcut.isRegistered("Control+Alt+Shift+S"),
      ],
      chosen,
    );
  expect(await held()).toEqual([false, false]);

  // Closing the window ends what is running, so it asks first; "Keep working"
  // leaves both the window and the run alone.
  await app.evaluate(({ dialog }) => {
    const asked: string[] = [];
    (globalThis as unknown as { asked: string[] }).asked = asked;
    const answer = async (...args: unknown[]) => {
      asked.push(String((args.at(-1) as { message?: string }).message));
      return { response: 0, checkboxChecked: false };
    };
    dialog.showMessageBox = answer as typeof dialog.showMessageBox;
  });
  await box.fill("Write a slow, long answer please.");
  await box.press("Enter");
  await expect(win.locator(".conversation-scroll")).toContainText("word5", { timeout: 30_000 });
  const shell = await app.browserWindow(win);
  // The shell hears that a run is going from the backend's activity stream.
  await expect.poll(held).toEqual([true, false]);
  await win.waitForTimeout(2_000);
  await shell.evaluate((window) => window.close());
  await expect
    .poll(() => app.evaluate(() => (globalThis as unknown as { asked: string[] }).asked))
    .toEqual(["Flow is still working"]);
  await expect(win.locator(".composer-stop")).toBeVisible();
  await win.locator(".composer-stop").click();
  await expect(win.locator(".composer-stop")).toHaveCount(0, { timeout: 30_000 });
  await expect.poll(held).toEqual([false, false]);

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
        flowDesktop: { getDiagnostics: () => Promise<{ backendPid: number }> };
      }
    ).flowDesktop;
    return desktop.getDiagnostics();
  });

  writeFileSync(path.join(OUT, "report.json"), JSON.stringify({ problems }, null, 2));
  await app.close();
  await new Promise((resolve) => setTimeout(resolve, 3_000));
  expect(processAlive(diagnostics.backendPid), "the backend must stop when the app quits").toBe(
    false,
  );
});
