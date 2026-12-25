/**
 * Alignment the owner asked for (2026-11-08): the sidebar reads as one column,
 * and the answer column has exactly the chat box's edges.
 *
 * Headless Chromium hides scrollbars by default, which would hide the very
 * shift this checks for, so this file runs with real scrollbars.
 */
import { expect, test, type Locator, type Page } from "@playwright/test";
import path from "node:path";
import {
  api,
  ensureSeeded,
  openApp,
  openPanelTab,
  restoreSettings,
  sendPrompt,
  waitForRunToFinish,
} from "../support/app";
import { cutOff } from "../support/layout";

test.use({ launchOptions: { ignoreDefaultArgs: ["--hide-scrollbars"] } });

test.beforeEach(async ({ request }) => {
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir) throw new Error("Run through the Playwright configuration.");
  await ensureSeeded(request, path.join(runDir, "workspace"));
});

async function box(locator: Locator) {
  const found = await locator.boundingBox();
  if (!found) throw new Error(`no box for ${locator.toString()}`);
  return found;
}

/** Where an element's first letter is drawn, not where its padded box starts. */
async function textStart(locator: Locator): Promise<number> {
  return locator.evaluate((element) => {
    const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT, {
      acceptNode: (node) =>
        node.textContent?.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP,
    });
    const text = walker.nextNode();
    if (!text) throw new Error("no text");
    const range = document.createRange();
    range.selectNodeContents(text);
    return range.getBoundingClientRect().x;
  });
}

/** Send one prompt and wait until its answer is on screen. */
async function answered(page: Page, route = "/work/new") {
  await page.goto(route);
  await sendPrompt(page, "Think about a short greeting.");
  await expect(page.locator(".markdown-message").first()).toContainText("Summary", {
    timeout: 60_000,
  });
  await waitForRunToFinish(page);
}

/** Make sure the sidebar has a project with a task in it, and a conversation, to line up. */
async function withRows(page: Page, request: Parameters<typeof api>[0]) {
  const { projects } = await api<{ projects: { name: string }[] }>(request, "GET", "/projects");
  if (!projects.some((item) => item.name === "Layout check")) {
    const project = await api<{ id: string }>(request, "POST", "/projects", {
      name: "Layout check",
      origin_mode: "chat",
    });
    // One task inside it, so its row ends with a count.
    await answered(page, `/work/new?in=${project.id}`);
  }
  await answered(page);
}

test("the sidebar keeps one column: every row starts where the row icons do", async ({
  browser,
  request,
}) => {
  for (const [width, scheme] of [
    [1280, "dark"],
    [1920, "light"],
  ] as const) {
    const app = await openApp(browser, { width, height: 900 }, scheme);
    try {
      await withRows(app.page, request);
      const sidebar = app.page.locator(".app-sidebar");
      await expect(sidebar.locator(".project-row").first()).toBeVisible();
      await expect(sidebar.locator(".session-open").first()).toBeVisible();

      const check = async (label: string) => {
        // New task's accent ring grows outward around its glyph (shell.css),
        // so the column is a plain row icon's edge, and the ring is centred
        // on that icon instead.
        const plainIcon = await box(
          sidebar
            .getByRole("navigation", { name: "Go to" })
            .getByRole("button", { name: "All tasks" })
            .locator("svg"),
        );
        const column = plainIcon.x;
        const ring = await box(sidebar.locator(".sidebar-new svg"));
        const centre = (found: { x: number; width: number }) => found.x + found.width / 2;
        expect(
          Math.abs(centre(ring) - centre(plainIcon)),
          `New task's ring at ${label}`,
        ).toBeLessThanOrEqual(1);
        const starts = {
          search: (await box(sidebar.locator(".sidebar-search svg"))).x,
          projectsHeading: await textStart(sidebar.locator("#sidebar-projects-heading")),
          projectIcon: (await box(sidebar.locator(".project-row svg").first())).x,
          recentsHeading: await textStart(sidebar.locator(".session-list-heading")),
          dateHeading: await textStart(sidebar.locator(".session-groups section > header").first()),
          conversationTitle: await textStart(sidebar.locator(".session-open strong").first()),
        };
        for (const [name, x] of Object.entries(starts)) {
          expect(Math.abs(x - column), `${name} at ${label}`).toBeLessThanOrEqual(1);
        }

        const right = (found: { x: number; width: number }) => found.x + found.width;
        const edge = right(await box(sidebar.locator(".sidebar-new kbd")));
        const ends = {
          projectCount: right(await box(sidebar.locator(".project-row-count").first())),
          newProjectIcon: right(
            await box(sidebar.getByRole("button", { name: "New project" }).locator("svg")),
          ),
        };
        for (const [name, x] of Object.entries(ends)) {
          expect(Math.abs(x - edge), `${name} at ${label}`).toBeLessThanOrEqual(1);
        }
      };
      await check(`${width}px`);
      // A short window makes the list scroll: its scrollbar must not move the
      // right edge (the full suite, with many conversations, caught that).
      await app.page.setViewportSize({ width, height: 360 });
      await expect
        .poll(() =>
          sidebar.locator(".sidebar-scroll").evaluate((el) => el.scrollHeight > el.clientHeight),
        )
        .toBe(true);
      await check(`${width}px, scrolling`);
      expect(app.problems).toEqual([]);
    } finally {
      await app.context.close();
    }
  }
});

test("a task's row gives its title the room, and its buttons come when it is pointed at or focused", async ({
  browser,
  request,
}) => {
  const app = await openApp(browser, { width: 1280, height: 900 }, "dark");
  try {
    const { page } = app;
    await withRows(page, request);
    const { sessions } = await api<{ sessions: { id: string }[] }>(
      request,
      "GET",
      "/sessions?in_project=false",
    );
    const title = "Compare the three quarterly budget drafts";
    await api(request, "PATCH", `/sessions/${sessions[0].id}`, { title });
    await page.goto("/work/new");
    const row = page.locator(`.app-sidebar .session-row[data-row="${sessions[0].id}"]`);
    const name = row.locator(".session-open strong > span");
    const mark = row.locator(".session-row-more");
    const buttons = row.locator(".session-actions");
    const width = async () => (await box(name)).width;
    await expect(name).toHaveText(title);
    await page.mouse.move(900, 700);

    // At rest: the mark, no buttons, and the title in the room they took.
    await expect(mark).toBeVisible();
    await expect(buttons).toHaveCSS("opacity", "0");
    const atRest = await width();

    // Pointed at: the four buttons in the mark's place, and they work.
    await row.hover();
    await expect(mark).toBeHidden();
    await expect(buttons).toHaveCSS("opacity", "1");
    await expect(buttons.getByRole("button")).toHaveCount(4);
    expect(atRest - (await width()), "room the title gained").toBeGreaterThan(50);

    // A menu one of them opened keeps them, with the pointer elsewhere.
    await row.getByRole("button", { name: `Move ${title} to a project` }).click();
    const menu = page.locator(".move-project-menu");
    await expect(menu).toBeVisible();
    await page.mouse.move(900, 700);
    await expect(buttons).toHaveCSS("opacity", "1");
    await page.keyboard.press("Escape");
    await expect(menu).toBeHidden();

    // With the keyboard, from the row on.
    await row.locator(".session-open").focus();
    await expect(buttons).toHaveCSS("opacity", "1");
    await page.keyboard.press("Tab");
    await expect(row.getByRole("button", { name: `Pin ${title}` })).toBeFocused();
    expect(app.problems).toEqual([]);
  } finally {
    await app.context.close();
  }
});

test("the answer column has the chat box's edges and sits centred, at every window size", async ({
  browser,
}) => {
  const app = await openApp(browser, { width: 1280, height: 900 }, "dark");
  try {
    const { page } = app;
    await answered(page);

    const scroller = page.locator(".conversation-scroll");
    // Measured until the layout has settled after a resize (under load the
    // transcript can be mid-render); a real misalignment still fails.
    // Centred means centred in the conversation's own pane, which is the
    // window once the sidebar is closed (the owner's review, 2026-11-14).
    const aligned = async (label: string) => {
      await expect
        .poll(
          async () => {
            const column = await page.locator(".transcript").boundingBox();
            const composer = await page.locator(".composer-row").boundingBox();
            const pane = await page.locator(".app-main").boundingBox();
            if (!column || !composer || !pane) return "not laid out yet";
            const left = Math.abs(column.x - composer.x);
            const width = Math.abs(column.width - composer.width);
            const gapLeft = column.x - pane.x;
            const gapRight = pane.x + pane.width - (column.x + column.width);
            if (left > 1 || width > 1)
              return `left edge off by ${left.toFixed(2)}, width by ${width.toFixed(2)}`;
            return Math.abs(gapLeft - gapRight) <= 1
              ? "aligned"
              : `off centre: ${gapLeft.toFixed(1)}px left, ${gapRight.toFixed(1)}px right`;
          },
          { message: label, timeout: 10_000 },
        )
        .toBe("aligned");
    };

    const everySize = async (sidebar: string) => {
      for (const width of [900, 1100, 1280, 1920, 2560]) {
        await page.setViewportSize({ width, height: 1400 });
        await aligned(`${width}px, ${sidebar}, short conversation`);
        // A short window makes the same conversation overflow.
        await page.setViewportSize({ width, height: 420 });
        await expect
          .poll(() => scroller.evaluate((el) => el.scrollHeight > el.clientHeight))
          .toBe(true);
        await aligned(`${width}px, ${sidebar}, with a scrollbar`);
      }
    };

    await everySize("sidebar open");
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.getByRole("button", { name: "Close sidebar" }).first().click();
    await expect(page.locator(".app-sidebar")).toHaveCount(0);
    await everySize("sidebar closed");
    expect(app.problems).toEqual([]);
  } finally {
    await app.context.close();
  }
});

test("file names in Code can be read at every window size", async ({ browser }) => {
  const app = await openApp(browser, { width: 1280, height: 900 }, "light");
  const page = app.page;
  try {
    await page.goto("/coding/new");
    await sendPrompt(page, "What is in this project?");
    await waitForRunToFinish(page);
    await openPanelTab(page, "Files");
    const names = page.locator(".file-tree .tree-row > button:first-child span");
    await expect(names.filter({ hasText: "test_hello.py" })).toBeVisible();

    for (const width of [1110, 1280, 1536, 1920, 2560, 3440]) {
      await page.setViewportSize({ width, height: 900 });
      await expect
        .poll(
          () =>
            names.evaluateAll((found) =>
              found
                .filter((name) => name.scrollWidth > name.clientWidth + 1)
                .map((name) => `${name.textContent}: ${name.clientWidth} of ${name.scrollWidth}px`),
            ),
          { message: `${width}px` },
        )
        .toEqual([]);
      if (process.env.LAYOUT_SHOTS)
        await page.screenshot({ path: path.join(process.env.LAYOUT_SHOTS, `files-${width}.png`) });
    }
    expect(app.problems).toEqual([]);
  } finally {
    await app.context.close();
  }
});

test("at twice the text size Code is still whole, and a turn can be rolled back at once", async ({
  browser,
  request,
}) => {
  const settings = await api<{ appearance: object }>(request, "GET", "/settings");
  const sized = (font_scale: number) => ({
    ...settings,
    appearance: { ...settings.appearance, font_scale },
  });
  await api(request, "PUT", "/settings", sized(2));
  const app = await openApp(browser, { width: 1280, height: 800 }, "light");
  const page = app.page;
  try {
    await page.goto("/coding/new");
    await sendPrompt(page, "Explore this project, then edit the greeting to include the name.");
    const approval = page.getByRole("dialog");
    await approval.getByRole("button", { name: "Approve", exact: true }).click();
    await waitForRunToFinish(page);
    for (const tab of ["Files", "Steps", "Changes"]) {
      await openPanelTab(page, tab);
      await expect.poll(() => cutOff(page), { message: tab }).toEqual([]);
      if (process.env.LAYOUT_SHOTS)
        await page.screenshot({ path: path.join(process.env.LAYOUT_SHOTS, `large-${tab}.png`) });
    }
    await expect(page.getByRole("button", { name: "Roll back turn" }).first()).toBeVisible();
    expect(app.problems).toEqual([]);
  } finally {
    await app.context.close();
    await restoreSettings(request, settings);
  }
  const after = await api<typeof settings>(request, "GET", "/settings");
  expect(after.appearance).toEqual(settings.appearance);
});
