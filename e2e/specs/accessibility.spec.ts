/**
 * Phase 8.2: automated accessibility checks against the real application.
 *
 * - axe-core (WCAG 2.0/2.1/2.2 A and AA rules) on every audited screen, in the
 *   light and the dark theme; no serious or critical violation may remain.
 *   Every finding, of any impact, is written to
 *   qa-artifacts/accessibility/report.json for review.
 * - Keyboard: the shell is reachable and operable without a mouse; dialogs
 *   take and return focus; focus is always visible.
 * - Reduced motion: the system preference switches transitions and
 *   animations off.
 */
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import {
  ensureSeeded,
  expectEverySection,
  openApp,
  openPanelTab,
  sendPrompt,
  SETTINGS_SECTIONS,
  turnOnThinking,
  waitForRunToFinish,
  type Scheme,
} from "../support/app";

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
const BLOCKING = new Set(["serious", "critical"]);
const OUT = path.resolve(__dirname, "..", "..", "qa-artifacts", "accessibility");
interface Finding {
  scheme: Scheme;
  screen: string;
  rule: string;
  impact: string | null;
  help: string;
  targets: string[];
  /** axe's explanation for the first failing node, e.g. the measured contrast. */
  summary: string;
}

interface Sessions {
  chat: string;
  coding: string;
  research: string;
}

function workspacePath(): string {
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir) throw new Error("Run through Playwright.");
  return path.join(runDir, "workspace");
}

async function settle(page: Page, route: string): Promise<void> {
  await page.goto(route);
  await page.locator("#root *").first().waitFor();
}

async function scan(page: Page, scheme: Scheme, screen: string): Promise<Finding[]> {
  // Contrast is measured on final colours. A fixed pause was not enough: the
  // research report card fades in once the run has ended, and a scan taken
  // mid-fade read its grey meta line at 65% opacity, 2.83:1, though the
  // colour itself clears 4.5:1. So wait until no finite animation is still
  // running (spinners and pulses repeat forever and are left alone).
  await page.waitForTimeout(400);
  await page.waitForFunction(
    () =>
      document
        .getAnimations()
        .every(
          (animation) =>
            animation.playState !== "running" ||
            animation.effect?.getComputedTiming().iterations === Infinity,
        ),
    null,
    { timeout: 10_000 },
  );
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  return results.violations.map((violation) => ({
    scheme,
    screen,
    rule: violation.id,
    impact: violation.impact ?? null,
    help: violation.help,
    targets: violation.nodes.slice(0, 8).map((node) => node.target.join(" ")),
    summary: violation.nodes[0]?.failureSummary ?? "",
  }));
}

/** One conversation per mode, created through the UI the way a user would. */
async function seedConversations(page: Page): Promise<Sessions> {
  await settle(page, "/work/new");
  await turnOnThinking(page);
  await sendPrompt(page, "Give me a structured overview, and think it through first.");
  await waitForRunToFinish(page);
  const chat = page.url();

  // A new note file every time, so the Changes tab exists without depending on
  // what other specs in the same run did to the workspace.
  await settle(page, "/coding/new");
  await sendPrompt(page, "Explore this project, then write a short note.");
  const approval = page.getByRole("dialog");
  await approval.waitFor({ timeout: 30_000 });
  await approval.getByRole("button", { name: "Approve", exact: true }).click();
  await waitForRunToFinish(page);
  const coding = page.url();

  await settle(page, "/work/new?research=1");
  // Research starts at once: no plan to approve.
  await sendPrompt(page, "What is example.com used for?");
  await waitForRunToFinish(page, 120_000);
  const research = page.url();
  return { chat, coding, research };
}

test.describe("accessibility", () => {
  test.beforeEach(async ({ request }) => {
    await ensureSeeded(request, workspacePath());
  });

  test("axe finds no serious or critical violation on any screen", async ({ browser }) => {
    test.setTimeout(600_000);
    const findings: Finding[] = [];
    const seed = await openApp(browser, { width: 1280, height: 800 }, "dark");
    const sessions = await seedConversations(seed.page);
    await seed.context.close();

    for (const scheme of ["light", "dark"] as const) {
      const { context, page } = await openApp(browser, { width: 1280, height: 800 }, scheme);
      const check = async (screen: string, act: () => Promise<void>) => {
        await act();
        findings.push(...(await scan(page, scheme, screen)));
      };

      // There is no opening page (ADR-074): "/" and "/coding" open a new task.
      const composer = page.locator("textarea.composer-input");
      await check("new-task", async () => {
        await settle(page, "/");
        await composer.waitFor();
      });
      await check("new-session", async () => {
        await settle(page, "/coding");
        await composer.waitFor();
      });
      await check("all-tasks", async () => {
        await settle(page, "/work/new?view=tasks");
        await page.getByRole("heading", { name: "All tasks" }).waitFor();
      });
      await check("research-format-menu", async () => {
        await settle(page, "/work/new?research=1");
        await page.getByRole("button", { name: /^Format: / }).click();
        await page.getByRole("menu", { name: "Format" }).waitFor();
      });
      await page.keyboard.press("Escape");

      await check("chat-conversation", async () => {
        await settle(page, sessions.chat);
        await page.locator(".markdown-message").first().waitFor();
      });
      await check("chat-in-use", () => openPanelTab(page, "In use"));

      await check("coding-conversation", () => settle(page, sessions.coding));
      for (const tab of ["Steps", "Files", "Changes", "Graph", "In use"]) {
        await check(`coding-${tab.toLowerCase().replace(" ", "-")}`, () => openPanelTab(page, tab));
      }
      await check("coding-code-map", async () => {
        await page.getByRole("button", { name: "Open the code map" }).click();
        const map = page.getByRole("dialog", { name: "Code map" });
        await map
          .getByRole("list", { name: /^(Files|Symbols) \(/ })
          .getByRole("button")
          .first()
          .click();
        await map.getByRole("region", { name: /Details for/ }).waitFor();
      });
      await page.keyboard.press("Escape");

      await check("research-conversation", async () => {
        await settle(page, sessions.research);
        // On a busy computer the task was still loading as the scan began, and its
        // report card was read while it faded in.
        await page.getByRole("region", { name: "Research report" }).waitFor();
      });
      await check("research-sources", () => openPanelTab(page, "Sources"));
      await check("research-report", () => openPanelTab(page, "Report"));

      for (const section of SETTINGS_SECTIONS) {
        await check(`settings-${section}`, async () => {
          await settle(page, `/?settings=${section}`);
          await page.locator(".settings-content").waitFor();
        });
      }
      await expectEverySection(page);

      await check("command-palette", async () => {
        await settle(page, sessions.chat);
        await page.locator("textarea.composer-input").waitFor();
        await page.keyboard.press("Control+K");
        await page.locator("[cmdk-root]").waitFor();
      });
      await page.keyboard.press("Escape");

      await check("research-run-live", async () => {
        await settle(page, "/work/new?research=1");
        await sendPrompt(page, "What is example.com used for?");
        await page
          .getByRole("region", { name: "Research run" })
          .getByRole("button", { name: /Researching/ })
          .waitFor({ timeout: 30_000 });
      });
      // The scripted run may already have finished: research no longer waits.
      // It can also finish between the look and the click, taking the button
      // with it (B-203), so a missed click fails only if the button is still there.
      const stop = page.locator(".composer-stop");
      if (await stop.isVisible()) {
        try {
          await stop.click({ timeout: 5_000 });
        } catch (error) {
          if (await stop.isVisible()) throw error;
        }
      }
      await waitForRunToFinish(page, 60_000);

      await check("approval-dialog", async () => {
        await settle(page, "/coding/new");
        await sendPrompt(page, "Please write a short note.");
        await page.getByRole("dialog").waitFor({ timeout: 30_000 });
      });
      // The footer's Reject answers the whole request; hunks have their own.
      await page.getByRole("dialog").locator(".approval-reject").click();
      await waitForRunToFinish(page, 60_000);

      await check("error-state", async () => {
        await settle(page, "/work/new");
        await sendPrompt(page, "Please fail now.");
        await waitForRunToFinish(page);
      });
      await context.close();
    }

    await mkdir(OUT, { recursive: true });
    await writeFile(path.join(OUT, "report.json"), JSON.stringify(findings, null, 2));
    const blocking = findings.filter((finding) => BLOCKING.has(finding.impact ?? ""));
    expect(blocking, JSON.stringify(blocking, null, 2)).toEqual([]);
  });

  test("the shell works from the keyboard alone", async ({ browser }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "light");
    // No transitions, so a style read right after blur is the unfocused style.
    await page.emulateMedia({ reducedMotion: "reduce" });
    await settle(page, "/work/new");
    const composer = page.locator("textarea.composer-input");
    await composer.waitFor();

    // Tabbing moves through visible, focus-indicated controls and never traps.
    // The indicator may be on the control or on a wrapper (`:focus-within`),
    // so the control and its two nearest ancestors are compared focused and
    // unfocused.
    const visited = new Set<string>();
    for (let step = 0; step < 40; step += 1) {
      await page.keyboard.press("Tab");
      const focused = await page.evaluate(() => {
        const element = document.activeElement as HTMLElement | null;
        if (!element || element === document.body) return null;
        const chain = [element, element.parentElement, element.parentElement?.parentElement];
        const look = () =>
          chain.map((node) => {
            if (!node) return "";
            const style = getComputedStyle(node);
            return [
              style.outlineStyle,
              style.outlineWidth,
              style.outlineColor,
              style.boxShadow,
              style.borderColor,
              style.backgroundColor,
            ].join("|");
          });
        const withFocus = look();
        element.blur();
        const withoutFocus = look();
        element.focus();
        const rect = element.getBoundingClientRect();
        return {
          key: `${element.tagName}:${element.getAttribute("aria-label") ?? element.textContent?.trim().slice(0, 40) ?? ""}`,
          visible: rect.width > 0 && rect.height > 0,
          indicated: withFocus.some((value, index) => value !== withoutFocus[index]),
        };
      });
      if (!focused) continue;
      expect(focused.visible, `${focused.key} is focusable but not visible`).toBe(true);
      expect(focused.indicated, `${focused.key} has no visible focus indicator`).toBe(true);
      visited.add(focused.key);
    }
    expect(visited.size).toBeGreaterThan(8);

    // The palette opens from anywhere, takes focus, and gives it back on Escape.
    await composer.focus();
    await page.keyboard.press("Control+K");
    const palette = page.locator("[cmdk-root]");
    await expect(palette).toBeVisible();
    await expect(palette.locator("input")).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(palette).toBeHidden();
    await expect(composer).toBeFocused();

    // The shortcut reference is a dialog that closes on Escape.
    await page.keyboard.press("Control+/");
    const shortcuts = page.getByRole("dialog");
    await expect(shortcuts).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(shortcuts).toBeHidden();

    // A prompt can be written and sent without the mouse.
    await composer.focus();
    await page.keyboard.type("Say hello.");
    await page.keyboard.press("Enter");
    await waitForRunToFinish(page);
    await expect(page.locator(".assistant-message").first()).toBeVisible();
    await context.close();
  });

  for (const scheme of ["light", "dark"] as const) {
    test(`links are readable in every theme with every accent, in ${scheme}`, async ({
      browser,
    }) => {
      // The stylesheets' values are checked in palette-contrast.test.ts; this
      // is what the page paints once they are all loaded, in order (B-312).
      const { context, page } = await openApp(browser, { width: 1280, height: 800 }, scheme);
      try {
        await settle(page, "/work/new");
        await page.locator("textarea.composer-input").waitFor();
        const painted = await page.evaluate(() => {
          const html = document.documentElement;
          const probe = document.body.appendChild(document.createElement("i"));
          const light = (color: string) => {
            const [r, g, b] = (color.match(/[\d.]+/g) ?? []).map((part) => {
              const share = Number(part) / 255;
              return share <= 0.04045 ? share / 12.92 : ((share + 0.055) / 1.055) ** 2.4;
            });
            return 0.2126 * r + 0.7152 * g + 0.0722 * b;
          };
          const found: { name: string; link: string; contrast: number }[] = [];
          for (const family of ["", "classic", "aurora", "forest", "sand", "mono"])
            for (const accent of ["", "blue", "violet", "teal", "amber", "rose"]) {
              if (family) html.dataset.themeFamily = family;
              else delete html.dataset.themeFamily;
              if (accent) html.dataset.accent = accent;
              else delete html.dataset.accent;
              for (const surface of ["ground", "surface", "surface-raised", "surface-subtle"]) {
                probe.style.cssText = `transition: none; color: var(--accent); background: var(--${surface})`;
                const { color, backgroundColor } = getComputedStyle(probe);
                const [high, low] = [light(color), light(backgroundColor)].sort((a, b) => b - a);
                found.push({
                  name: `${family || "flow"}, ${accent || "its own accent"}, ${surface}`,
                  link: color,
                  contrast: (high + 0.05) / (low + 0.05),
                });
              }
            }
          probe.remove();
          return found;
        });
        expect(painted).toHaveLength(6 * 6 * 4);
        // Flow and Mono, Forest and Sand, and five accents: each has its own.
        expect(new Set(painted.map((item) => item.link)).size).toBeGreaterThanOrEqual(9);
        expect(painted.filter((item) => !(item.contrast >= 4.5))).toEqual([]);
      } finally {
        await context.close();
      }
    });
  }

  test("a Windows contrast theme still shows which row is chosen", async ({ browser }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "dark");
    try {
      // Such a theme replaces every background and shadow, which was all that
      // told the chosen row of the palette from the others.
      await page.emulateMedia({ forcedColors: "active" });
      await page.goto("/work/new");
      await page.locator("textarea.composer-input").waitFor();
      await page.keyboard.press("Control+K");
      await page.locator("[cmdk-root]").waitFor();
      await page.keyboard.press("ArrowDown");
      const chosen = page.locator('[cmdk-item][aria-selected="true"]');
      await expect(chosen).toHaveCount(1);
      await expect(chosen).not.toHaveCSS("outline-style", "none");
    } finally {
      await context.close();
    }
  });

  test("the reduced-motion preference turns motion off", async ({ browser }) => {
    const { context: app, page } = await openApp(browser, { width: 1280, height: 800 }, "light");
    await page.emulateMedia({ reducedMotion: "reduce" });
    await settle(page, "/work/new");
    await page.locator("textarea.composer-input").waitFor();
    const moving = await page.evaluate(() =>
      Array.from(document.querySelectorAll<HTMLElement>("#root *"))
        .map((element) => {
          const style = getComputedStyle(element);
          const seconds = (value: string) =>
            Math.max(...value.split(",").map((part) => parseFloat(part) || 0));
          return {
            name: element.className.toString().slice(0, 60),
            transition: seconds(style.transitionDuration),
            animation: style.animationName !== "none" ? seconds(style.animationDuration) : 0,
          };
        })
        .filter((entry) => entry.transition > 0 || entry.animation > 0)
        .slice(0, 10),
    );
    expect(moving).toEqual([]);
    await app.close();
  });
});
