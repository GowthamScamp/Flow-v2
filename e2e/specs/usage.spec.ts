/**
 * Usage lives in Settings, not in the conversation: a chat turn leaves no usage
 * or cost under the answer, and Settings → Usage counts it under the local
 * model's Chat share.
 */
import { expect, test } from "@playwright/test";
import path from "node:path";
import { ensureSeeded, openApp, sendPrompt, waitForRunToFinish } from "../support/app";

test.beforeEach(async ({ request }) => {
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir) throw new Error("Run through the Playwright configuration.");
  await ensureSeeded(request, path.join(runDir, "workspace"));
});

test("a chat turn is counted in Settings → Usage, not under the answer", async ({ browser }) => {
  const app = await openApp(browser, { width: 1280, height: 800 }, "light");
  const { page } = app;
  try {
    await page.goto("/work/new");
    await sendPrompt(page, "Say hello in one line.");
    await waitForRunToFinish(page);
    await expect(page.locator(".markdown-message").first()).toBeVisible();
    await expect(page.getByText("Usage and cost")).toHaveCount(0);

    await page.goto("/work?settings=usage");
    const local = page.getByRole("region", { name: "Ollama" });
    await expect(local).toBeVisible();
    // "Research (Work)" has a row of its own; this is Work's.
    const chat = local
      .locator(".usage-modes li")
      .filter({ has: page.locator(".usage-mode-name", { hasText: /^Work$/ }) });
    await expect(chat.locator(".usage-percent")).not.toHaveText("0%");
    await expect(page.getByRole("region", { name: "API" })).toContainText(
      "No API model has answered in this period.",
    );
    expect(app.problems).toEqual([]);
  } finally {
    await app.context.close();
  }
});
