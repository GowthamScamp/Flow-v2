import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import {
  ensureSeeded,
  openApp,
  sendPrompt,
  turnOnThinking,
  waitForRunToFinish,
} from "../support/app";

/**
 * Every keyboard shortcut, pressed for real, with what it should do checked
 * (the owner's review, 2026-11-08: "every shortcut works"). The list Ctrl+/
 * shows is the list tested here; Alt+Left/Right in the code map is covered by
 * CodeMap.test.tsx.
 */

const CONFIGURABLE = [
  "Command palette",
  "Toggle conversation sidebar",
  "Show tool output",
  "New task or session",
  "Toggle artifact panel",
  "Collapse or expand searching and thinking",
];
const FIXED = [
  "Keyboard shortcuts (this list)",
  "Send the message",
  "New line in the message",
  "Stop the reply in progress",
  "Edit your last message (empty composer)",
  "Copy the last response",
  "Close a dialog, menu or panel",
];

/** Keys that skip text fields need focus off the composer. */
async function focusPage(page: Page): Promise<void> {
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
}

test.describe("keyboard shortcuts", () => {
  test.beforeEach(async ({ request }) => {
    const dir = process.env.E2E_RUN_DIR;
    if (!dir) throw new Error("Run through Playwright.");
    await ensureSeeded(request, path.join(dir, "workspace"));
  });

  test("every shortcut on the list does what it says", async ({ browser }) => {
    test.setTimeout(180_000);
    const { context, page, problems } = await openApp(
      browser,
      { width: 1280, height: 800 },
      "light",
    );
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    try {
      await page.goto("/work/new");
      const composer = page.locator("textarea.composer-input");
      await composer.waitFor();

      // Ctrl+/ lists every shortcut; Esc closes it.
      await page.keyboard.press("Control+/");
      const list = page.getByRole("dialog");
      await expect(list).toBeVisible();
      for (const label of [...CONFIGURABLE, ...FIXED]) {
        await expect(list.getByRole("rowheader", { name: label, exact: true })).toBeVisible();
      }
      await page.keyboard.press("Escape");
      await expect(list).toBeHidden();

      // Ctrl+K opens the palette from the composer; Esc closes it.
      await composer.focus();
      await page.keyboard.press("Control+K");
      const palette = page.locator("[cmdk-root]");
      await expect(palette).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(palette).toBeHidden();

      // Shift+Enter is a new line; Enter sends.
      await composer.focus();
      await page.keyboard.type("Line one");
      await page.keyboard.press("Shift+Enter");
      await page.keyboard.type("line two");
      await expect(composer).toHaveValue("Line one\nline two");
      await page.keyboard.press("Enter");
      await expect(page.locator(".user-message").last()).toContainText("line two");
      await waitForRunToFinish(page);
      await expect(composer).toHaveValue("");

      // Up in the empty composer brings the last message back to edit.
      await composer.focus();
      await page.keyboard.press("ArrowUp");
      await expect(composer).toHaveValue("Line one\nline two");
      await composer.fill("");

      // Ctrl+Shift+C copies the last response.
      const answer = (await page.locator(".assistant-message").last().innerText()).trim();
      await page.keyboard.press("Control+Shift+C");
      await expect(page.getByText("Copied the last response")).toBeVisible();
      const copied = await page.evaluate(() => navigator.clipboard.readText());
      // The clipboard holds the Markdown; the page shows it rendered.
      const plain = (text: string) =>
        text
          .replace(/[*_#>`[\]()]/g, "")
          .replace(/\s+/g, " ")
          .trim();
      expect(plain(copied).length).toBeGreaterThan(0);
      expect(plain(answer)).toContain(plain(copied).slice(0, 24));

      // Esc stops a reply in progress.
      await sendPrompt(page, "Write something slow and long.");
      await expect(page.locator(".composer-stop")).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(page.locator(".composer-stop")).toBeHidden({ timeout: 10_000 });

      // Ctrl+Shift+E folds and unfolds searching and thinking.
      await turnOnThinking(page);
      await sendPrompt(page, "Please think about it first.");
      await waitForRunToFinish(page);
      const activity = page.locator("button.activity-head").last();
      await expect(activity).toBeVisible();
      const before = await activity.getAttribute("aria-expanded");
      await page.keyboard.press("Control+Shift+E");
      await expect(activity).not.toHaveAttribute("aria-expanded", before ?? "");
      await page.keyboard.press("Control+Shift+E");
      await expect(activity).toHaveAttribute("aria-expanded", before ?? "");

      // Ctrl+B hides and shows the sidebar (outside a text field).
      const sidebar = page.getByRole("complementary", { name: "Conversations" });
      await expect(sidebar).toBeVisible();
      await focusPage(page);
      await page.keyboard.press("Control+B");
      await expect(sidebar).toBeHidden();
      await page.keyboard.press("Control+B");
      await expect(sidebar).toBeVisible();

      // Ctrl+Shift+I opens and closes the artifact panel.
      const artifacts = page.getByRole("complementary", { name: "Artifacts" });
      const wasOpen = await artifacts.isVisible();
      await focusPage(page);
      await page.keyboard.press("Control+Shift+I");
      await expect(artifacts).toBeVisible({ visible: !wasOpen });
      await page.keyboard.press("Control+Shift+I");
      await expect(artifacts).toBeVisible({ visible: wasOpen });

      // Ctrl+J in Chat shows tool output: the artifact panel's Output.
      await focusPage(page);
      if (wasOpen) {
        await page.keyboard.press("Control+Shift+I");
        await expect(artifacts).toBeHidden();
      }
      await page.keyboard.press("Control+J");
      await expect(artifacts).toBeVisible();
      await page.keyboard.press("Control+J");
      await expect(artifacts).toBeHidden();

      // Ctrl+N starts a new task, even from the composer.
      await composer.focus();
      await page.keyboard.press("Control+N");
      await expect(page).toHaveURL(/\/work\/new$/);
      await expect(page.locator(".user-message")).toHaveCount(0);

      // In Code, Ctrl+J opens the runtime panel. Work, Research included,
      // has none: there the key opens the Output tab, as checked above.
      await page.goto("/coding/new");
      await page.locator("textarea.composer-input").waitFor();
      await focusPage(page);
      const runtime = page.getByRole("region", { name: "Runtime output" });
      const runtimeOpen = await runtime.isVisible();
      await page.keyboard.press("Control+J");
      await expect(runtime).toBeVisible({ visible: !runtimeOpen });
      await page.keyboard.press("Control+J");
      await expect(runtime).toBeVisible({ visible: runtimeOpen });

      expect(problems.filter((problem) => problem.kind !== "http")).toEqual([]);
    } finally {
      await context.close();
    }
  });
});
