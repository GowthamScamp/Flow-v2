/**
 * Zero console errors and warnings on the main flows (overhaul spec 3.7, 9.2).
 *
 * One walk through every mode: the homes, a chat answer with thinking, a
 * coding turn with an approved edit and every side-panel tab, a research run,
 * every settings section, the command palette and the shortcut reference. Any
 * console error or warning, page error, failed request or error response
 * fails the test.
 *
 * `npm test` runs it against the production build. `npm run test:dev` runs it
 * against a development build too, where React reports what production hides:
 * key warnings, state updates during render, effects that leak under
 * StrictMode's double mount.
 */
import { expect, test, type Page } from "@playwright/test";
import path from "node:path";
import {
  ensureSeeded,
  openApp,
  sendPrompt,
  turnOnThinking,
  waitForRunToFinish,
} from "../support/app";

const SETTINGS = [
  "providers",
  "workspaces",
  "permissions",
  "research",
  "code-graph",
  "memory",
  "agent",
  "appearance",
  "shortcuts",
  "privacy",
  "desktop",
  "diagnostics",
  "audit",
] as const;

async function visit(page: Page, route: string): Promise<void> {
  await page.goto(route);
  await page.locator("#root *").first().waitFor();
}

async function openTab(page: Page, name: string): Promise<void> {
  const tab = page.getByRole("tab", { name: new RegExp(`^${name}`) });
  if (!(await tab.isVisible())) {
    await page.getByRole("button", { name: "Toggle artifact panel" }).click();
  }
  await tab.click();
}

test("the main flows run without a console error or warning", async ({ browser, request }) => {
  test.setTimeout(360_000);
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir) throw new Error("Run through the Playwright configuration.");
  await ensureSeeded(request, path.join(runDir, "workspace"));
  const { context, page, problems } = await openApp(browser, { width: 1280, height: 800 }, "dark");

  try {
    for (const route of ["/", "/chat", "/coding", "/research"]) await visit(page, route);

    await visit(page, "/chat/new");
    await turnOnThinking(page);
    await sendPrompt(page, "Think about a short greeting.");
    await waitForRunToFinish(page);
    await expect(page.locator(".markdown-message").first()).toContainText("Summary");

    await visit(page, "/coding/new");
    await sendPrompt(page, "Explore this project, then write a short note.");
    const approval = page.getByRole("dialog");
    await approval.waitFor({ timeout: 30_000 });
    await approval.getByRole("button", { name: "Approve", exact: true }).click();
    await waitForRunToFinish(page);
    for (const tab of ["Plan", "Files", "Changes", "Graph", "Trace"]) await openTab(page, tab);

    await visit(page, "/research/new");
    await sendPrompt(page, "What is example.com used for?");
    const start = page.getByRole("button", { name: /Start research/ });
    await start.waitFor({ timeout: 30_000 });
    await start.click();
    await waitForRunToFinish(page, 120_000);
    for (const tab of ["Sources", "Report"]) await openTab(page, tab);

    for (const section of SETTINGS) {
      await visit(page, `/?settings=${section}`);
      await page.locator(".settings-content").waitFor();
    }

    // The palette and the shortcut reference work outside a conversation too.
    await visit(page, "/chat");
    await page.locator(".mode-home").waitFor();
    await page.keyboard.press("Control+K");
    await page.locator("[cmdk-root]").waitFor();
    await page.keyboard.press("Escape");
    await page.keyboard.press("Control+/");
    await page.getByRole("dialog").waitFor();
    await page.keyboard.press("Escape");
  } finally {
    await context.close();
  }

  expect(problems).toEqual([]);
});
