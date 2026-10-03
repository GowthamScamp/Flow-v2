/**
 * Reproductions of the defects AUDIT.md lists, run against the real app.
 *
 * Each test asserts the CURRENT, defective behaviour, so the audit records what
 * was observed rather than what the code appears to do. When a defect is fixed,
 * its test is rewritten first to assert the correct behaviour (and fails until
 * the fix lands), then moves to the suite that guards that area.
 */
import { expect, test, type Page } from "@playwright/test";
import { existsSync } from "node:fs";
import path from "node:path";
import { api, ensureSeeded, openApp, sendPrompt, waitForRunToFinish } from "../support/app";

interface Run {
  status: string;
  outcome: string | null;
  error_code: string | null;
}

interface HistoryMessage {
  role: string;
  content: string | null;
}

function workspacePath(): string {
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir)
    throw new Error("E2E_RUN_DIR is set by playwright.config.ts; run through Playwright.");
  return path.join(runDir, "workspace");
}

function sessionIdOf(page: Page): string {
  const match = /^\/(chat|coding|research)\/([^/]+)$/.exec(new URL(page.url()).pathname);
  if (!match || match[2] === "new") throw new Error(`no session id in ${page.url()}`);
  return match[2];
}

test.describe("audit reproductions (current behaviour)", () => {
  test.beforeEach(async ({ request }) => {
    await ensureSeeded(request, workspacePath());
  });

  test("B-009: a provider failure is saved as a completed run, not a failed one", async ({
    browser,
    request,
  }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "dark");
    await page.goto("/chat/new");
    await sendPrompt(page, "Please fail now.");
    await waitForRunToFinish(page);
    const { runs } = await api<{ runs: Run[] }>(
      request,
      "GET",
      `/sessions/${sessionIdOf(page)}/runs`,
    );
    expect(runs).toHaveLength(1);
    console.log("B-009 observed run:", JSON.stringify(runs[0]));
    expect(runs[0].status).toBe("completed");
    await context.close();
  });

  test("B-010: stopping a stream throws away the text already received", async ({
    browser,
    request,
  }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "dark");
    await page.goto("/chat/new");
    await sendPrompt(page, "Write a slow, long answer please.");
    await expect(page.locator(".conversation-scroll")).toContainText("word5", { timeout: 15_000 });
    await page.locator(".composer-stop").click();
    await waitForRunToFinish(page);
    const session = await api<{ history: HistoryMessage[] }>(
      request,
      "GET",
      `/sessions/${sessionIdOf(page)}`,
    );
    const assistant = session.history.filter((message) => message.role === "assistant").pop();
    console.log("B-010 stored assistant message:", JSON.stringify(assistant));
    expect(assistant?.content ?? "").not.toContain("word5");
    await context.close();
  });

  test("B-011: a fenced block without a language renders as inline code", async ({ browser }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "dark");
    await page.goto("/chat/new");
    await sendPrompt(page, "Give me the structured answer.");
    await waitForRunToFinish(page);
    // The scripted answer has two fences: one tagged python, one with no language.
    await expect(page.locator(".markdown-message .code-block")).toHaveCount(1);
    await expect(
      page.locator(".markdown-message > code", { hasText: "a fenced block with no language" }),
    ).toHaveCount(1);
    await context.close();
  });

  test("B-012: Ctrl+N does nothing while the composer has focus", async ({ browser }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "dark");
    await page.goto("/chat/new");
    await sendPrompt(page, "Hello there.");
    await waitForRunToFinish(page);
    const before = page.url();
    await page.locator("textarea.composer-input").focus();
    await page.keyboard.press("Control+N");
    await page.waitForTimeout(1_000);
    expect(page.url()).toBe(before);
    await context.close();
  });

  test("B-019: the code graph is written into the user's workspace", async ({
    browser,
    request,
  }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "dark");
    await page.goto("/coding/new");
    await sendPrompt(page, "List the files.");
    await waitForRunToFinish(page);
    await expect
      .poll(
        async () => (await api<{ built: boolean }>(request, "GET", "/workspaces/demo/graph")).built,
        {
          timeout: 120_000,
        },
      )
      .toBe(true);
    expect(existsSync(path.join(workspacePath(), "graphify-out", "graph.json"))).toBe(true);
    await context.close();
  });
});
