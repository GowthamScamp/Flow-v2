/**
 * Screenshot and console audit (overhaul spec, Phase 0 step 4).
 *
 * Visits every screen at 360, 768, 1280 and 1920 px in light and dark, saving
 * a screenshot of each to qa-artifacts/<AUDIT_LABEL>/<width>-<scheme>/ and every
 * console error/warning, page error and failed request to report.json beside
 * them. A screen that cannot be reached is recorded with its error rather than
 * aborting the pass: this is an audit, and the failure is itself a finding.
 * Content that runs past the window's right edge is the one finding that fails
 * the test (B-036, B-039): at 360px it is cut off with no way to reach it.
 *
 * Each size runs as its own test and writes its own report, so one failed size
 * does not cost the others. The seeded conversations are kept in the run
 * directory, because Playwright starts a fresh worker after a failed test.
 */
import { expect, test, type Page } from "@playwright/test";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import {
  api,
  openApp,
  openPanelTab,
  seedConfiguration,
  sendPrompt,
  turnOnThinking,
  waitForRunToFinish,
  type AppPage,
  type Problem,
  type Scheme,
} from "../support/app";

const LABEL = process.env.AUDIT_LABEL ?? "before";
const OUT = path.resolve(__dirname, "..", "..", "qa-artifacts", LABEL);
const SIZES = [
  { width: 360, height: 740 },
  { width: 768, height: 1024 },
  { width: 1280, height: 800 },
  { width: 1920, height: 1080 },
] as const;
const SCHEMES: readonly Scheme[] = ["light", "dark"];
const SETTINGS = [
  "providers",
  "workspaces",
  "permissions",
  "research",
  "code-graph",
  "memory",
  "agent",
  "chat",
  "usage",
  "appearance",
  "shortcuts",
  "privacy",
  "desktop",
  "diagnostics",
  "audit",
] as const;

interface ScreenRecord {
  combo: string;
  screen: string;
  url: string;
  problems: Problem[];
  error?: string;
}

interface Sessions {
  chat: string;
  coding: string;
  research: string;
}

function runDir(): string {
  const dir = process.env.E2E_RUN_DIR;
  if (!dir) throw new Error("E2E_RUN_DIR is set by playwright.config.ts; run through Playwright.");
  return dir;
}

const sessionsFile = () => path.join(runDir(), "audit-sessions.json");

function seededSessions(): Sessions {
  if (!existsSync(sessionsFile()))
    throw new Error("the seed test has not created the conversations");
  return JSON.parse(readFileSync(sessionsFile(), "utf8")) as Sessions;
}

/**
 * Visible elements that stick out past the right edge of the window with no
 * scrolling or clipping container of their own -- so the window itself cuts
 * them off. Code blocks and tables scroll inside their own box and are fine.
 */
async function horizontalOverflow(page: Page): Promise<string[]> {
  // Measure at rest: the settings drawer slides in from 18px past the edge, and
  // a busy main thread can hold that first frame past the settle wait.
  await page.evaluate(() =>
    Promise.race([
      Promise.all(
        document
          .getAnimations()
          .filter((animation) => animation.effect?.getComputedTiming().endTime !== Infinity)
          .map((animation) => animation.finished.catch(() => undefined)),
      ),
      new Promise((resolve) => setTimeout(resolve, 2_000)),
    ]),
  );
  return page.evaluate(() => {
    const width = window.innerWidth;
    const found: string[] = [];
    const root = document.documentElement;
    if (root.scrollWidth > width + 1) found.push(`the page is ${root.scrollWidth}px wide`);
    for (const element of Array.from(document.body.querySelectorAll<HTMLElement>("*"))) {
      const box = element.getBoundingClientRect();
      if (!box.width || !box.height || box.right <= width + 1 || box.left >= width) continue;
      if (getComputedStyle(element).visibility === "hidden") continue;
      let contained = false;
      for (let parent = element.parentElement; parent && parent !== document.body;) {
        if (getComputedStyle(parent).overflowX !== "visible") {
          contained = true;
          break;
        }
        parent = parent.parentElement;
      }
      if (contained) continue;
      const name =
        element.className && typeof element.className === "string"
          ? `.${element.className.trim().split(/\s+/).join(".")}`
          : "";
      found.push(`${element.tagName.toLowerCase()}${name} ends at ${Math.round(box.right)}px`);
      if (found.length >= 5) break;
    }
    return found;
  });
}

class Recorder {
  readonly records: ScreenRecord[] = [];

  constructor(
    private readonly app: AppPage,
    private readonly combo: string,
  ) {}

  async shot(screen: string, act: () => Promise<void>): Promise<void> {
    const before = this.app.problems.length;
    let error: string | undefined;
    try {
      await act();
      await this.app.page.waitForTimeout(700);
    } catch (caught) {
      error = caught instanceof Error ? caught.message.split("\n")[0] : String(caught);
    }
    const overflow = await horizontalOverflow(this.app.page).catch(() => []);
    for (const text of overflow) this.app.problems.push({ kind: "layout.overflow", text });
    const dir = path.join(OUT, this.combo);
    mkdirSync(dir, { recursive: true });
    await this.app.page
      .screenshot({ path: path.join(dir, `${screen}.png`) })
      .catch(() => undefined);
    this.records.push({
      combo: this.combo,
      screen,
      url: this.app.page.url(),
      problems: this.app.problems.slice(before),
      error,
    });
  }

  /** Fail on any screen that had content past the window's edge. */
  expectNoOverflow(): void {
    const overflowing = this.records.flatMap((record) =>
      record.problems
        .filter((problem) => problem.kind === "layout.overflow")
        .map((problem) => `${record.screen}: ${problem.text}`),
    );
    expect(overflowing).toEqual([]);
  }

  /** Fail on a screen that was never reached: its picture shows something else. */
  expectEveryScreenReached(): void {
    const missed = this.records.flatMap((record) =>
      record.error ? [`${record.screen}: ${record.error}`] : [],
    );
    expect(missed).toEqual([]);
  }

  save(name = "report.json"): void {
    const dir = path.join(OUT, this.combo);
    mkdirSync(dir, { recursive: true });
    writeFileSync(path.join(dir, name), JSON.stringify(this.records, null, 2));
  }
}

async function settle(page: Page, route: string): Promise<void> {
  await page.goto(route);
  await page.locator("#root *").first().waitFor();
}

test.describe("screenshot and console audit", () => {
  for (const size of SIZES) {
    for (const scheme of SCHEMES) {
      test(`onboarding at ${size.width}px ${scheme}`, async ({ browser, request }) => {
        const combo = `${size.width}-${scheme}`;
        // Earlier specs have finished setup by now on this shared server, and then
        // this picture would be the home page, as it was until B-181.
        const settings = await api<Record<string, unknown>>(request, "GET", "/settings");
        await api(request, "PUT", "/settings", { ...settings, onboarding_completed: false });
        try {
          const app = await openApp(browser, size, scheme);
          const recorder = new Recorder(app, combo);
          await recorder.shot("00-onboarding", async () => {
            await settle(app.page, "/");
            await app.page.locator(".onboarding-card").waitFor();
          });
          recorder.save("report-onboarding.json");
          await app.context.close();
          recorder.expectNoOverflow();
          recorder.expectEveryScreenReached();
        } finally {
          await api(request, "PUT", "/settings", settings);
        }
      });
    }
  }

  test("seed a provider, a workspace, search and one conversation per mode", async ({
    browser,
    request,
  }) => {
    test.setTimeout(300_000);
    if (existsSync(sessionsFile())) return;
    await seedConfiguration(request, path.join(runDir(), "workspace"));
    const app = await openApp(browser, { width: 1280, height: 800 }, "dark");
    const page = app.page;

    await settle(page, "/work/new");
    await turnOnThinking(page);
    await sendPrompt(page, "Give me a structured overview, and think it through first.");
    await waitForRunToFinish(page);
    const chat = page.url();

    await settle(page, "/coding/new");
    await sendPrompt(page, "Explore this project, then edit the greeting to include the name.");
    const approval = page.getByRole("dialog");
    await approval.waitFor({ timeout: 30_000 });
    await approval.getByRole("button", { name: "Approve", exact: true }).click();
    await waitForRunToFinish(page);
    const coding = page.url();

    await settle(page, "/work/new?research=1");
    // Research starts at once: asking is the consent to search and read
    // the web for this run.
    await sendPrompt(page, "What is example.com used for?");
    await waitForRunToFinish(page, 120_000);
    const research = page.url();

    writeFileSync(
      sessionsFile(),
      JSON.stringify({ chat, coding, research } satisfies Sessions, null, 2),
    );
    await app.context.close();
  });

  for (const size of SIZES) {
    for (const scheme of SCHEMES) {
      test(`screens at ${size.width}px ${scheme}`, async ({ browser }) => {
        test.setTimeout(480_000);
        const sessions = seededSessions();
        const combo = `${size.width}-${scheme}`;
        const app = await openApp(browser, size, scheme);
        const page = app.page;
        const recorder = new Recorder(app, combo);
        const shot = (screen: string, act: () => Promise<void>) => recorder.shot(screen, act);

        try {
          // `/` and the two mode routes open a new task: there is no opening
          // page or mode home (2026-12-20).
          await shot("01-new-task", () => settle(page, "/"));
          await shot("02-new-work-task", () => settle(page, "/work"));
          await shot("03-new-code-session", () => settle(page, "/coding"));
          await shot("04-all-tasks", async () => {
            await settle(page, "/work/new?view=tasks");
            await page.getByRole("heading", { name: "All tasks" }).waitFor();
          });

          await shot("05-chat-conversation", async () => {
            await settle(page, sessions.chat);
            await page.locator(".markdown-message").first().waitFor();
          });
          await shot("06-chat-in-use", () => openPanelTab(page, "In use"));

          // Each conversation is shot once its history is on screen, not while
          // it is still connecting.
          await shot("07-coding-conversation", async () => {
            await settle(page, sessions.coding);
            await page.locator(".user-message").first().waitFor();
          });
          for (const [index, tab] of ["Steps", "Files", "Changes", "Graph", "In use"].entries()) {
            const slug = tab.toLowerCase().replace(" ", "-");
            await shot(`${String(8 + index).padStart(2, "0")}-coding-${slug}`, () =>
              openPanelTab(page, tab),
            );
          }

          await shot("13-research-conversation", async () => {
            await settle(page, sessions.research);
            await page.locator(".user-message").first().waitFor();
          });
          await shot("14-research-sources", () => openPanelTab(page, "Sources"));
          await shot("15-research-report", () => openPanelTab(page, "Report"));

          for (const [index, section] of SETTINGS.entries()) {
            await shot(`${20 + index}-settings-${section}`, async () => {
              await settle(page, `/?settings=${section}`);
              await page.locator(".settings-content").waitFor();
            });
          }

          await shot("40-command-palette", async () => {
            await settle(page, sessions.chat);
            await page.locator("textarea.composer-input").waitFor();
            await page.keyboard.press("Control+K");
            await page.locator("[cmdk-root]").waitFor();
          });

          await shot("41-streaming", async () => {
            await settle(page, "/work/new");
            await sendPrompt(page, "Write a slow, long answer please.");
            await page.locator(".composer-stop").waitFor();
            await page.waitForTimeout(2_000);
          });
          // At narrow widths an open side panel can cover the Stop button; that is
          // recorded by the screenshot, and the run still ends on its own.
          await page
            .locator(".composer-stop")
            .click({ timeout: 5_000 })
            .catch(() => undefined);
          await waitForRunToFinish(page, 60_000).catch(() => undefined);
          await shot("42-stopped", () => page.waitForTimeout(300));

          await shot("43-approval", async () => {
            await settle(page, "/coding/new");
            await sendPrompt(page, "Please write a short note.");
            await page.getByRole("dialog").waitFor({ timeout: 30_000 });
          });
          // Each diff section has a Reject of its own, so this names the dialog's.
          // Left unanswered, the run keeps the folder for ten minutes (B-180).
          await page.locator(".approval-reject").click({ timeout: 5_000 });
          await waitForRunToFinish(page, 60_000);

          await shot("44-error", async () => {
            await settle(page, "/work/new");
            await sendPrompt(page, "Please fail now.");
            await waitForRunToFinish(page);
          });
        } finally {
          recorder.save();
          await app.context.close();
        }
        recorder.expectNoOverflow();
        recorder.expectEveryScreenReached();
      });
    }
  }
});
