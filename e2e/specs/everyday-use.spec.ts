/**
 * What a long-time user does that a fresh install never shows: a history longer
 * than one page, a model that went away, moving between tasks while one works,
 * driving the composer from the keyboard, and typing, files and a shell that
 * must not be lost.
 */
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import path from "node:path";
import { LLM_BASE_URL } from "../support/ports";
import {
  api,
  ensureSeeded,
  openApp,
  openPanelTab,
  sendPrompt,
  waitForRunToFinish,
} from "../support/app";

function workspacePath(): string {
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir) throw new Error("Run through Playwright.");
  return path.join(runDir, "workspace");
}

function sessionIdOf(page: Page): string {
  const match = /^\/(work|coding)\/([^/]+)$/.exec(new URL(page.url()).pathname);
  if (!match || match[2] === "new") throw new Error(`no session id in ${page.url()}`);
  return match[2];
}

const WIDE = { width: 1280, height: 800 };
const conversation = (page: Page) => page.locator(".conversation-scroll");
const composer = (page: Page) => page.locator("textarea.composer-input");

/** The palette's own search box: All tasks has one named much the same. */
const paletteSearch = (page: Page) => page.getByPlaceholder(/^Search tasks, folders/);

/** Ctrl+K, once the screen that listens for it is up. */
async function openPalette(page: Page): Promise<void> {
  await composer(page).or(page.locator(".task-list-page")).first().waitFor();
  await page.keyboard.press("Control+K");
  await paletteSearch(page).waitFor();
}

/** Titled tasks with nothing in them, newer than everything before them. */
async function addTasks(request: APIRequestContext, count: number): Promise<string[]> {
  const ids: string[] = [];
  for (let index = 0; index < count; index += 1) {
    const created = await api<{ id: string }>(request, "POST", "/sessions", {
      mode: "work",
      title: `Filler task ${index + 1}`,
    });
    ids.push(created.id);
  }
  return ids;
}

async function removeTasks(request: APIRequestContext, ids: string[]): Promise<void> {
  for (const id of ids) await api(request, "DELETE", `/sessions/${id}`).catch(() => undefined);
}

test.beforeEach(async ({ request }) => {
  await ensureSeeded(request, workspacePath());
});

test.describe("a long history", () => {
  test("a task older than the newest 50 opens, is listed, and is found", async ({
    browser,
    request,
  }) => {
    const { context, page } = await openApp(browser, WIDE, "light");
    let filler: string[] = [];
    try {
      await page.goto("/work/new");
      await sendPrompt(page, "echo the quarterly heron survey");
      await expect(conversation(page)).toContainText("Heard: echo the quarterly heron survey");
      await waitForRunToFinish(page);
      const id = sessionIdOf(page);
      await api(request, "PATCH", `/sessions/${id}`, { title: "Quarterly heron survey" });
      filler = await addTasks(request, 60);

      // Opened by its address.
      await page.goto(`/work/${id}`);
      await expect(conversation(page)).toContainText("Heard: echo the quarterly heron survey");

      // In All tasks, all of them.
      await page.goto("/work/new?view=tasks");
      const list = page.locator(".task-list-rows");
      await expect(list).toContainText("Filler task 60");
      await expect(list).toContainText("Quarterly heron survey");

      // Found from the palette, and opened from there.
      await openPalette(page);
      await paletteSearch(page).fill("heron");
      const hit = page.getByRole("option", { name: /Quarterly heron survey/ });
      await expect(hit).toBeVisible();
      await hit.click();
      await expect(page).toHaveURL(new RegExp(`/work/${id}`));
      await expect(conversation(page)).toContainText("Heard: echo the quarterly heron survey");
    } finally {
      await removeTasks(request, filler);
      await context.close();
    }
  });
});

test.describe("a model that is not there", () => {
  test("a task whose model was removed can be read, and carries on with the current one", async ({
    browser,
    request,
  }) => {
    await api(request, "POST", "/providers", {
      id: "leaving",
      name: "Leaving model",
      kind: "ollama",
      base_url: LLM_BASE_URL,
      model: "fake-model",
    });
    await api(request, "POST", "/providers/leaving/test");
    const { context, page } = await openApp(browser, WIDE, "light");
    try {
      const created = await api<{ id: string }>(request, "POST", "/sessions", {
        mode: "work",
        title: "Made with another model",
        provider_id: "leaving",
      });
      await page.goto(`/work/${created.id}`);
      await sendPrompt(page, "echo keep this answer");
      await expect(conversation(page)).toContainText("Heard: echo keep this answer");
      await waitForRunToFinish(page);

      await api(request, "DELETE", "/providers/leaving");
      await page.reload();
      await expect(conversation(page)).toContainText("Heard: echo keep this answer");
      await page.getByRole("button", { name: "Use the current model" }).click();
      await expect(page.getByRole("button", { name: "Use the current model" })).toHaveCount(0);
      await sendPrompt(page, "echo and carry on");
      await expect(conversation(page)).toContainText("Heard: echo and carry on");
    } finally {
      await api(request, "DELETE", "/providers/leaving").catch(() => undefined);
      await context.close();
    }
  });
});

test.describe("more than one task at once", () => {
  test("another task opens from Recents while one works, which is still working on return", async ({
    browser,
  }) => {
    const { context, page } = await openApp(browser, WIDE, "light");
    try {
      await page.goto("/work/new");
      await sendPrompt(page, "echo the other task");
      await expect(conversation(page)).toContainText("Heard: echo the other task");
      await waitForRunToFinish(page);
      const other = sessionIdOf(page);

      await page.keyboard.press("Control+N");
      // About half a minute of answer: still going through everything below.
      await sendPrompt(page, "Write a slow, long answer please.");
      await expect(conversation(page)).toContainText("word5");
      const working = sessionIdOf(page);

      const row = page.locator(".session-row:not(.active) .session-open").first();
      await expect(row).toBeEnabled({ timeout: 1_000 });
      await row.click();
      await expect(page).toHaveURL(new RegExp(`/work/${other}`));
      await expect(conversation(page)).toContainText("Heard: echo the other task");
      // This one is idle and shows nothing of the other.
      await expect(page.locator(".composer-stop")).toHaveCount(0);
      await expect(conversation(page)).not.toContainText("word5");
      await expect(page.locator(".session-row.running")).toContainText("Working");

      await page.locator(".session-row.running .session-open").click();
      await expect(page).toHaveURL(new RegExp(`/work/${working}`));
      await expect(page.locator(".composer-stop")).toBeVisible();
      await expect(conversation(page)).toContainText("Write a slow, long answer please.");
      await expect(conversation(page)).toContainText("word5");
      const soFar = (await conversation(page).innerText()).length;
      await expect
        .poll(async () => (await conversation(page).innerText()).length)
        .toBeGreaterThan(soFar);

      await page.locator(".composer-stop").click();
      await waitForRunToFinish(page);
      await expect(page.locator(".conversation-error")).toHaveCount(0);
    } finally {
      await context.close();
    }
  });
});

test.describe("a task that is not on screen", () => {
  test("says Needs you in Recents while it waits, and is answered on return", async ({
    browser,
  }) => {
    const { context, page } = await openApp(browser, WIDE, "light");
    const review = page.getByRole("dialog", { name: "Review the agent's proposed change" });
    try {
      await page.goto("/coding/new");
      await sendPrompt(page, "Explore this project, then write a short note.");
      await review.waitFor({ timeout: 30_000 });
      const waiting = sessionIdOf(page);

      // Away from it: the run goes on waiting in the background.
      await page.goto("/coding/new");
      await expect(review).toHaveCount(0);
      const row = page.locator(".session-row.running").first();
      await expect(row).toContainText("Needs you");

      await row.locator(".session-open").click();
      await expect(page).toHaveURL(new RegExp(`/coding/${waiting}$`));
      await review.getByRole("button", { name: "Approve", exact: true }).click();
      await waitForRunToFinish(page);
      await expect(review).toHaveCount(0);
      await expect(page.locator(".session-row.active")).not.toContainText("Needs you");
    } finally {
      // Left unanswered it would hold the folder for ten minutes.
      if (await review.isVisible()) await review.locator(".approval-reject").click();
      await context.close();
    }
  });

  test("says when it is done, with a way to it, and Task Center opens it too", async ({
    browser,
  }) => {
    const { context, page } = await openApp(browser, WIDE, "light");
    try {
      await page.goto("/work/new");
      await sendPrompt(page, "Pause briefly, then answer.");
      await expect(conversation(page)).toContainText("beat2");
      const working = sessionIdOf(page);
      await page.keyboard.press("Control+N");
      await expect(page).toHaveURL(/\/work\/new$/);

      const news = page.getByRole("region", { name: "Notifications" });
      await expect(news).toContainText("is done", { timeout: 30_000 });
      await news.getByRole("button", { name: "Open", exact: true }).click();
      await expect(page).toHaveURL(new RegExp(`/work/${working}$`));
      await expect(conversation(page)).toContainText("beat29");

      await page.keyboard.press("Control+N");
      await expect(page).toHaveURL(/\/work\/new$/);
      await page.getByRole("button", { name: "Open Task Center" }).click();
      const center = page.locator(".task-center");
      await center.locator(".task-open").first().click();
      await expect(page).toHaveURL(new RegExp(`/work/${working}$`));
      await expect(center).toHaveCount(0);
    } finally {
      await context.close();
    }
  });
});

test.describe("the composer from the keyboard", () => {
  test("/ commands narrow as you type, and Enter completes the chosen one", async ({ browser }) => {
    const { context, page } = await openApp(browser, WIDE, "light");
    try {
      await page.goto("/coding/new");
      const box = composer(page);
      await box.click();
      await page.keyboard.type("/");
      const menu = page.getByRole("listbox", { name: "Slash commands" });
      const options = menu.getByRole("option");
      expect(await options.count()).toBeGreaterThan(5);
      await expect(options.first()).toHaveAttribute("aria-selected", "true");
      await page.keyboard.press("ArrowDown");
      await expect(options.nth(1)).toHaveAttribute("aria-selected", "true");
      await page.keyboard.type("re");
      await expect(menu.getByRole("option")).toHaveCount(1);
      await page.keyboard.press("Enter");
      await expect(box).toHaveValue("/review ");
      await expect(page).toHaveURL(/\/coding\/new/);
    } finally {
      await context.close();
    }
  });

  test("a Code session starts in the approval mode chosen before its first message", async ({
    browser,
    request,
  }) => {
    const { context, page } = await openApp(browser, WIDE, "light");
    try {
      await page.goto("/coding/new");
      const picker = page.getByRole("combobox", { name: "How the agent may act" });
      await picker.selectOption("strict");
      await sendPrompt(page, "Read the project.");
      await waitForRunToFinish(page);
      const session = await api<{ permission: { mode: string } | null }>(
        request,
        "GET",
        `/sessions/${sessionIdOf(page)}`,
      );
      expect(session.permission?.mode).toBe("strict");
      await expect(picker).toHaveValue("strict");
    } finally {
      await context.close();
    }
  });

  test("the palette in Work offers only what Work has", async ({ browser }) => {
    const { context, page } = await openApp(browser, WIDE, "light");
    try {
      await page.goto("/work/new");
      await openPalette(page);
      await expect(page.getByRole("option", { name: "Show the steps" })).toHaveCount(1);
      for (const name of [
        "Browse project files",
        "Review changed files",
        "Open the code graph",
        "Toggle terminal and problems",
      ]) {
        await expect(page.getByRole("option", { name })).toHaveCount(0);
      }
      await paletteSearch(page).fill("connectors");
      await expect(page.getByRole("option", { name: /Settings: Apps & connectors/ })).toBeVisible();
    } finally {
      await context.close();
    }
  });
});

test.describe("what was typed stays typed", () => {
  test("a question survives turning Research on, and off again", async ({ browser }) => {
    const { context, page } = await openApp(browser, WIDE, "light");
    try {
      await page.goto("/work/new");
      await composer(page).fill("How fast do glaciers move?");
      const choose = async (depth: string) => {
        await page.getByRole("button", { name: "Add files and options" }).click();
        const research = page.getByRole("group", { name: "Research", exact: true });
        await research.getByRole("button", { name: depth, exact: true }).click();
      };
      await choose("Standard");
      await expect(page).toHaveURL(/\/work\/new\?research=1/);
      await expect(composer(page)).toHaveValue("How fast do glaciers move?");
      await choose("Off");
      await expect(page).toHaveURL(/\/work\/new$/);
      await expect(composer(page)).toHaveValue("How fast do glaciers move?");
    } finally {
      await context.close();
    }
  });

  test("a file attached to one task stays with that task", async ({ browser }) => {
    const { context, page } = await openApp(browser, WIDE, "light");
    try {
      await page.goto("/work/new");
      await composer(page).waitFor();
      await page
        .locator('input[type="file"][aria-label="Attach files"]')
        .setInputFiles([
          { name: "for-this-task.txt", mimeType: "text/plain", buffer: Buffer.from("Notes.") },
        ]);
      const strip = page.locator(".attachment-strip");
      await expect(strip).toContainText("for-this-task.txt");
      // Attaching is what created the task, so it has an address to go back to.
      await expect(page).not.toHaveURL(/\/new$/);

      await page.keyboard.press("Control+N");
      await expect(page).toHaveURL(/\/work\/new$/);
      await expect(page.getByText("for-this-task.txt")).toHaveCount(0);

      await page.goBack();
      await expect(strip).toContainText("for-this-task.txt");
    } finally {
      await context.close();
    }
  });

  test("an unsaved edit survives another tab of the side panel, and a reload", async ({
    browser,
  }) => {
    const { context, page } = await openApp(browser, WIDE, "light");
    try {
      await page.goto("/coding/new");
      await openPanelTab(page, "Files");
      await page.getByRole("button", { name: "Open util.py" }).click();
      const editor = page.locator(".code-editor-host .cm-content");
      await expect(editor).toContainText("def shout(name):");
      await editor.click();
      await page.keyboard.press("Control+End");
      await page.keyboard.type("# not saved yet");

      await openPanelTab(page, "Steps");
      await expect(editor).toHaveCount(0);
      await openPanelTab(page, "Files");

      await expect(editor).toContainText("# not saved yet");
      await page.reload();
      await openPanelTab(page, "Files");
      await expect(editor).toContainText("# not saved yet");
      // Put it back: other tests read this file.
      await page.getByRole("button", { name: "Revert" }).click();
      await expect(editor).not.toContainText("# not saved yet");
    } finally {
      await context.close();
    }
  });

  test("a file opened from the code map is in the editor", async ({ browser, request }) => {
    test.setTimeout(180_000);
    await expect
      .poll(
        async () =>
          (await api<{ state: string }>(request, "GET", "/workspaces/demo/codegraph/status")).state,
        { timeout: 120_000, intervals: [1_000] },
      )
      .toBe("ready");
    const { context, page } = await openApp(browser, WIDE, "light");
    try {
      await page.goto("/coding/new");
      await page.getByRole("button", { name: "Open the code map" }).click();
      const map = page.getByRole("dialog", { name: "Code map" });
      await map
        .getByRole("list", { name: /^(Files|Symbols) \(/ })
        .getByRole("button", { name: /util\.py/ })
        .click();
      await map
        .getByRole("region", { name: "Details for util.py" })
        .getByRole("button", { name: "Open", exact: true })
        .click();

      await expect(map).toHaveCount(0);
      await expect(page.locator(".editor-toolbar code")).toHaveText("util.py");
      await expect(page.locator(".code-editor-host .cm-content")).toContainText("def shout(name):");
    } finally {
      await context.close();
    }
  });

  test("a list of commands takes spaces and new lines, and is saved", async ({
    browser,
    request,
  }) => {
    const { context, page } = await openApp(browser, WIDE, "light");
    interface Permissions {
      command_allowlist: string[];
    }
    const before = await api<Permissions>(request, "GET", "/settings/permissions");
    try {
      await page.goto("/work/new?settings=permissions");
      const list = page.getByLabel(/Full auto command allowlist/);
      await list.click();
      await page.keyboard.type("npm test");
      await page.keyboard.press("Enter");
      await page.keyboard.type("git status");
      await expect(list).toHaveValue("npm test\ngit status");
      await page.getByRole("button", { name: "Close Settings" }).click();

      await expect
        .poll(
          async () =>
            (await api<Permissions>(request, "GET", "/settings/permissions")).command_allowlist,
        )
        .toEqual(["npm test", "git status"]);
    } finally {
      await api(request, "PUT", "/settings/permissions", before);
      await context.close();
    }
  });

  test("a shell keeps running when its panel closes", async ({ browser }) => {
    const { context, page } = await openApp(browser, WIDE, "light");
    // The shortcut skips text fields, and a terminal is one.
    const toggleRuntime = async () => {
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
      await page.keyboard.press("Control+J");
    };
    const windows = process.platform === "win32";
    try {
      await page.goto("/coding/new");
      await composer(page).waitFor();
      const runtime = page.getByRole("region", { name: "Runtime output" });
      if (!(await runtime.isVisible())) await toggleRuntime();
      await runtime.getByRole("tab", { name: /^Shell/ }).click();
      await runtime.getByRole("button", { name: "Open a shell" }).click();
      const screen = runtime.locator(".xterm-rows");
      const keyboard = runtime.locator(".xterm-helper-textarea");
      await expect(screen).toContainText(windows ? "PS " : /[$#%>]/, { timeout: 60_000 });
      await keyboard.focus();
      // A variable only this shell holds. It is worked out, so the answer on
      // screen later is the shell's, not an echo of what was typed.
      await page.keyboard.type(windows ? "$kept = 6 * 7" : "kept=$((6 * 7))");
      await page.keyboard.press("Enter");

      await runtime.getByRole("button", { name: "Close runtime panel" }).click();
      await expect(runtime).toHaveCount(0);
      await toggleRuntime();
      await runtime.getByRole("tab", { name: /^Shell/ }).click();
      await keyboard.focus();
      await page.keyboard.type('echo "answer=$kept"');
      await page.keyboard.press("Enter");
      await expect(screen).toContainText("answer=42", { timeout: 30_000 });

      await runtime.getByRole("button", { name: "End shell" }).click();
      await page
        .getByRole("alertdialog", { name: "End this shell?" })
        .getByRole("button", { name: "End the shell" })
        .click();
      await expect(runtime.getByRole("button", { name: "Open a shell" })).toBeVisible();
    } finally {
      await context.close();
    }
  });

  test("a shorter history is asked about before anything is deleted", async ({
    browser,
    request,
  }) => {
    interface Privacy {
      privacy: { history_retention_days: number };
    }
    const limit = async () =>
      (await api<Privacy>(request, "GET", "/settings")).privacy.history_retention_days;
    const before = await limit();
    expect(before).toBeGreaterThan(3);
    const { context, page } = await openApp(browser, WIDE, "light");
    try {
      await page.goto("/work/new?settings=privacy");
      const field = page.getByLabel("Delete tasks and sessions not used for (days)");
      // 3 is what "30" passes through: saved as it was typed, it deleted history.
      await field.fill("3");
      await expect(page.getByText("Press Enter to apply.")).toBeVisible();
      await field.press("Enter");
      const question = page.getByRole("alertdialog", { name: /older than 3 days/ });
      await question.getByRole("button", { name: "Cancel" }).click();

      await expect(field).toHaveValue(String(before));
      await page.getByRole("button", { name: "Close Settings" }).click();
      await expect(page.locator(".settings-content")).toHaveCount(0);
      expect(await limit()).toBe(before);
    } finally {
      await context.close();
    }
  });
});

test.describe("an answer that is more than text", () => {
  test("diagrams and formulas are drawn", async ({ browser }) => {
    const diagrams = [
      "flowchart TD\n  A[Order placed] --> B[Parcel sent]",
      "sequenceDiagram\n  Ada->>Ben: Is it ready?\n  Ben-->>Ada: Nearly",
      "stateDiagram-v2\n  [*] --> Open\n  Open --> Closed",
      "classDiagram\n  Animal <|-- Heron",
      'pie title Birds\n  "Herons" : 3\n  "Ducks" : 5',
      "mindmap\n  root((Plan))\n    Research\n    Writing",
      "erDiagram\n  TASK ||--o{ STEP : has",
      "---\nconfig:\n  layout: elk\n---\nflowchart LR\n  A --> B",
    ];
    const { context, page, problems } = await openApp(browser, WIDE, "light");
    try {
      await page.goto("/work/new");
      const fences = diagrams.map((code) => `\`\`\`mermaid\n${code}\n\`\`\``).join("\n\n");
      const formulas = "Half is $\\frac{1}{2}$.\n\n$$\n\\frac{a}{b} = \\sqrt{2}\n$$";
      await sendPrompt(page, `echo\n\n${formulas}\n\n${fences}`);
      await waitForRunToFinish(page);

      const answer = page.locator(".assistant-message").last();
      const drawn = answer.locator("img.mermaid-diagram");
      await expect(drawn).toHaveCount(diagrams.length);
      await expect
        .poll(() => drawn.evaluateAll((all) => all.filter((img) => img.clientHeight > 40).length))
        .toBe(diagrams.length);
      // Each at the size it was drawn: two boxes used to fill the whole answer.
      const sizes = await drawn.evaluateAll((all) =>
        all.map((img) => [img.clientWidth, img.clientHeight]),
      );
      const [boxes] = sizes;
      expect(boxes[0]).toBeGreaterThan(120);
      expect(boxes[0]).toBeLessThan(320);
      expect(boxes[1]).toBeLessThan(320);
      const wide = await answer.evaluate((element) => element.clientWidth);
      expect(sizes.filter(([width]) => width > wide)).toEqual([]);
      if (process.env.LAYOUT_SHOTS)
        await answer.screenshot({ path: path.join(process.env.LAYOUT_SHOTS, "diagrams.png") });
      await expect(answer.locator(".katex-display .mfrac")).toHaveCount(1);
      await expect(answer.locator("p .katex .mfrac")).toHaveCount(1);
      await expect(answer.getByText(/could not be drawn/)).toHaveCount(0);
      expect(problems).toEqual([]);
    } finally {
      await context.close();
    }
  });
});
