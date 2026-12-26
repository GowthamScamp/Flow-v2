/**
 * Research turned on and off in the task it is needed in: the chat, its address,
 * the text and the files in the box all stay, and only the next answer differs.
 */
import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";
import path from "node:path";
import {
  api,
  ensureSeeded,
  openApp,
  openPanelTab,
  sendPrompt,
  waitForRunToFinish,
} from "../support/app";

function workspacePath(): string {
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir) throw new Error("Run through Playwright.");
  return path.join(runDir, "workspace");
}

const WIDE = { width: 1280, height: 800 };
/**
 * What went wrong in the window. Chromium notes a connection that is replaced
 * before it is open, as one is when research changes on a busy computer.
 */
const real = (problems: { text: string }[]) =>
  problems.filter(({ text }) => !/closed before the connection is established/.test(text));
const composer = (page: Page) => page.locator("textarea.composer-input");
const questions = (page: Page) => page.locator(".user-message");
const chip = (page: Page) => page.getByRole("button", { name: /^Research: / });
const researchRun = (page: Page) => page.getByRole("region", { name: "Research run" });
/** The icon a task that researches has in the sidebar. */
const sidebarMark = (page: Page, address: string) =>
  page
    .locator(`[data-row="${new URL(address).pathname.split("/").pop()}"]`)
    .getByLabel("Research", { exact: true });

/** Research's choices, in the box's ＋. */
async function openChoices(page: Page): Promise<Locator> {
  await page.getByRole("button", { name: "Add files and options" }).click();
  return page.getByRole("group", { name: "Research", exact: true });
}

async function choose(page: Page, depth: "Off" | "Standard" | "Deep"): Promise<void> {
  const choices = await openChoices(page);
  await choices.getByRole("button", { name: depth, exact: true }).click();
}

async function attach(page: Page, name: string, text: string): Promise<void> {
  await page
    .locator('input[type="file"][aria-label="Attach files"]')
    .setInputFiles([{ name, mimeType: "text/plain", buffer: Buffer.from(text) }]);
  await expect(page.locator(".attachment-strip")).toContainText(name);
}

async function taskCount(request: APIRequestContext): Promise<number> {
  const answer = await api<unknown[] | { sessions: unknown[] }>(request, "GET", "/sessions");
  return Array.isArray(answer) ? answer.length : answer.sessions.length;
}

test.describe("research in the same task", () => {
  test.beforeEach(async ({ request }) => {
    await ensureSeeded(request, workspacePath());
  });

  test("a normal answer, a researched one and a normal one share one task", async ({
    browser,
    request,
  }) => {
    test.setTimeout(240_000);
    const { context, page, problems } = await openApp(browser, WIDE, "light");
    const before = await taskCount(request);
    await page.goto("/work/new");
    await sendPrompt(page, "echo hello there");
    await waitForRunToFinish(page);
    const conversation = page.locator(".conversation-scroll");
    await expect(conversation).toContainText("Heard: echo hello there");
    await expect(page).toHaveURL(/\/work\/(?!new)[^/?]+$/);
    const address = page.url();

    // On, with a question and a file already in the box.
    await composer(page).fill("What is example.com used for?");
    await attach(page, "aside.txt", "The pilot cut ticket volume by 18 percent.\n");
    await choose(page, "Deep");
    await expect(chip(page)).toHaveAccessibleName("Research: Deep");
    await expect(page.getByRole("button", { name: "Add files and options" })).toBeFocused();
    await expect(composer(page)).toHaveValue("What is example.com used for?");
    await expect(page.locator(".attachment-strip")).toContainText("aside.txt");
    await expect(conversation).toContainText("Heard: echo hello there");
    await expect(page.locator(".topbar").getByLabel("Research")).toBeVisible();
    await expect(sidebarMark(page, address)).toBeVisible();
    expect(page.url()).toBe(address);

    await composer(page).press("Enter");
    await expect(
      researchRun(page).getByRole("button", { name: /Researching · Deep/ }),
    ).toBeVisible();
    await waitForRunToFinish(page, 200_000);
    const report = page.getByRole("region", { name: "Research report" });
    await expect(report).toBeVisible();
    await expect(questions(page)).toHaveCount(2);
    await expect(questions(page).nth(1)).toContainText("aside.txt");

    // Off, from the chip. What the research left stays where it is.
    await chip(page).click();
    await page.getByRole("menuitemradio", { name: /^Off/ }).click();
    await expect(chip(page)).toHaveCount(0);
    await expect(composer(page)).toBeFocused();
    await expect(sidebarMark(page, address)).toHaveCount(0);
    await expect(report).toBeVisible();
    await sendPrompt(page, "echo thank you");
    await expect(conversation).toContainText("Heard: echo thank you");
    await waitForRunToFinish(page);
    await expect(researchRun(page)).toHaveCount(1);
    await expect(researchRun(page)).toContainText("Research complete");
    // Under its own question: after the second message, before the third.
    const rows = await page.locator(".virtual-transcript-row").allInnerTexts();
    const at = (words: string) => rows.findIndex((text) => text.includes(words));
    expect(at("Research complete")).toBe(at("What is example.com used for?") + 1);
    expect(at("echo thank you")).toBeGreaterThan(at("Research complete"));
    expect(page.url()).toBe(address);
    expect(await taskCount(request)).toBe(before + 1);

    // The same after a reload, which knows only what was stored.
    await page.reload();
    await expect(questions(page)).toHaveCount(3);
    await expect(chip(page)).toHaveCount(0);
    await expect(report).toBeVisible();
    await openPanelTab(page, "Report");
    await expect(page.locator(".report-preview")).toContainText("example.com");
    await openPanelTab(page, "Sources");
    await expect(page.locator(".source-list")).toContainText("Example Domain");
    expect(page.url()).toBe(address);

    // Reading further up, with the side panel open: neither moves as it goes on.
    const scrollTop = () => conversation.evaluate((element) => element.scrollTop);
    await conversation.hover();
    await page.mouse.wheel(0, -400);
    await expect(page.getByRole("button", { name: "Jump to latest" })).toBeVisible();
    await expect(async () => {
      const top = await scrollTop();
      await page.waitForTimeout(150);
      expect(await scrollTop()).toBe(top);
    }).toPass();
    const reading = await scrollTop();
    await choose(page, "Standard");
    await expect(chip(page)).toHaveAccessibleName("Research: Standard");
    await expect(page.locator(".topbar").getByLabel("Research")).toBeVisible();
    expect(await scrollTop()).toBe(reading);
    await expect(page.locator(".source-list")).toBeVisible();
    // On, the choice is the task's own: a reload keeps it.
    await expect(sidebarMark(page, address)).toBeVisible();
    await page.reload();
    await expect(chip(page)).toHaveAccessibleName("Research: Standard");
    await expect(questions(page)).toHaveCount(3);
    expect(await taskCount(request)).toBe(before + 1);
    expect(real(problems)).toEqual([]);
    await context.close();
  });

  test("a new task stays the same page, with its text, its file and its place in Back", async ({
    browser,
  }) => {
    const { context, page, problems } = await openApp(browser, WIDE, "light");
    await page.goto("/coding/new");
    await composer(page).waitFor();
    await page.getByRole("button", { name: "Work", exact: true }).first().click();
    await expect(page).toHaveURL(/\/work\/new$/);
    const entries = await page.evaluate(() => window.history.length);
    await composer(page).fill("How fast do glaciers move?");
    const box = await page.locator(".composer-row").boundingBox();

    await choose(page, "Standard");
    await expect(page).toHaveURL(/\/work\/new\?research=1$/);
    await expect(composer(page)).toHaveValue("How fast do glaciers move?");
    const boxOn = await page.locator(".composer-row").boundingBox();
    expect(Math.abs(boxOn!.y - box!.y)).toBeLessThan(2);
    await choose(page, "Off");
    await expect(page).toHaveURL(/\/work\/new$/);
    await choose(page, "Standard");
    await page.reload();
    await expect(chip(page)).toHaveAccessibleName("Research: Standard");
    await expect(composer(page)).toHaveValue("How fast do glaciers move?");
    expect(await page.evaluate(() => window.history.length)).toBe(entries);

    // A file makes the task before anything is sent.
    await attach(page, "notes.txt", "The pilot cut ticket volume by 18 percent.\n");
    await expect(page).toHaveURL(/\/work\/(?!new)[^/?]+$/);
    const address = page.url();
    for (const depth of ["Off", "Standard", "Off"] as const) {
      await choose(page, depth);
      await expect(chip(page)).toHaveCount(depth === "Off" ? 0 : 1);
      await expect(composer(page)).toHaveValue("How fast do glaciers move?");
      await expect(page.locator(".attachment-strip")).toContainText("notes.txt");
    }
    await sendPrompt(page, "echo with a file");
    await waitForRunToFinish(page);
    await expect(questions(page)).toHaveCount(1);
    await expect(questions(page)).toContainText("notes.txt");
    await expect(page.locator(".conversation-scroll")).toContainText("Heard: echo with a file");
    await expect(researchRun(page)).toHaveCount(0);
    expect(page.url()).toBe(address);
    // Back leaves the task at once: no choice made in it is a page of its own.
    await page.goBack();
    await expect(page).toHaveURL(/\/coding\/new$/);
    expect(real(problems)).toEqual([]);
    await context.close();
  });

  test("a run is never ended by the choice, and a choice not saved goes back", async ({
    browser,
  }) => {
    const { context, page } = await openApp(browser, WIDE, "light");
    await page.goto("/work/new");
    await sendPrompt(page, "Slow answer, please.");
    const conversation = page.locator(".conversation-scroll");
    await expect(conversation).toContainText("word3");
    const choices = await openChoices(page);
    await expect(choices.getByRole("button", { name: "Standard", exact: true })).toBeDisabled();
    await expect(choices).toContainText("Stop the current run first to turn research on.");
    await page.keyboard.press("Escape");
    await expect(conversation).toContainText("word12");
    await page.getByRole("button", { name: "Stop", exact: true }).click();
    await expect(conversation).toContainText("Turn stopped.");

    await page.route("**/api/v1/sessions/*", async (route) => {
      if (route.request().method() !== "PATCH") return route.fallback();
      await route.fulfill({
        status: 409,
        json: { detail: { code: "session_busy", message: "Stop this task first." } },
      });
    });
    await composer(page).fill("Typed meanwhile");
    await choose(page, "Standard");
    await expect(page.getByText("Could not turn research on")).toBeVisible();
    await expect(page.getByText("Stop this task first.")).toBeVisible();
    await expect(chip(page)).toHaveCount(0);
    await expect(composer(page)).toHaveValue("Typed meanwhile");
    await expect(conversation).toContainText("word12");

    await page.unroute("**/api/v1/sessions/*");
    await choose(page, "Standard");
    await expect(chip(page)).toHaveCount(1);
    await expect(composer(page)).toHaveValue("Typed meanwhile");
    await context.close();
  });
});
