/**
 * Regression guards for defects AUDIT.md reproduced against the real app.
 *
 * Each test first asserted the defective behaviour, so the audit recorded what
 * was observed rather than what the code appeared to do. Once a defect was
 * fixed its test was rewritten to assert the correct behaviour, and it stays
 * here so the defect cannot quietly return. B-009 and B-010 are guarded in
 * streaming-reliability.spec.ts.
 */
import { expect, test } from "@playwright/test";
import { readdirSync } from "node:fs";
import path from "node:path";
import { api, ensureSeeded, openApp, sendPrompt, waitForRunToFinish } from "../support/app";

function workspacePath(): string {
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir)
    throw new Error("E2E_RUN_DIR is set by playwright.config.ts; run through Playwright.");
  return path.join(runDir, "workspace");
}

test.describe("audit defects stay fixed", () => {
  test.beforeEach(async ({ request }) => {
    await ensureSeeded(request, workspacePath());
  });

  test("B-011: a fenced block without a language renders as a code block", async ({ browser }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "dark");
    await page.goto("/work/new");
    await sendPrompt(page, "Give me the structured answer.");
    await waitForRunToFinish(page);
    // The scripted answer has two fences: one tagged python, one with no language.
    const message = page.locator(".markdown-message").last();
    await expect(message.locator(".code-block")).toHaveCount(2);
    await expect(
      message.locator(".code-block", { hasText: "a fenced block with no language" }),
    ).toHaveCount(1);
    await context.close();
  });

  test("B-012: Ctrl+N starts a new task while the composer has focus", async ({ browser }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "dark");
    await page.goto("/work/new");
    await sendPrompt(page, "Hello there.");
    await waitForRunToFinish(page);
    await expect(page).not.toHaveURL(/\/work\/new$/);
    await page.locator("textarea.composer-input").focus();
    await page.keyboard.press("Control+N");
    await expect(page).toHaveURL(/\/work\/new$/);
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
    // ADR-029: the index lives in app data; nothing is written into the
    // repository but the notes other tests ask the agent for.
    const own = new Set(readdirSync(path.join(__dirname, "..", "fixtures", "workspace")));
    const added = readdirSync(workspacePath()).filter(
      (name) => !own.has(name) && !/^note-[0-9a-f]+\.md$/.test(name),
    );
    expect(added).toEqual([]);
    await context.close();
  });
});
