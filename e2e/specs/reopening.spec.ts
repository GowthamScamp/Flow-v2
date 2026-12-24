/**
 * Coming back to a task that did not end well. A step had failed, and the task
 * never opened again; or Flow was cut off in the middle of an answer, and the
 * question was gone with it. Either way the task opens with what was there, and
 * carries on.
 */
import { expect, request as requests, test, type Page } from "@playwright/test";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { mkdirSync } from "node:fs";
import net from "node:net";
import path from "node:path";
import { TOKEN } from "../support/ports";
import {
  ensureSeeded,
  openApp,
  seedConfiguration,
  sendPrompt,
  waitForRunToFinish,
} from "../support/app";

const ROOT = path.resolve(__dirname, "..", "..");
const WIDE = { width: 1280, height: 800 };
const conversation = (page: Page) => page.locator(".conversation-scroll");
const composer = (page: Page) => page.locator("textarea.composer-input");

function runDir(): string {
  const dir = process.env.E2E_RUN_DIR;
  if (!dir) throw new Error("Run through Playwright.");
  return dir;
}

test("a session with a failed step opens again, step and all", async ({ browser, request }) => {
  await ensureSeeded(request, path.join(runDir(), "workspace"));
  const { context, page, problems } = await openApp(browser, WIDE, "light");
  try {
    await page.goto("/coding/new");
    await sendPrompt(page, "Look for the absent file.");
    await expect(conversation(page)).toContainText("A quoted line for good measure.");
    await waitForRunToFinish(page);

    await page.reload();
    await expect(page.locator(".user-message").first()).toContainText("Look for the absent file.");
    await expect(conversation(page)).toContainText("A quoted line for good measure.");
    // The steps are one line once the answer is there; the failed one is in it.
    await conversation(page).locator(".activity-head").first().click();
    await expect(conversation(page).locator(".activity-step.error")).toHaveCount(1);
    await expect(conversation(page).locator(".activity-step-error")).not.toBeEmpty();

    // Not only to look at: the message box works.
    await sendPrompt(page, "echo carry on after that");
    await expect(conversation(page)).toContainText("Heard: echo carry on after that");
    await waitForRunToFinish(page);
    expect(problems.filter((problem) => problem.kind === "pageerror")).toEqual([]);
  } finally {
    await context.close();
  }
});

/** A port nothing uses: parts of the suite run side by side, each with three of its own. */
async function freePort(): Promise<number> {
  const probe = net.createServer();
  await new Promise<void>((resolve) => probe.listen(0, "127.0.0.1", resolve));
  const address = probe.address();
  await new Promise((resolve) => probe.close(resolve));
  if (!address || typeof address === "string") throw new Error("no free port");
  return address.port;
}

/** A backend of this test's own, to be killed: the suite's serves the other specs. */
class OwnBackend {
  readonly url: string;
  private child: ChildProcess | null = null;

  constructor(
    private readonly port: number,
    private readonly dataDir: string,
  ) {
    this.url = `http://127.0.0.1:${port}`;
  }

  async start(): Promise<void> {
    const python =
      process.env.E2E_BACKEND_PYTHON ??
      (process.platform === "win32"
        ? path.join(ROOT, "backend", ".venv", "Scripts", "python.exe")
        : path.join(ROOT, "backend", ".venv", "bin", "python"));
    this.child = spawn(python, ["-m", "app.server", "--port", String(this.port)], {
      cwd: path.join(ROOT, "backend"),
      stdio: "ignore",
      env: {
        ...process.env,
        DATA_DIR: this.dataDir,
        FRONTEND_DIR: process.env.E2E_FRONTEND_DIR
          ? path.resolve(process.env.E2E_FRONTEND_DIR)
          : path.join(ROOT, "frontend", "dist"),
        WORKSPACE_DIR: path.join(runDir(), "workspace"),
        FLOW_AUTH_TOKEN: TOKEN,
        PYTHONIOENCODING: "utf-8",
      },
    });
    await expect
      .poll(
        () =>
          fetch(`${this.url}/health`)
            .then((response) => response.ok)
            .catch(() => false),
        { timeout: 90_000, intervals: [250] },
      )
      .toBe(true);
  }

  /** As a power cut would: no time to save anything. */
  async kill(): Promise<void> {
    const child = this.child;
    this.child = null;
    if (!child?.pid || child.exitCode !== null) return;
    const gone = new Promise((resolve) => child.once("exit", resolve));
    if (process.platform === "win32") {
      // The virtual environment's python.exe starts the real one as its child.
      execFileSync("taskkill", ["/pid", String(child.pid), "/t", "/f"], { stdio: "ignore" });
    } else {
      child.kill("SIGKILL");
    }
    await gone;
  }
}

test("a task cut off in the middle of an answer keeps the question and what was written", async ({
  browser,
}) => {
  test.setTimeout(300_000);
  const dataDir = path.join(runDir(), "cut-off-data");
  mkdirSync(dataDir, { recursive: true });
  // The same port after the restart, as the desktop app asks for.
  const own = new OwnBackend(await freePort(), dataDir);
  await own.start();
  const { context, page } = await openApp(browser, WIDE, "light");
  try {
    const request = await requests.newContext({ baseURL: own.url });
    await seedConfiguration(request, path.join(runDir(), "workspace"));
    await request.dispose();

    await page.goto(`${own.url}/work/new`);
    await sendPrompt(page, "Write a slow, long answer about the harbour.");
    await expect(conversation(page)).toContainText("word60", { timeout: 60_000 });
    const task = page.url();
    expect(task).not.toContain("/new");

    await own.kill();
    await own.start();
    await page.goto(task);

    await expect(page.locator(".user-message").first()).toContainText(
      "Write a slow, long answer about the harbour.",
    );
    // What had been written is there, and does not pass for a whole answer.
    await expect(conversation(page)).toContainText("word1 word2 word3");
    await expect(conversation(page)).not.toContainText("word599");
    await expect(conversation(page)).toContainText("Incomplete answer");

    // Resume goes on from there, and the message box works after it.
    const offer = page.locator(".interrupted-banner");
    await expect(offer).toContainText("The last run was interrupted");
    await offer.getByRole("button", { name: "Resume" }).click();
    await expect(conversation(page)).toContainText("A quoted line for good measure.");
    await waitForRunToFinish(page);
    await expect(offer).toHaveCount(0);
    await expect(composer(page)).toBeEnabled();
    await sendPrompt(page, "echo still here");
    await expect(conversation(page)).toContainText("Heard: echo still here");
  } finally {
    await context.close();
    await own.kill();
  }
});
