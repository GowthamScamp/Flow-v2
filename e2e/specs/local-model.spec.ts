/**
 * The local model and the chat around it (ADR-036): a model that loads with a
 * visible step, Load and Unload from the model chip, a waiting row before the
 * first token, scrolling that stays put while an answer streams, the sidebar's
 * own close button, and accent swatches that show their own colours.
 */
import { expect, test } from "@playwright/test";
import path from "node:path";
import { api, ensureSeeded, openApp, sendPrompt, waitForRunToFinish } from "../support/app";
import { LLM_BASE_URL } from "../support/ports";

type Load = { event: "load" | "unload"; model: string; num_ctx?: number };

test.beforeEach(async ({ request }) => {
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir) throw new Error("Run through the Playwright configuration.");
  await ensureSeeded(request, path.join(runDir, "workspace"));
});

test("a model out of memory loads with a visible step, then answers", async ({
  browser,
  request,
}) => {
  await api(request, "POST", "/providers/scripted/runtime/unload");
  const app = await openApp(browser, { width: 1280, height: 800 }, "light");
  const { page } = app;
  try {
    await page.goto("/chat/new");
    const chip = page.getByRole("button", { name: /^Model: / });
    await expect(chip).toHaveAccessibleName("Model: fake-model · not loaded");

    await sendPrompt(page, "Say hello in one line.");

    // The wait says what it is for, in the conversation and on the chip.
    await expect(page.locator(".pending-reply")).toContainText("Loading fake-model into memory…");
    await expect(chip).toHaveClass(/busy/);
    await waitForRunToFinish(page);
    await expect(page.locator(".pending-reply")).toHaveCount(0);
    await expect(page.locator(".markdown-message").first()).toContainText("Summary");
    await expect(chip).toHaveAccessibleName("Model: fake-model");

    const loads = (await (await request.get(`${LLM_BASE_URL}/loads`)).json()) as Load[];
    // Loaded once, at the context every request uses.
    expect(loads.at(-1)).toMatchObject({ event: "load", model: "fake-model", num_ctx: 32_768 });
    expect(app.problems).toEqual([]);
  } finally {
    await app.context.close();
  }
});

test("Unload frees the model and Load brings it back, from the model chip", async ({
  browser,
  request,
}) => {
  await api(request, "POST", "/providers/scripted/runtime/load");
  const app = await openApp(browser, { width: 1280, height: 800 }, "dark");
  const { page } = app;
  try {
    await page.goto("/chat/new");
    const chip = page.getByRole("button", { name: /^Model: / });
    await expect(chip).toHaveAccessibleName("Model: fake-model");
    await chip.click();
    const card = page.getByLabel("Model status");
    await expect(card).toContainText("Until Flow closes");

    await card.getByRole("button", { name: "Unload from memory" }).click();
    await expect(chip).toHaveAccessibleName("Model: fake-model · not loaded");
    await card.getByRole("button", { name: "Load now" }).click();
    await expect(chip).toHaveAccessibleName("Model: fake-model");

    const loads = (await (await request.get(`${LLM_BASE_URL}/loads`)).json()) as Load[];
    expect(loads.slice(-2).map((entry) => entry.event)).toEqual(["unload", "load"]);
    expect(app.problems).toEqual([]);
  } finally {
    await app.context.close();
  }
});

test("scrolling up while an answer streams stays where the reader put it", async ({ browser }) => {
  const app = await openApp(browser, { width: 900, height: 520 }, "light");
  const { page } = app;
  try {
    await page.goto("/chat/new");
    await sendPrompt(page, "Write a slow, long answer please.");
    const scroller = page.locator(".conversation-scroll");
    await expect(scroller).toContainText("word150", { timeout: 30_000 });

    await scroller.hover();
    await page.mouse.wheel(0, -400);
    await expect(page.getByRole("button", { name: "Jump to latest" })).toBeVisible();
    const top = await scroller.evaluate((element) => element.scrollTop);
    // Tokens keep arriving; the view must not be pulled back down to them.
    await page.waitForTimeout(1_500);
    const later = await scroller.evaluate((element) => element.scrollTop);
    expect(Math.abs(later - top)).toBeLessThan(4);

    await page.getByRole("button", { name: "Jump to latest" }).click();
    await page.locator(".composer-stop").click();
    await waitForRunToFinish(page);
  } finally {
    await app.context.close();
  }
});

test("the sidebar closes from its own button and reopens from the top bar", async ({ browser }) => {
  const app = await openApp(browser, { width: 1280, height: 800 }, "light");
  const { page } = app;
  try {
    await page.goto("/chat/new");
    await page.getByRole("button", { name: "Close sidebar" }).click();
    await expect(page.getByRole("button", { name: "Close sidebar" })).toHaveCount(0);

    await page.getByRole("button", { name: "Open sidebar" }).click();
    await expect(page.getByRole("button", { name: "Close sidebar" })).toBeVisible();
    expect(app.problems).toEqual([]);
  } finally {
    await app.context.close();
  }
});

test("every accent swatch shows its own colour", async ({ browser }) => {
  const app = await openApp(browser, { width: 1280, height: 800 }, "dark");
  const { page } = app;
  try {
    await page.goto("/?settings=appearance");
    const swatches = page.locator(".accent-swatch");
    await expect(swatches.first()).toBeVisible();
    const colours = await swatches.evaluateAll((elements) =>
      elements.map((element) => getComputedStyle(element).backgroundColor),
    );

    expect(colours.length).toBeGreaterThan(3);
    expect(new Set(colours).size).toBe(colours.length);
  } finally {
    await app.context.close();
  }
});
