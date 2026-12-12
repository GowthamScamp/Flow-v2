/** Steering and the follow-up queue (3.0, ADR-062) against the real application. */
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import path from "node:path";
import { api, ensureSeeded, openApp, sendPrompt, waitForRunToFinish } from "../support/app";

interface Run {
  status: string;
}

function workspacePath(): string {
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir) throw new Error("Run through Playwright.");
  return path.join(runDir, "workspace");
}

function sessionIdOf(page: Page): string {
  const match = /^\/(work|chat|coding|research)\/([^/]+)$/.exec(new URL(page.url()).pathname);
  if (!match || match[2] === "new") throw new Error(`no session id in ${page.url()}`);
  return match[2];
}

async function runsOf(page: Page, request: APIRequestContext): Promise<Run[]> {
  const { runs } = await api<{ runs: Run[] }>(
    request,
    "GET",
    `/sessions/${sessionIdOf(page)}/runs`,
  );
  return runs;
}

test.describe("steering and follow-ups", () => {
  test.beforeEach(async ({ request }) => {
    await ensureSeeded(request, workspacePath());
  });

  test("Enter while Chat works steers the same run, and the message shows once", async ({
    browser,
    request,
  }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "dark");
    await page.goto("/work/new");
    await sendPrompt(page, "Pause briefly, then answer.");
    const conversation = page.locator(".conversation-scroll");
    await expect(conversation).toContainText("beat2");

    await sendPrompt(page, "echo use metric units");
    await waitForRunToFinish(page);

    await expect(conversation).toContainText("Heard: echo use metric units");
    await expect(page.locator(".user-message")).toHaveCount(2);
    // Read by the run it steered: no second run.
    expect(await runsOf(page, request)).toHaveLength(1);

    await page.reload();
    await expect(conversation).toContainText("Heard: echo use metric units");
    await expect(page.locator(".user-message")).toHaveCount(2);
    await context.close();
  });

  test("Alt+Enter queues a message that runs as its own task once this one completes", async ({
    browser,
    request,
  }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "dark");
    await page.goto("/work/new");
    await sendPrompt(page, "Pause briefly, then answer.");
    const conversation = page.locator(".conversation-scroll");
    await expect(conversation).toContainText("beat2");

    const box = page.locator("textarea.composer-input");
    await box.fill("echo then this");
    await box.press("Alt+Enter");
    const queue = page.getByRole("region", { name: "Queued messages" });
    await expect(queue).toContainText("echo then this");

    await expect(conversation).toContainText("Heard: echo then this", { timeout: 30_000 });
    await expect(queue).toHaveCount(0);
    await waitForRunToFinish(page);
    const runs = await runsOf(page, request);
    expect(runs).toHaveLength(2);
    expect(runs.every((run) => run.status === "completed")).toBe(true);
    await context.close();
  });
});
