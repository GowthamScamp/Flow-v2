/**
 * Reproductions of the defects AUDIT.md lists, run against the real app.
 *
 * Each test asserts the CURRENT, defective behaviour, so the audit records what
 * was observed rather than what the code appears to do. When a defect is fixed,
 * its test is rewritten first to assert the correct behaviour (and fails until
 * the fix lands), then moves to the suite that guards that area.
 */
import { expect, test } from "@playwright/test";
import { existsSync } from "node:fs";
import path from "node:path";
import { api, ensureSeeded, openApp, sendPrompt, waitForRunToFinish } from "../support/app";

function workspacePath(): string {
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir)
    throw new Error("E2E_RUN_DIR is set by playwright.config.ts; run through Playwright.");
  return path.join(runDir, "workspace");
}

test.describe("audit reproductions (current behaviour)", () => {
  test.beforeEach(async ({ request }) => {
    await ensureSeeded(request, workspacePath());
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

  test("B-019: the code graph stays out of the user's workspace", async ({ browser, request }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "dark");
    await page.goto("/coding/new");
    await sendPrompt(page, "List the files.");
    await waitForRunToFinish(page);
    await expect
      .poll(
        async () =>
          (await api<{ state: string }>(request, "GET", "/workspaces/demo/codegraph/status")).state,
        {
          timeout: 120_000,
        },
      )
      .toBe("ready");
    // ADR-029: the index lives in app data; nothing is written into the repository.
    expect(existsSync(path.join(workspacePath(), "graphify-out"))).toBe(false);
    await context.close();
  });
});
