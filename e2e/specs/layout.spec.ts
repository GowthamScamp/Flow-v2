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
  agentMode,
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
    // The narrowest the sidebar gets beside the page.
    [1110, "light"],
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
        // The two boxed rows, Work | Code and the search, are one width.
        const modes = await box(sidebar.locator(".mode-switcher"));
        const search = await box(sidebar.locator(".sidebar-search"));
        expect(Math.abs(search.x - modes.x), `search box at ${label}`).toBeLessThanOrEqual(1);
        expect(
          Math.abs(right(search) - right(modes)),
          `search box's end at ${label}`,
        ).toBeLessThanOrEqual(1);
        const edge = right(await box(sidebar.locator(".sidebar-new kbd")));
        const ends = {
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

/** How readable text is on what is behind it, as WCAG counts it. */
async function contrast(locator: Locator): Promise<number> {
  return locator.evaluate((element) => {
    const canvas = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
    if (!canvas) throw new Error("no canvas");
    const paint = (colours: string[]) => {
      canvas.clearRect(0, 0, 1, 1);
      for (const colour of colours) {
        canvas.fillStyle = colour;
        canvas.fillRect(0, 0, 1, 1);
      }
      const [r, g, b] = Array.from(canvas.getImageData(0, 0, 1, 1).data.slice(0, 3), (value) => {
        const share = value / 255;
        return share <= 0.04045 ? share / 12.92 : ((share + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const behind: string[] = [];
    for (let at: Element | null = element; at; at = at.parentElement) {
      behind.unshift(getComputedStyle(at).backgroundColor);
    }
    const ground = paint(behind);
    const ink = paint([...behind, getComputedStyle(element).color]);
    return (Math.max(ground, ink) + 0.05) / (Math.min(ground, ink) + 0.05);
  });
}

for (const scheme of ["light", "dark"] as const) {
  test(`the ＋ panel and the mode list line up and can be read, in ${scheme}`, async ({
    browser,
  }) => {
    for (const width of [1280, 360]) {
      const { context, page } = await openApp(browser, { width, height: 800 }, scheme);
      await page.goto("/work/new");
      await page.getByRole("button", { name: "Add files and options" }).click();
      const panel = page.getByRole("dialog", { name: "Add files and options" });
      await expect(panel).toBeVisible();
      // Opened with the mouse, nothing in it looks chosen.
      await expect(panel).toBeFocused();
      const lefts: number[] = [];
      for (const line of await panel.locator(".composer-menu-label, small").all()) {
        lefts.push(await textStart(line));
        expect(await contrast(line)).toBeGreaterThan(4.5);
      }
      expect(lefts.length).toBeGreaterThanOrEqual(6);
      expect(Math.max(...lefts) - Math.min(...lefts)).toBeLessThanOrEqual(1.5);
      const inside = await box(panel);
      expect(inside.x).toBeGreaterThanOrEqual(0);
      expect(inside.x + inside.width).toBeLessThanOrEqual(width);
      expect(await cutOff(page)).toEqual([]);
      await page.keyboard.press("Escape");

      await page.goto("/coding/new");
      await agentMode(page).click();
      const list = page.getByRole("menu", { name: "How the agent may act" });
      await expect(list.getByRole("menuitemradio")).toHaveCount(4);
      for (const line of await list.locator(".menu-item-label, .menu-item-hint").all()) {
        expect(await contrast(line)).toBeGreaterThan(4.5);
      }
      const area = await box(list);
      expect(area.x).toBeGreaterThanOrEqual(0);
      expect(area.x + area.width).toBeLessThanOrEqual(width);
      expect(await cutOff(page)).toEqual([]);

      // The lists Windows still draws, in Settings: their text on their own ground.
      await page.keyboard.press("Escape");
      // Closed with a key, it gives the focus back to its button.
      await expect(list).toHaveCount(0);
      await expect(agentMode(page)).toBeFocused();
      await page.goto("/coding/new?settings=permissions");
      const option = page.locator(".settings-drawer select option").first();
      await option.waitFor({ state: "attached" });
      expect(
        await option.evaluate((element) => getComputedStyle(element).backgroundColor),
      ).not.toBe("rgba(0, 0, 0, 0)");
      expect(await contrast(option)).toBeGreaterThan(4.5);
      await context.close();
    }
  });
}

for (const scheme of ["light", "dark"] as const) {
  test(`the desktop title strip and the sidebar are one frame around the page, in ${scheme}`, async ({
    browser,
  }) => {
    const { context, page, problems } = await openApp(
      browser,
      { width: 1280, height: 800 },
      scheme,
      36,
    );
    const look = (selector: string) =>
      page.locator(selector).evaluate((element) => {
        const style = getComputedStyle(element);
        return {
          ground: style.backgroundColor,
          top: style.borderTopWidth,
          left: style.borderLeftWidth,
          corner: style.borderTopLeftRadius,
          line: style.borderTopColor,
        };
      });
    try {
      await answered(page);
      const [strip, sidebar, main] = [
        await look(".title-bar"),
        await look(".app-sidebar"),
        await look(".app-main"),
      ];
      // In the page's colour the strip ran into the top bar below it (ADR-087).
      expect(strip.ground).toBe(sidebar.ground);
      expect(strip.ground).not.toBe(main.ground);
      expect(main).toMatchObject({ top: "1px", left: "1px", corner: "10px" });
      expect(main.line).not.toBe(main.ground);
      const stripBox = await box(page.locator(".title-bar"));
      expect((await box(page.locator(".app-main"))).y).toBe(stripBox.y + stripBox.height);
      // Every theme family does the same in greys of its own, in light too (B-311).
      const grounds = new Set([strip.ground]);
      for (const family of ["classic", "aurora", "forest", "sand", "mono"]) {
        await page.evaluate(
          (name) => (document.documentElement.dataset.themeFamily = name),
          family,
        );
        const ground = (await look(".title-bar")).ground;
        expect(ground, family).toBe((await look(".app-sidebar")).ground);
        expect(ground, family).not.toBe((await look(".app-main")).ground);
        grounds.add(ground);
      }
      await page.evaluate(() => delete document.documentElement.dataset.themeFamily);
      expect(grounds.size).toBe(6);

      // The task's title is in the top bar, and only there.
      await expect(page.locator(".title-bar")).toHaveText("Flow");
      await expect(page.locator(".topbar-title")).toBeVisible();

      // The handle still shows where the page can be dragged from.
      const handle = page.locator(".app-panels > .workbench-resize-handle");
      const drawn = () =>
        handle.evaluate((element) => getComputedStyle(element, "::before").backgroundColor);
      expect(await drawn()).toBe("rgba(0, 0, 0, 0)");
      await handle.hover();
      await expect.poll(drawn).not.toBe("rgba(0, 0, 0, 0)");

      // Without the sidebar the line runs straight across the window.
      await page.getByRole("button", { name: "Close sidebar" }).click();
      await expect(page.locator(".app-sidebar")).toHaveCount(0);
      expect(await look(".app-main")).toMatchObject({ top: "1px", left: "0px", corner: "0px" });
      await page.getByRole("button", { name: "Open sidebar" }).click();
      await expect(page.locator(".app-sidebar")).toBeVisible();
      expect(problems).toEqual([]);
    } finally {
      await context.close();
    }
  });
}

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

for (const width of [1920, 1280, 900]) {
  test(`a notice raised in Settings is in front of it, at ${width}px`, async ({ browser }) => {
    // Importing a file answers with one, and it lay behind the window (B-324).
    const { context, page } = await openApp(browser, { width, height: 800 }, "light", 36);
    try {
      await page.goto("/settings/chat");
      const input = page.getByLabel("Import a task or session file");
      await input.setInputFiles({
        name: "notes.json",
        mimeType: "application/json",
        buffer: Buffer.from("[]"),
      });
      const notice = page.locator(".toast", { hasText: "Could not import the file" });
      await expect(notice).toBeVisible();
      await notice.evaluate((element) =>
        Promise.all(element.getAnimations().map((animation) => animation.finished)),
      );
      const inFront = (selector: string) =>
        page.locator(selector).evaluate((element) => {
          const { left, top, right, bottom } = element.getBoundingClientRect();
          return [
            [left + 4, top + 4],
            [right - 4, bottom - 4],
            [(left + right) / 2, (top + bottom) / 2],
          ].every(([x, y]) => element.contains(document.elementFromPoint(x, y)));
        });
      expect(await inFront(".toast")).toBe(true);
      expect(await inFront('[aria-label="Close Settings"]')).toBe(true);

      // Answering it leaves Settings open.
      await notice.getByRole("button", { name: "Dismiss: Could not import the file" }).click();
      await expect(notice).toHaveCount(0);
      await expect(page.locator(".settings-drawer")).toBeVisible();
    } finally {
      await context.close();
    }
  });
}
