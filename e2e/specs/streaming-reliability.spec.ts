/** Corrected streaming audit regressions against the real application. */
import { expect, test, type Page } from "@playwright/test";
import path from "node:path";
import { mkdir, writeFile } from "node:fs/promises";
import { api, ensureSeeded, openApp, sendPrompt, waitForRunToFinish } from "../support/app";
interface Run {
  status: string;
  outcome: string | null;
  error_code: string | null;
}
interface HistoryMessage {
  role: string;
  content: string | null;
  incomplete: boolean;
}
declare global {
  interface Window {
    codeChatFrameProbe?: { samples: number[]; startedAt: number; stop: () => void };
  }
}
function workspacePath(): string {
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir) throw new Error("Run through Playwright.");
  return path.join(runDir, "workspace");
}
function sessionIdOf(page: Page): string {
  const match = /^\/(chat|coding|research)\/([^/]+)$/.exec(new URL(page.url()).pathname);
  if (!match || match[2] === "new") throw new Error(`no session id in ${page.url()}`);
  return match[2];
}
test.describe("streaming reliability", () => {
  test.beforeEach(async ({ request }) => {
    await ensureSeeded(request, workspacePath());
  });

  test("a provider-reported 20k-token fixture streams with measured frame intervals", async ({
    browser,
    request,
  }, testInfo) => {
    test.setTimeout(60_000);
    const settings = await api<Record<string, unknown> & { agent: Record<string, unknown> }>(
      request,
      "GET",
      "/settings",
    );
    await api(request, "PUT", "/settings", {
      ...settings,
      agent: { ...settings.agent, max_output_tokens: 24_000 },
    });
    await api(request, "PUT", "/providers/scripted", { max_output_tokens: 24_000 });
    const { context, page, problems } = await openApp(
      browser,
      { width: 1280, height: 800 },
      "dark",
    );
    await page.goto("/chat/new");
    await page.evaluate(() => {
      let active = true;
      let previous = performance.now();
      const samples: number[] = [];
      window.codeChatFrameProbe = {
        samples,
        startedAt: previous,
        stop: () => {
          active = false;
        },
      };
      const frame = (now: number) => {
        if (!active) return;
        samples.push(now - previous);
        previous = now;
        requestAnimationFrame(frame);
      };
      requestAnimationFrame(frame);
    });
    await sendPrompt(page, "benchmark20k");
    await waitForRunToFinish(page);
    const measured = await page.evaluate(() => {
      const probe = window.codeChatFrameProbe;
      if (!probe) throw new Error("Missing frame probe");
      probe.stop();
      const samples = [...probe.samples].sort((a, b) => a - b);
      const percentile = (value: number) =>
        samples[Math.min(samples.length - 1, Math.floor(samples.length * value))];
      const durationMs = performance.now() - probe.startedAt;
      return {
        frames: samples.length,
        durationMs,
        averageFps: (samples.length * 1000) / durationMs,
        p50Ms: percentile(0.5),
        p95Ms: percentile(0.95),
        p99Ms: percentile(0.99),
        maxMs: samples.at(-1),
      };
    });
    const { runs } = await api<{ runs: (Run & { usage: { completion_tokens: number } })[] }>(
      request,
      "GET",
      `/sessions/${sessionIdOf(page)}/runs`,
    );
    expect(runs[0].status).toBe("completed");
    expect(runs[0].usage.completion_tokens).toBe(20_000);
    const session = await api<{ history: HistoryMessage[] }>(
      request,
      "GET",
      `/sessions/${sessionIdOf(page)}`,
    );
    const answer = session.history.filter((message) => message.role === "assistant").pop();
    expect(answer?.content?.match(/token/g)).toHaveLength(20_000);
    expect(answer?.incomplete).toBe(false);
    expect(measured.frames).toBeGreaterThan(100);
    expect(measured.p95Ms).toBeLessThan(50);
    expect(problems).toEqual([]);
    const report = JSON.stringify(
      {
        fixture: "synthetic provider-reported tokens",
        completionTokens: 20_000,
        ...measured,
        applicationProblems: problems,
      },
      null,
      2,
    );
    await testInfo.attach("streaming-frame-rate.json", {
      body: Buffer.from(report),
      contentType: "application/json",
    });
    const directory = path.resolve("qa-artifacts/streaming-reliability");
    await mkdir(directory, { recursive: true });
    await writeFile(path.join(directory, "frame-rate.json"), report);
    await api(request, "PUT", "/providers/scripted", { max_output_tokens: 4_096 });
    await api(request, "PUT", "/settings", settings);
    await context.close();
  });
  test("B-009: a provider failure remains failed with its specific code", async ({
    browser,
    request,
  }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "dark");
    await page.goto("/chat/new");
    await sendPrompt(page, "Please fail now.");
    await waitForRunToFinish(page);
    const { runs } = await api<{ runs: Run[] }>(
      request,
      "GET",
      `/sessions/${sessionIdOf(page)}/runs`,
    );
    expect(runs).toHaveLength(1);
    console.log("B-009 observed run:", JSON.stringify(runs[0]));
    expect(runs[0].status).toBe("failed");
    expect(runs[0].outcome).toBe("error");
    expect(runs[0].error_code).toBe("provider_server_error");
    await context.close();
  });

  test("B-010: stopped text remains incomplete after reload", async ({ browser, request }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "dark");
    await page.goto("/chat/new");
    await sendPrompt(page, "Write a slow, long answer please.");
    await expect(page.locator(".conversation-scroll")).toContainText("word5", { timeout: 15_000 });
    await page.locator(".composer-stop").click();
    await waitForRunToFinish(page);
    const session = await api<{ history: HistoryMessage[] }>(
      request,
      "GET",
      `/sessions/${sessionIdOf(page)}`,
    );
    const assistant = session.history.filter((message) => message.role === "assistant").pop();
    console.log("B-010 stored assistant message:", JSON.stringify(assistant));
    expect(assistant?.content ?? "").toContain("word5");
    expect(assistant?.incomplete).toBe(true);
    await page.reload();
    await expect(page.locator(".conversation-scroll")).toContainText("word5");
    await expect(page.locator(".conversation-scroll")).toContainText("Incomplete answer");
    await context.close();
  });
});
