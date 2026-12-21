import path from "node:path";
import { expect, test } from "@playwright/test";
import { ensureSeeded, openApp, sendPrompt, waitForRunToFinish } from "../support/app";

/**
 * Fits any window (the owner's review, 2026-11-08: "dynamic UI, not static"):
 * every main screen at six widths and three heights, with no sideways scroll,
 * the chat box whole on screen, and no control pushed past the edge. The
 * layout bends at the two breakpoints (820, 1100) and is fluid between them.
 */

const WIDTHS = [360, 600, 820, 1024, 1280, 1920];
const HEIGHTS = [600, 800, 1080];
const SCREENS = ["/work/new", "/work/new?research=1", "/coding/new", "/?settings=appearance"];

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
        await page.locator("textarea.composer-input, .settings-drawer").first().waitFor();
        for (const width of WIDTHS) {
          for (const height of HEIGHTS) {
            await page.setViewportSize({ width, height });
            // One frame for the layout to settle after the resize.
            await page.evaluate(
              () => new Promise((done) => requestAnimationFrame(() => done(null))),
            );
            const found = await page.evaluate(() => {
              const out: string[] = [];
              const root = document.documentElement;
              if (root.scrollWidth > window.innerWidth + 1) {
                out.push(`page is ${root.scrollWidth}px wide`);
              }
              // The top bar scrolls sideways below 820px, so the general check
              // below skips it; its own controls must still be in view.
              for (const name of ["Open command palette", "Toggle the side panel"]) {
                const control = document.querySelector<HTMLElement>(
                  `.topbar [aria-label="${name}"]`,
                );
                if (!control || control.offsetParent === null) continue;
                const box = control.getBoundingClientRect();
                if (box.left < -1 || box.right > window.innerWidth + 1) {
                  out.push(`"${name}" spans ${Math.round(box.left)}-${Math.round(box.right)}`);
                }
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
              for (const element of Array.from(
                document.querySelectorAll<HTMLElement>("button, a[href], input, select, textarea"),
              )) {
                if (element.offsetParent === null) continue;
                if (element.closest("[aria-hidden='true'], .virtual-transcript-row")) continue;
                const box = element.getBoundingClientRect();
                if (box.width === 0 || box.height === 0) continue;
                // Inside a scrolling list it may sit past the edge on purpose.
                let scroller = element.parentElement;
                let clipped = false;
                while (scroller && scroller !== document.body) {
                  const style = getComputedStyle(scroller);
                  if (/(auto|scroll|hidden)/.test(style.overflowX + style.overflowY)) {
                    clipped = true;
                    break;
                  }
                  scroller = scroller.parentElement;
                }
                if (clipped) continue;
                if (box.right > window.innerWidth + 1 || box.left < -1) {
                  const name =
                    element.getAttribute("aria-label") ||
                    element.textContent?.trim().slice(0, 30) ||
                    element.tagName;
                  out.push(`"${name}" spans ${Math.round(box.left)}-${Math.round(box.right)}`);
                }
              }
              return out;
            });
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
