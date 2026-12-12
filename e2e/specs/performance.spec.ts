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
    format: "flow/1",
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
    await page.goto("/work/new");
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
    await page.goto(`/work/${sessionId}`);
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

  test("the code map at its node cap: index time and frame rate", async ({ browser, request }) => {
    test.setTimeout(600_000);
    // 3,000 modules in 30 packages, each importing and calling into two
    // others: more files than the map draws at once, so it renders its cap.
    const repo = path.join(path.dirname(workspacePath()), "synthetic-repo");
    for (let pkg = 0; pkg < 30; pkg += 1) {
      const dir = path.join(repo, `pkg${pkg}`);
      await mkdir(dir, { recursive: true });
      await writeFile(path.join(dir, "__init__.py"), "");
      for (let mod = 0; mod < 100; mod += 1) {
        const a = `pkg${(pkg + 1) % 30}.m${(mod + 7) % 100}`;
        const b = `pkg${(pkg + 13) % 30}.m${(mod + 31) % 100}`;
        await writeFile(
          path.join(dir, `m${mod}.py`),
          `from ${a} import work as first\nfrom ${b} import work as second\n\n\n` +
            `def work(value: int) -> int:\n    return value + 1\n\n\n` +
            `def combine(value: int) -> int:\n    return first(value) + second(value)\n`,
        );
      }
    }
    await api(request, "POST", "/workspaces", {
      id: "synthetic",
      name: "synthetic",
      path: repo,
      permission_mode: "supervised",
    }).catch(() => undefined);
    const started = Date.now();
    await api(request, "POST", "/workspaces/synthetic/codegraph/build").catch(() => undefined);
    await expect
      .poll(
        async () =>
          (await api<{ state: string }>(request, "GET", "/workspaces/synthetic/codegraph/status"))
            .state,
        { timeout: 300_000, intervals: [2_000] },
      )
      .toBe("ready");
    const indexMs = Date.now() - started;
    const status = await api<{ files?: number; symbols?: number; edges?: number }>(
      request,
      "GET",
      "/workspaces/synthetic/codegraph/status",
    );
    const view = await api<{ nodes: unknown[]; edges: unknown[] }>(
      request,
      "GET",
      "/workspaces/synthetic/codegraph/view?level=files",
    );

    const session = await api<{ id: string }>(request, "POST", "/sessions", {
      mode: "coding",
      title: "Code map frame rate",
      workspace_id: "synthetic",
    });
    const { context, page, problems } = await openApp(
      browser,
      { width: 1600, height: 1000 },
      "dark",
    );
    await page.goto(`/coding/${session.id}`);
    await page.locator("textarea.composer-input").waitFor();
    const tabs = page.getByRole("tablist", { name: "Artifact views" });
    if (!(await tabs.isVisible().catch(() => false))) {
      await page.getByRole("button", { name: "Toggle artifact panel" }).click();
    }
    await tabs.getByRole("tab", { name: /^Graph/ }).click();
    const canvas = page.locator(".artifact-panel canvas").first();
    await canvas.waitFor({ timeout: 60_000 });
    // A repository this size opens on Areas, a couple of dozen dots. The cap is
    // at the Files level, and that is the map being measured here.
    const levels = page.getByRole("group", { name: "Zoom level" });
    await levels.getByRole("button", { name: "Files" }).click();
    await page.getByRole("list", { name: /^Files \(/ }).waitFor({ timeout: 60_000 });
    // Layout runs in a worker; give it time to settle before measuring.
    await page.waitForTimeout(5_000);

    const box = await canvas.boundingBox();
    if (!box) throw new Error("the map has no canvas");
    const sampling = page.evaluate(
      () =>
        new Promise<number[]>((resolve) => {
          const intervals: number[] = [];
          let previous = performance.now();
          const end = previous + 6_000;
          const frame = (now: number) => {
            intervals.push(now - previous);
            previous = now;
            if (now < end) requestAnimationFrame(frame);
            else resolve(intervals);
          };
          requestAnimationFrame(frame);
        }),
    );
    // Pan and zoom continuously while frames are sampled.
    const cx = box.x + box.width / 2;
    const cy = box.y + box.height / 2;
    for (let round = 0; round < 3; round += 1) {
      await page.mouse.move(cx, cy);
      await page.mouse.down();
      await page.mouse.move(cx + 200, cy + 120, { steps: 25 });
      await page.mouse.move(cx - 150, cy - 80, { steps: 25 });
      await page.mouse.up();
      await page.mouse.wheel(0, -400);
      await page.mouse.wheel(0, 400);
    }
    const intervals = (await sampling).slice(1).sort((a, b) => a - b);

    // The labels layer is a plain 2D canvas, unlike the WebGL ones, and a selected
    // node's label is forced, so a map that can be seen has something on it.
    const labelPixels = () =>
      page.evaluate(() => {
        const layer = document.querySelector<HTMLCanvasElement>(".cg-canvas canvas.sigma-labels");
        const context = layer?.getContext("2d");
        if (!layer || !context) throw new Error("the map has no labels layer");
        const { data } = context.getImageData(0, 0, layer.width, layer.height);
        let painted = 0;
        for (let index = 3; index < data.length; index += 4) if (data[index] > 0) painted += 1;
        return painted;
      });

    // B-146: selecting a node on a map this size sent the camera off the map, and
    // it stayed blank until "Fit".
    await page.locator(".cg-node-list button").first().click();
    await page.waitForTimeout(1_500);
    expect(await labelPixels(), "the map is blank after selecting a node").toBeGreaterThan(50);

    // A small map stays framed on selection, but one dragged off screen comes back,
    // or what was just selected could not be seen.
    await levels.getByRole("button", { name: "Areas" }).click();
    await page.getByRole("list", { name: /^Areas \(/ }).waitFor({ timeout: 60_000 });
    await page.waitForTimeout(2_000);
    expect(await labelPixels(), "the areas are drawn").toBeGreaterThan(50);
    await page.mouse.move(cx, cy);
    await page.mouse.down();
    await page.mouse.move(cx - box.width, cy - box.height, { steps: 20 });
    await page.mouse.up();
    await page.waitForTimeout(1_500);
    expect(await labelPixels(), "the map was dragged off screen").toBe(0);
    await page.locator(".cg-node-list button").first().click();
    await page.waitForTimeout(1_500);
    expect(await labelPixels(), "the map came back for the selection").toBeGreaterThan(50);

    const at = (q: number) =>
      intervals[Math.min(intervals.length - 1, Math.floor(intervals.length * q))];
    const map = {
      index_ms: indexMs,
      files: status.files,
      symbols: status.symbols,
      edges: status.edges,
      drawn_nodes: view.nodes.length,
      drawn_edges: view.edges.length,
      frames: intervals.length,
      frame_p50_ms: Math.round(at(0.5) * 10) / 10,
      frame_p95_ms: Math.round(at(0.95) * 10) / 10,
      fps_median: Math.round((1000 / at(0.5)) * 10) / 10,
      renderer: "headless Chromium (software WebGL)",
    };
    const out = path.resolve(__dirname, "..", "..", "qa-artifacts", "performance");
    await mkdir(out, { recursive: true });
    await writeFile(path.join(out, "code-map.json"), JSON.stringify(map, null, 2));
    await test.info().attach("code-map", {
      body: JSON.stringify(map, null, 2),
      contentType: "application/json",
    });

    expect(map.drawn_nodes).toBeGreaterThanOrEqual(1_000);
    expect(problems.filter((problem) => problem.kind === "pageerror")).toEqual([]);
    await context.close();
  });
});
