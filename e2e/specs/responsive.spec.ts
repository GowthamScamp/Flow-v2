import path from "node:path";
import { expect, test } from "@playwright/test";
import { ensureSeeded, openApp, sendPrompt, waitForRunToFinish } from "../support/app";
import { cutOff } from "../support/layout";

/**
 * Fits any window (the owner's review, 2026-11-08: "dynamic UI, not static"):
 * every main screen at six widths and three heights, with no sideways scroll,
 * the chat box whole on screen, and no control pushed past the edge. The
 * layout bends at the two breakpoints (820, 1100) and is fluid between them.
 */

const WIDTHS = [360, 600, 820, 1024, 1280, 1920];
const HEIGHTS = [600, 800, 1080];
const SCREENS = [
  "/work/new",
  "/work/new?research=1",
  "/coding/new",
  "/?settings=appearance",
  "/work/new?view=tasks",
];

test("the check sees what is cut off inside the app, and leaves alone what is meant to be", async ({
  browser,
  request,
}) => {
  const dir = process.env.E2E_RUN_DIR;
  if (!dir) throw new Error("Run through Playwright.");
  await ensureSeeded(request, path.join(dir, "workspace"));
  const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "dark");
  try {
    await page.goto("/work/new");
    await page.locator("textarea.composer-input").waitFor();
    expect(await cutOff(page)).toEqual([]);
    await page.locator(".app-main").evaluate((main) => {
      const long = "a long line of words ".repeat(40);
      main.insertAdjacentHTML(
        "afterbegin",
        `<button style="width:3000px;flex:none">Too wide</button>
         <div style="overflow-y:auto"><p style="white-space:nowrap">In a list ${long}</p></div>
         <div style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">Shortened ${long}</div>
         <pre style="overflow:auto">Code ${long}</pre>
         <div style="overflow:hidden;width:0;white-space:nowrap">Folded away ${long}</div>`,
      );
    });
    const found = await cutOff(page);
    // The shell hides its overflow, so before this neither was ever reported.
    expect(found.find((item) => item.includes('"Too wide"'))).toBeTruthy();
    expect(found.find((item) => item.includes('"In a list'))).toBeTruthy();
    expect(found).toHaveLength(2);
  } finally {
    await context.close();
  }
});

test.describe("fits any window", () => {
  test.beforeEach(async ({ request }) => {
    const dir = process.env.E2E_RUN_DIR;
    if (!dir) throw new Error("Run through Playwright.");
    await ensureSeeded(request, path.join(dir, "workspace"));
  });

  test("no screen scrolls sideways or clips the chat box, at any size", async ({ browser }) => {
    test.setTimeout(300_000);
    const { context, page, problems } = await openApp(
      browser,
      { width: 1280, height: 800 },
      "dark",
    );
    const failures: string[] = [];
    try {
      // A task with a long name: the name shortens in the top bar, and Search
      // and the side panel toggle stay on screen at every width.
      await page.goto("/work/new");
      await sendPrompt(
        page,
        "Give me a structured overview of why a long task name must shorten in the top bar.",
      );
      await waitForRunToFinish(page);
      const titled = page.url();
      for (const screen of [...SCREENS, titled]) {
        await page.goto(screen);
        await page
          .locator("textarea.composer-input, .settings-drawer, .task-list-page")
          .first()
          .waitFor();
        for (const width of WIDTHS) {
          for (const height of HEIGHTS) {
            await page.setViewportSize({ width, height });
            // One frame for the layout to settle after the resize.
            await page.evaluate(
              () => new Promise((done) => requestAnimationFrame(() => done(null))),
            );
            const found = await page.evaluate(() => {
              const out: string[] = [];
              // The top bar scrolls sideways below 820px, so the general check
              // (support/layout.ts) skips it; its own controls must still be in
              // view. By how the label starts: the rest may name the project.
              const bar = Array.from(document.querySelectorAll<HTMLElement>(".topbar button"));
              for (const name of ["Search", "Toggle the side panel"]) {
                const control = bar.find((item) =>
                  (item.getAttribute("aria-label") ?? "").startsWith(name),
                );
                if (!control) {
                  out.push(`the top bar has no "${name}"`);
                  continue;
                }
                const box = control.getBoundingClientRect();
                if (box.width === 0 || box.left < -1 || box.right > window.innerWidth + 1) {
                  out.push(`"${name}" spans ${Math.round(box.left)}-${Math.round(box.right)}`);
                }
              }
              // An icon set in a line of text. Tailwind's preflight makes every
              // svg a block, so one placed in a plain paragraph sat on a line
              // of its own above its words: the research mark in All tasks
              // ("Research · 2 messages") and in the research note here.
              for (const icon of Array.from(document.querySelectorAll<SVGSVGElement>("svg"))) {
                const parent = icon.parentElement;
                if (!parent || parent instanceof SVGElement) continue;
                if (getComputedStyle(icon).display !== "block") continue;
                if (/(flex|grid)/.test(getComputedStyle(parent).display)) continue;
                if (icon.getBoundingClientRect().width === 0) continue;
                const words = Array.from(parent.childNodes).some(
                  (node) => node !== icon && (node.textContent ?? "").trim() !== "",
                );
                if (!words) continue;
                out.push(
                  `icon in "${(parent.textContent ?? "").trim().slice(0, 30)}" sits on a line of its own`,
                );
                break;
              }
              const composer = document.querySelector<HTMLElement>(".composer");
              if (composer && composer.offsetParent !== null) {
                const box = composer.getBoundingClientRect();
                if (box.left < -1 || box.right > window.innerWidth + 1) {
                  out.push(`chat box spans ${Math.round(box.left)}-${Math.round(box.right)}`);
                }
                if (box.bottom > window.innerHeight + 1) {
                  out.push(`chat box bottom at ${Math.round(box.bottom)}`);
                }
              }
              return out;
            });
            found.push(...(await cutOff(page)));
            for (const problem of found)
              failures.push(`${screen} at ${width}x${height}: ${problem}`);
          }
        }
      }
      expect(failures).toEqual([]);
      expect(problems.filter((problem) => problem.kind !== "http")).toEqual([]);
    } finally {
      await context.close();
    }
  });
});
