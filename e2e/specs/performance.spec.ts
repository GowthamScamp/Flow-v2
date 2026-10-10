/**
 * Phase 8.1 measurements against the real application and the scripted model.
 *
 * Records, to qa-artifacts/performance/metrics.json:
 * - startup: navigation to the landing screen being interactive;
 * - time to first token: Send clicked -> first assistant text on screen;
 * - a 200-message conversation: time to open it, scroll frame intervals, and
 *   the renderer's JS heap after scrolling it end to end (Chromium).
 *
 * The numbers are recorded, not asserted tightly: they depend on the machine.
 * The bounds below only catch order-of-magnitude regressions.
 */
import { expect, test } from "@playwright/test";
import path from "node:path";
import { mkdir, writeFile } from "node:fs/promises";
import { api, ensureSeeded, openApp, sendPrompt } from "../support/app";

function workspacePath(): string {
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir) throw new Error("Run through Playwright.");
  return path.join(runDir, "workspace");
}

function longConversation(turns: number) {
  const messages = [];
  for (let index = 0; index < turns; index += 1) {
    messages.push({
      seq: index * 2,
      parent: index === 0 ? null : index * 2 - 1,
      role: "user",
      content: `Question ${index + 1}: how does part ${index + 1} of the system work?`,
    });
    messages.push({
      seq: index * 2 + 1,
      parent: index * 2,
      role: "assistant",
      content:
        `## Part ${index + 1}\n\nIt works in three steps:\n\n` +
        "1. Read the input.\n2. Transform it.\n3. Write the result.\n\n" +
        "```python\ndef step(value):\n    return value * 2\n```\n\n" +
        "That is all there is to it. ".repeat(12),
    });
  }
  return {
    format: "open-friday/1",
    exported_at: Date.now() / 1000,
    session: { title: "Performance: 200 messages", mode: "chat" },
    active_leaf: turns * 2 - 1,
    messages,
  };
}

test.describe("performance", () => {
  test.beforeEach(async ({ request }) => {
    await ensureSeeded(request, workspacePath());
  });

  test("startup, first token and a 200-message conversation", async ({
    browser,
    request,
  }, testInfo) => {
    test.setTimeout(180_000);
    const metrics: Record<string, unknown> = { recorded_at: new Date().toISOString() };

    // -- startup ---------------------------------------------------------------
    const { context, page, problems } = await openApp(
      browser,
      { width: 1280, height: 800 },
      "dark",
    );
    const started = Date.now();
    await page.goto("/");
    await expect(page.getByRole("main")).toBeVisible();
    metrics.startup_ms = Date.now() - started;
    metrics.navigation = await page.evaluate(() => {
      const [entry] = performance.getEntriesByType("navigation") as PerformanceNavigationTiming[];
      return entry
        ? {
            dom_content_loaded_ms: Math.round(entry.domContentLoadedEventEnd),
            load_ms: Math.round(entry.loadEventEnd),
          }
        : null;
    });

    // -- time to first token ------------------------------------------------------
    await page.goto("/chat/new");
    const sent = Date.now();
    await sendPrompt(page, "Say hello.");
    await page.locator(".assistant-message").first().waitFor();
    metrics.time_to_first_token_ms = Date.now() - sent;

    // -- a 200-message conversation ----------------------------------------------------
    const imported = await api<{ id?: string; session_id?: string }>(
      request,
      "POST",
      "/sessions/import",
      { document: longConversation(100) },
    );
    const sessionId = imported.id ?? imported.session_id;
    expect(sessionId).toBeTruthy();
    const opening = Date.now();
    await page.goto(`/chat/${sessionId}`);
    await page.getByText("Question 100:", { exact: false }).waitFor({ timeout: 30_000 });
    metrics.open_200_messages_ms = Date.now() - opening;

    metrics.scroll = await page.evaluate(async () => {
      const scroller = document.querySelector(".conversation-scroll");
      if (!scroller) return null;
      const intervals: number[] = [];
      let previous = performance.now();
      let active = true;
      const frame = (now: number) => {
        if (!active) return;
        intervals.push(now - previous);
        previous = now;
        requestAnimationFrame(frame);
      };
      requestAnimationFrame(frame);
      for (let step = 0; step < 60; step += 1) {
        scroller.scrollTop = (scroller.scrollHeight * (60 - step)) / 60;
        await new Promise((resolve) => requestAnimationFrame(() => resolve(null)));
      }
      for (let step = 0; step < 60; step += 1) {
        scroller.scrollTop = (scroller.scrollHeight * step) / 60;
        await new Promise((resolve) => requestAnimationFrame(() => resolve(null)));
      }
      active = false;
      const sorted = [...intervals].sort((a, b) => a - b);
      const at = (q: number) => sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * q))];
      return {
        frames: intervals.length,
        p50_ms: Math.round(at(0.5) * 10) / 10,
        p95_ms: Math.round(at(0.95) * 10) / 10,
        max_ms: Math.round(sorted[sorted.length - 1] * 10) / 10,
        rendered_rows: document.querySelectorAll(".virtual-transcript-row").length,
      };
    });
    metrics.heap = await page.evaluate(() => {
      const memory = (
        performance as Performance & {
          memory?: { usedJSHeapSize: number; totalJSHeapSize: number };
        }
      ).memory;
      return memory
        ? {
            used_mb: Math.round((memory.usedJSHeapSize / 1024 / 1024) * 10) / 10,
            total_mb: Math.round((memory.totalJSHeapSize / 1024 / 1024) * 10) / 10,
          }
        : null;
    });

    const out = path.resolve(__dirname, "..", "..", "qa-artifacts", "performance");
    await mkdir(out, { recursive: true });
    await writeFile(path.join(out, "metrics.json"), JSON.stringify(metrics, null, 2));
    await testInfo.attach("metrics", {
      body: JSON.stringify(metrics, null, 2),
      contentType: "application/json",
    });

    // Order-of-magnitude guards only.
    expect(metrics.startup_ms as number).toBeLessThan(15_000);
    expect(metrics.time_to_first_token_ms as number).toBeLessThan(15_000);
    expect(metrics.open_200_messages_ms as number).toBeLessThan(20_000);
    const scroll = metrics.scroll as { rendered_rows: number } | null;
    // The transcript is virtualized: far fewer rows mounted than messages.
    expect(scroll?.rendered_rows ?? 0).toBeLessThan(80);
    expect(problems.filter((problem) => problem.kind === "pageerror")).toEqual([]);
    await context.close();
  });
});
