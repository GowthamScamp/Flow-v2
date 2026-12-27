/**
 * Phase 9.4 acceptance scenarios that do not need a live model.
 *
 * Chat: branching by editing an early message, PDF and image attachments that
 * survive a reload, full-text search for an old message, Markdown and JSON
 * export. Navigation: home, every mode and settings in each direction, with
 * each mode's conversation remembered. Code graph: a real codebase (this
 * app's own backend, copied into the run directory) indexed and queried, then
 * updated after a file edit. Code: a tool set to Deny is never run, and
 * "Allow for this session" stops the same question being asked again, as
 * allowing a folder "for this task" does in Work.
 * Settings: a change saves as it is made, even when Settings closes at once.
 *
 * The live scenarios (an agent coding a feature, research with real sources)
 * run against OpenRouter in scripts/live-acceptance.py.
 */
import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";
import { cpSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import {
  agentMode,
  api,
  chooseAgentMode,
  ensureSeeded,
  openApp,
  openPanelTab,
  restoreSettings,
  sendPrompt,
  waitForRunToFinish,
} from "../support/app";
import { LLM_BASE_URL, SEARCH_BASE_URL } from "../support/ports";

function runDir(): string {
  const dir = process.env.E2E_RUN_DIR;
  if (!dir) throw new Error("Run through Playwright.");
  return dir;
}

const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
  "base64",
);

/** A one-page PDF whose text layer says `text`, with a correct xref table. */
function pdf(text: string): Buffer {
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 144] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
    `<< /Length ${`BT /F1 12 Tf 20 100 Td (${text}) Tj ET`.length} >>\nstream\nBT /F1 12 Tf 20 100 Td (${text}) Tj ET\nendstream`,
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
  ];
  let body = "%PDF-1.4\n";
  const offsets: number[] = [];
  objects.forEach((object, index) => {
    offsets.push(body.length);
    body += `${index + 1} 0 obj\n${object}\nendobj\n`;
  });
  const xref = body.length;
  body += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (const offset of offsets) body += `${String(offset).padStart(10, "0")} 00000 n \n`;
  body += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(body, "latin1");
}

interface Settings {
  agent: { max_turns: number; [key: string]: unknown };
  [key: string]: unknown;
}

type ToolPermissions = Record<string, Record<string, string>>;
interface PermissionSettings {
  workspace_tools: ToolPermissions;
  [key: string]: unknown;
}

/** The scripted model's notes in the demo workspace. */
function notes(): string[] {
  return readdirSync(path.join(runDir(), "workspace")).filter((name) =>
    /^note-[0-9a-f]+\.md$/.test(name),
  );
}

/** Run `body` with the demo workspace's per-tool permissions set to `tools`. */
async function withToolPermissions(
  request: APIRequestContext,
  tools: Record<string, string>,
  body: () => Promise<void>,
): Promise<void> {
  const saved = await api<PermissionSettings>(request, "GET", "/settings/permissions");
  await api(request, "PUT", "/settings/permissions", {
    ...saved,
    workspace_tools: { ...saved.workspace_tools, demo: tools },
  });
  try {
    await body();
  } finally {
    await api(request, "PUT", "/settings/permissions", saved);
  }
}

/** Expand a tool card (one that failed is already open). */
async function openCard(card: Locator): Promise<void> {
  const header = card.getByRole("button", { name: /^Write / });
  if ((await header.getAttribute("aria-expanded")) !== "true") await header.click();
}

async function sessionId(page: Page): Promise<string> {
  const match = /\/(work|chat|coding|research)\/([^/]+)$/.exec(new URL(page.url()).pathname);
  if (!match || match[2] === "new") throw new Error(`no conversation in ${page.url()}`);
  return match[2];
}

test.describe("acceptance (scripted model)", () => {
  test.beforeEach(async ({ request }) => {
    await ensureSeeded(request, path.join(runDir(), "workspace"));
  });

  test("chat: edit an early message into a navigable branch", async ({ browser }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "light");
    await page.goto("/work/new");
    await sendPrompt(page, "First question about apples.");
    await waitForRunToFinish(page);
    await sendPrompt(page, "Second question about pears.");
    await waitForRunToFinish(page);

    // Prompts render in order, each with its controls beside the bubble.
    await page.getByRole("button", { name: "Edit message" }).first().click();
    const composer = page.locator("textarea.composer-input");
    await expect(composer).toHaveValue("First question about apples.");
    await composer.fill("First question about oranges.");
    await composer.press("Enter");
    await waitForRunToFinish(page);

    // The edit replaced the path after it: the later question is on the old branch.
    await expect(page.getByText("First question about oranges.")).toBeVisible();
    await expect(page.getByText("Second question about pears.")).toHaveCount(0);
    const versions = page.getByRole("group", { name: "Versions of this message" });
    await expect(versions).toContainText("2 / 2");

    await versions.getByRole("button", { name: "Previous version" }).click();
    await expect(page.getByText("Second question about pears.")).toBeVisible();
    await expect(versions).toContainText("1 / 2");

    // The branch survives a reload.
    await page.reload();
    await expect(page.getByRole("group", { name: "Versions of this message" })).toContainText(
      "1 / 2",
    );
    await context.close();
  });

  test("chat: a PDF and an image attach, send and survive a reload", async ({
    browser,
    request,
  }) => {
    // A model that reports vision, so the image goes to it as an image.
    await api(request, "POST", "/providers", {
      id: "scripted-vision",
      name: "Scripted vision model",
      kind: "ollama",
      base_url: LLM_BASE_URL,
      model: "fake-vision",
    }).catch(() => undefined);
    await api(request, "POST", "/providers/scripted-vision/test");
    const settings = await api<Record<string, unknown>>(request, "GET", "/settings");
    await api(request, "PUT", "/settings", {
      ...settings,
      selected_provider_id: "scripted-vision",
    });
    try {
      const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "light");
      await page.goto("/work/new");
      await page.locator("textarea.composer-input").waitFor();
      await page.locator('input[type="file"][aria-label="Attach files"]').setInputFiles([
        { name: "figures.pdf", mimeType: "application/pdf", buffer: pdf("Quarterly figures") },
        { name: "pixel.png", mimeType: "image/png", buffer: PNG },
      ]);
      const strip = page.locator(".attachment-strip");
      await expect(strip).toContainText("figures.pdf");
      await expect(strip).toContainText("pixel.png");
      await sendPrompt(page, "What do these files show?");
      await waitForRunToFinish(page);

      const attached = page
        .getByRole("list", { name: "Attached files" })
        .or(page.locator('[aria-label="Attached files"]'));
      await expect(attached.first()).toContainText("figures.pdf");
      await expect(attached.first()).toContainText("pixel.png");
      // The picture itself, not only its name: the page's rules refused it (B-319).
      const drawn = () =>
        page
          .locator('[aria-label="Attached files"] img')
          .first()
          .evaluate((image: HTMLImageElement) => image.complete && image.naturalWidth > 0);
      await expect.poll(drawn).toBe(true);

      // What the model received: the PDF's text and the image as an image.
      const log = (await (await request.get(`${LLM_BASE_URL}/log`)).json()) as {
        text: string;
        images: number;
      }[];
      expect(
        log.some((entry) => entry.text.includes("What do these files show?") && entry.images > 0),
      ).toBe(true);

      await page.reload();
      await expect(page.locator('[aria-label="Attached files"]').first()).toContainText(
        "figures.pdf",
      );
      await expect.poll(drawn).toBe(true);
      await context.close();
    } finally {
      await restoreSettings(request, settings);
    }
  });

  test("chat: a message sent while its file uploads is sent, not lost", async ({ browser }) => {
    // Attaching creates the conversation; Enter pressed before the upload
    // finished used to do nothing, and the typed question was then erased.
    const { context, page, problems } = await openApp(
      browser,
      { width: 1280, height: 800 },
      "light",
    );
    await page.goto("/work/new");
    await page.locator("textarea.composer-input").waitFor();
    await page
      .locator('input[type="file"][aria-label="Attach files"]')
      .setInputFiles([
        { name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("Some notes.") },
      ]);
    await sendPrompt(page, "What do the notes say?");
    await expect(page.locator(".user-message").first()).toContainText("What do the notes say?");
    await waitForRunToFinish(page);
    await expect(page.locator('[aria-label="Attached files"]').first()).toContainText("notes.txt");
    // Sending replaces the connection the upload had begun to open, and Chromium
    // notes that it had not been established yet. The message goes over the new one.
    const replaced = /closed before the connection is established/;
    expect(
      problems.filter((problem) => problem.kind !== "http" && !replaced.test(problem.text)),
    ).toEqual([]);
    await context.close();
  });

  test("chat: search finds an old message and export writes it out", async ({
    browser,
    request,
  }) => {
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "light");
    await page.goto("/work/new");
    await sendPrompt(page, "Remember the word xylophonic for later.");
    await waitForRunToFinish(page);
    const id = await sessionId(page);

    // Another conversation, so the search has to find the old one.
    await page.goto("/work/new");
    await sendPrompt(page, "Something unrelated.");
    await waitForRunToFinish(page);

    await page.getByLabel("Search projects and tasks").fill("xylophonic");
    const results = page
      .getByRole("region", { name: "Search results" })
      .or(page.locator('section[aria-label="Search results"]'));
    await expect(results.first()).toContainText("xylophonic");
    await results.first().locator("mark", { hasText: "xylophonic" }).first().click();
    await expect(page).toHaveURL(new RegExp(`/work/${id}$`));

    await page.getByRole("button", { name: "Task settings" }).click();
    const dialog = page.getByRole("dialog");
    const markdown = page.waitForEvent("download");
    await dialog.getByRole("button", { name: "Export Markdown" }).click();
    const md = await markdown;
    const mdPath = path.join(runDir(), md.suggestedFilename());
    await md.saveAs(mdPath);
    expect(md.suggestedFilename()).toMatch(/\.md$/);
    expect(readFileSync(mdPath, "utf8")).toContain("xylophonic");

    const json = page.waitForEvent("download");
    await dialog.getByRole("button", { name: "Export JSON" }).click();
    const download = await json;
    const jsonPath = path.join(runDir(), download.suggestedFilename());
    await download.saveAs(jsonPath);
    const exported = JSON.parse(readFileSync(jsonPath, "utf8")) as {
      format: string;
      messages: { content?: string }[];
    };
    expect(exported.format).toBe("flow/1");
    expect(exported.messages.some((message) => message.content?.includes("xylophonic"))).toBe(true);

    // The export imports back as a conversation of its own.
    const imported = await api<{ id: string }>(request, "POST", "/sessions/import", {
      document: exported,
    });
    expect(imported.id).not.toBe(id);
    await context.close();
  });

  test("code: a tool set to Deny is never run", async ({ browser, request }) => {
    await withToolPermissions(request, { write_file: "deny" }, async () => {
      const before = notes();
      const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "light");
      await page.goto("/coding/new");
      await sendPrompt(page, "Explore this project, then write a short note.");
      await waitForRunToFinish(page);

      await expect(page.getByRole("dialog")).toHaveCount(0);
      expect(notes()).toEqual(before);
      const card = page.locator(".tool-card", {
        has: page.getByRole("button", { name: /^Write / }),
      });
      await openCard(card);
      await expect(card).toContainText("Denied by your permission settings");
      await expect(card).toContainText("set to Deny");
      await context.close();
    });
  });

  test("code: allowing for the session stops the same question", async ({ browser, request }) => {
    await withToolPermissions(request, { write_file: "ask" }, async () => {
      const before = notes().length;
      const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "light");
      await page.goto("/coding/new");
      await sendPrompt(page, "Explore this project, then write a short note.");
      const dialog = page.getByRole("dialog");
      await dialog.waitFor({ timeout: 30_000 });
      await dialog.getByRole("button", { name: "Allow for this session" }).click();
      await waitForRunToFinish(page);
      expect(notes()).toHaveLength(before + 1);

      await sendPrompt(page, "Now write another short note.");
      await waitForRunToFinish(page);
      await expect(page.getByRole("dialog")).toHaveCount(0);
      expect(notes()).toHaveLength(before + 2);
      const second = page
        .locator(".tool-card", { has: page.getByRole("button", { name: /^Write / }) })
        .last();
      await openCard(second);
      await expect(second).toContainText("Approved for this session");
      await context.close();
    });
  });

  test("work: allowing a folder for this task stops the same question", async ({ browser }) => {
    // The grant used to stop at the socket: the first file was read, and the
    // next one in the same folder asked again.
    const papers = path.join(runDir(), "papers");
    mkdirSync(papers, { recursive: true });
    writeFileSync(path.join(papers, "first.pdf"), pdf("First figures"));
    writeFileSync(path.join(papers, "second.pdf"), pdf("Second figures"));
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "light");
    await page.goto("/work/new");

    const dialog = page.getByRole("dialog");
    const last = page.locator(".tool-card").last();
    const header = last.getByRole("button", { name: /^Read / });

    await sendPrompt(page, `office ${path.join(papers, "first.pdf")}`);
    await expect(dialog).toContainText("Outside your folders", { timeout: 30_000 });
    await dialog.getByRole("button", { name: "Allow reading this folder for this task" }).click();
    await waitForRunToFinish(page);
    await expect(header).toHaveAccessibleName(/: Done$/);
    await header.click();
    await expect(last).toContainText("First figures");

    // A question here would hold the run, and this wait would time out on it.
    await sendPrompt(page, `office ${path.join(papers, "second.pdf")}`);
    await expect(page.locator(".user-message").last()).toContainText("second.pdf");
    await waitForRunToFinish(page, 30_000);
    await expect(dialog).toHaveCount(0);
    await expect(header).toHaveAccessibleName(/: Done$/);
    await header.click();
    await expect(last).toContainText("Second figures");
    await context.close();
  });

  test("code: an Enter still held from Send does not answer the review; Alt+A does", async ({
    browser,
  }) => {
    // The review takes focus on Reject. The key that sent the message, still
    // down, repeats into it and used to turn the change away unread.
    const before = notes().length;
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "light");
    await page.goto("/coding/new");
    const box = page.locator("textarea.composer-input");
    await box.fill("Explore this project, then write a short note.");
    await box.focus();
    await page.keyboard.down("Enter");
    const dialog = page.getByRole("dialog", { name: "Review the agent's proposed change" });
    await dialog.waitFor({ timeout: 30_000 });
    await expect(dialog.locator(".approval-reject")).toBeFocused();
    // Down again without an up is what a held key sends.
    await page.keyboard.down("Enter");
    await page.keyboard.up("Enter");
    await expect(dialog).toBeVisible();

    // A new review ignores its keys for 0.4 s (SETTLE_MS): nobody has read it yet.
    await page.waitForTimeout(500);
    await page.keyboard.press("Alt+A");
    await expect(dialog).toHaveCount(0);
    await waitForRunToFinish(page);
    // Written, so it was approved: a rejection would have left nothing.
    expect(notes()).toHaveLength(before + 1);
    await context.close();
  });

  test("code: Ask mode changes nothing, whatever the model tries", async ({ browser }) => {
    const before = notes();
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "light");
    await page.goto("/coding/new");
    await sendPrompt(page, "Say hello.");
    await waitForRunToFinish(page);
    await chooseAgentMode(page, "Ask");

    await sendPrompt(page, "Explore this project, then write a short note.");
    await waitForRunToFinish(page);

    await expect(page.getByRole("dialog")).toHaveCount(0);
    expect(notes().filter((name) => !before.includes(name))).toEqual([]);
    await context.close();
  });

  test("code: a rejection can tell the agent what to do instead", async ({ browser, request }) => {
    await withToolPermissions(request, { write_file: "ask" }, async () => {
      const before = notes();
      const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "light");
      await page.goto("/coding/new");
      await sendPrompt(page, "Explore this project, then write a short note.");

      const dialog = page.getByRole("dialog");
      await dialog.waitFor({ timeout: 30_000 });
      await dialog
        .getByLabel("If you reject, tell the agent what to do instead (optional)")
        .fill("put it in the README instead");
      await dialog.locator(".approval-reject").click();
      await expect(dialog).toHaveCount(0);
      await waitForRunToFinish(page);

      // What the user said is in what the agent was told, and nothing was written.
      const card = page.locator(".tool-card", {
        has: page.getByRole("button", { name: /^Write / }),
      });
      await openCard(card);
      await expect(card).toContainText('The user said: "put it in the README instead"');
      expect(notes()).toEqual(before);
      await context.close();
    });
  });

  test("code: a run keeps its folder from other code, and only from code", async ({
    browser,
    request,
  }) => {
    await withToolPermissions(request, { write_file: "ask" }, async () => {
      const viewport = { width: 1280, height: 800 };
      const first = await openApp(browser, viewport, "light");
      await first.page.goto("/coding/new");
      await sendPrompt(first.page, "Explore this project, then write a short note.");
      const dialog = first.page.getByRole("dialog");
      await dialog.waitFor({ timeout: 30_000 });

      const second = await openApp(browser, viewport, "light");
      const chat = await openApp(browser, viewport, "light");
      try {
        // A second agent in this folder is refused, and the composer comes back.
        await second.page.goto("/coding/new");
        await sendPrompt(second.page, "List the files.");
        await expect(second.page.locator(".conversation-scroll")).toContainText(
          "Another session is working in this folder",
        );
        await expect(second.page.locator(".composer-stop")).toHaveCount(0);
        await expect(second.page.locator(".pending-reply")).toHaveCount(0);

        // A chat touches no files, so it has nothing to wait for.
        await chat.page.goto("/work/new");
        await sendPrompt(chat.page, "Say hello.");
        await waitForRunToFinish(chat.page, 30_000);
        await expect(chat.page.locator(".markdown-message").first()).toBeVisible();
        await expect(chat.page.locator(".conversation-scroll")).not.toContainText(
          "working in this folder",
        );
      } finally {
        await chat.context.close();
        await second.context.close();
        await dialog.locator(".approval-reject").click();
        await waitForRunToFinish(first.page);
        await first.context.close();
      }
    });
  });

  test("code: rewinding takes back the files and the conversation", async ({
    browser,
    request,
  }) => {
    await withToolPermissions(request, { write_file: "ask" }, async () => {
      const before = notes();
      const { context, page, problems } = await openApp(
        browser,
        { width: 1280, height: 800 },
        "light",
      );
      await page.goto("/coding/new");
      const prompt = "Explore this project, then write a short note.";
      await sendPrompt(page, prompt);
      const dialog = page.getByRole("dialog");
      await dialog.waitFor({ timeout: 30_000 });
      await dialog.getByRole("button", { name: "Approve", exact: true }).click();
      await waitForRunToFinish(page);
      const written = notes().filter((name) => !before.includes(name));
      expect(written).toHaveLength(1);

      // One line per tool, and a report counted from what really changed.
      await expect(page.locator(".tool-card-name", { hasText: "Write" }).first()).toBeVisible();
      await expect(page.locator(".tool-card-change").first()).toContainText("+");
      const report = page.getByRole("region", { name: "What this turn changed" });
      await expect(report).toContainText("1 file changed");
      await expect(report.getByRole("button", { name: "Undo" })).toBeEnabled();

      await page.getByRole("button", { name: "Rewind to this message" }).click();
      const rewind = page.getByRole("dialog");
      await expect(rewind).toContainText("1 file removed", { timeout: 15_000 });
      await rewind.getByRole("button", { name: "Code and messages" }).click();

      // The file is gone, the prompt is back in the composer, and the message left.
      await expect.poll(() => notes().filter((name) => !before.includes(name))).toEqual([]);
      await expect(page.locator("textarea.composer-input")).toHaveValue(prompt);
      await expect(page.getByRole("button", { name: "Rewind to this message" })).toHaveCount(0);
      expect(problems).toEqual([]);
      await context.close();
    });
  });

  test("code: a plan waits for approval, then continues as Edit", async ({ browser }) => {
    const { context, page, problems } = await openApp(
      browser,
      { width: 1280, height: 800 },
      "light",
    );
    await page.goto("/coding/new");
    await sendPrompt(page, "Say hello.");
    await waitForRunToFinish(page);
    const card = page.getByRole("region", { name: "Approve the plan" });
    await expect(card).toHaveCount(0);

    await chooseAgentMode(page, "Plan");
    await sendPrompt(page, "Plan a small change.");
    await waitForRunToFinish(page);
    await expect(card).toContainText("Nothing has changed yet");

    await card.getByRole("button", { name: "Continue as Edit" }).click();

    // The mode changes, the conversation reconnects, and the agent is told to go on.
    await expect(agentMode(page, "Edit")).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText("The plan is approved.")).toBeVisible({ timeout: 15_000 });
    await waitForRunToFinish(page);
    await expect(card).toHaveCount(0);

    // Reloaded, it is still in Edit, with nothing left to approve.
    await page.reload();
    await page.locator("textarea.composer-input").waitFor();
    await expect(agentMode(page, "Edit")).toBeVisible();
    await expect(card).toHaveCount(0);
    expect(problems.filter((problem) => problem.kind === "pageerror")).toEqual([]);
    await context.close();
  });

  test("settings: a change saves as it is made and survives a reload", async ({
    browser,
    request,
  }) => {
    const before = await api<Settings>(request, "GET", "/settings");
    const turns = before.agent.max_turns === 31 ? 32 : 31;
    const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "light");
    try {
      await page.goto("/?settings=agent");
      const field = page.getByLabel("Maximum agent turns");
      await field.fill(String(turns));
      // Closed straight away, inside the save delay: the edit must not be
      // dropped with the drawer (B-016).
      await page.keyboard.press("Escape");
      await expect(page.locator(".settings-content")).toHaveCount(0);
      await expect
        .poll(async () => (await api<Settings>(request, "GET", "/settings")).agent.max_turns)
        .toBe(turns);

      await page.reload();
      await page.goto("/?settings=agent");
      await expect(page.getByLabel("Maximum agent turns")).toHaveValue(String(turns));
    } finally {
      const current = await api<Settings>(request, "GET", "/settings");
      await api(request, "PUT", "/settings", {
        ...current,
        agent: { ...current.agent, max_turns: before.agent.max_turns },
      });
      await context.close();
    }
  });

  test("navigation: a new task, every mode and settings, in every direction", async ({
    browser,
  }) => {
    const { context, page, problems } = await openApp(
      browser,
      { width: 1280, height: 800 },
      "light",
    );
    await page.goto("/work/new");
    await sendPrompt(page, "A chat to come back to.");
    await waitForRunToFinish(page);
    const chat = page.url();

    const modes = page.getByRole("navigation", { name: "Modes" });
    await modes.getByRole("button", { name: "Code" }).click();
    await expect(page).toHaveURL(/\/coding/);
    // There is no opening page (ADR-074): the root opens a new Work task.
    await page.goto("/");
    await expect(page).toHaveURL(/\/work\/new$/);

    // Work returns to the task it was showing.
    await page.goto("/coding");
    await page
      .getByRole("navigation", { name: "Modes" })
      .getByRole("button", { name: "Work" })
      .click();
    await expect(page).toHaveURL(chat);
    // The message itself, not the same words as the task's title in Recents.
    await expect(page.locator(".user-message").getByText("A chat to come back to.")).toBeVisible();

    // Settings opens over the current view and closing it returns there.
    await page.getByRole("button", { name: "Settings" }).first().click();
    await expect(page.locator(".settings-nav")).toBeVisible();
    await page.getByRole("button", { name: "Close Settings" }).click();
    await expect(page.locator(".settings-nav")).toBeHidden();
    await expect(page).toHaveURL(chat);
    await page.keyboard.press("Escape");

    await page
      .getByRole("navigation", { name: "Go to" })
      .getByRole("button", { name: /^New task/ })
      .click();
    await expect(page).toHaveURL(/\/work\/new$/);
    expect(problems.filter((problem) => problem.kind === "pageerror")).toEqual([]);
    await context.close();
  });

  test("code map: over the whole window, explaining how two files connect", async ({
    browser,
    request,
  }) => {
    test.setTimeout(180_000);
    await expect
      .poll(
        async () =>
          (await api<{ state: string }>(request, "GET", "/workspaces/demo/codegraph/status")).state,
        { timeout: 120_000, intervals: [1_000] },
      )
      .toBe("ready");
    const { context, page, problems } = await openApp(
      browser,
      { width: 1280, height: 800 },
      "light",
    );
    await page.goto("/coding/new");
    await page.getByRole("button", { name: "Open the code map" }).click();

    const map = page.getByRole("dialog", { name: "Code map" });
    await expect(map).toBeVisible();
    // It covers the window, not just the side panel it lives in.
    const box = await map.boundingBox();
    expect(box).toMatchObject({ x: 0, y: 0, width: 1280, height: 800 });

    await map
      .getByRole("list", { name: /^(Files|Symbols) \(/ })
      .getByRole("button", { name: /util\.py/ })
      .click();
    const details = map.getByRole("region", { name: "Details for util.py" });
    await expect(details.getByText("greet", { exact: true })).toBeVisible();
    await details.getByRole("button", { name: "How it connects to hello.py" }).click();
    const connection = map.getByRole("region", { name: /How util\.py → hello\.py connect/ });
    await expect(connection.getByText("from hello import greet")).toBeVisible();
    await expect(connection.getByText("return greet(name).upper()")).toBeVisible();

    // The map stays mounted, hidden, behind the overview: switching to it and
    // back must not break it (a zero-size canvas once took the panel down).
    await expect(map.getByRole("tab")).toHaveText(["Map", "Overview"]);
    await map.getByRole("tab", { name: "Overview" }).click();
    await expect(map.getByRole("heading", { name: "Where to start reading" })).toBeVisible();
    await expect(map.getByRole("heading", { name: "Most-used files" })).toBeVisible();
    await map.getByRole("tab", { name: "Map" }).click();
    // ...and the map comes back as it was left, the connection still open.
    await expect(connection.getByText("from hello import greet")).toBeVisible();
    await expect(page.getByText("Task details could not be displayed")).toHaveCount(0);

    // Jumping to a symbol from search draws it. The camera once went NaN on
    // this path and the canvas stayed blank until "Fit the whole map".
    const search = map.getByLabel("Find in the code graph");
    await search.fill("greet");
    await map.getByRole("option").first().waitFor();
    await search.press("Enter");
    await expect(map.getByRole("region", { name: "Details for greet" })).toBeVisible();
    await expect
      .poll(
        () =>
          page.evaluate(() => {
            const canvas = document.querySelector<HTMLCanvasElement>(".cg-canvas .sigma-labels");
            const context = canvas?.getContext("2d");
            if (!canvas || !context || !canvas.width || !canvas.height) return 0;
            const { data } = context.getImageData(0, 0, canvas.width, canvas.height);
            let painted = 0;
            for (let index = 3; index < data.length; index += 4) if (data[index] > 0) painted += 1;
            return painted;
          }),
        { timeout: 10_000 },
      )
      .toBeGreaterThan(0);

    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog", { name: "Code map" })).toHaveCount(0);
    await expect(page.getByRole("tab", { name: "Graph" })).toHaveAttribute("aria-selected", "true");
    expect(problems.filter((problem) => problem.kind !== "http")).toEqual([]);
    await context.close();
  });

  test("code: the agent has a map of the repository only when it is asked for", async ({
    browser,
    request,
  }) => {
    await expect
      .poll(
        async () =>
          (await api<{ state: string }>(request, "GET", "/workspaces/demo/codegraph/status")).state,
        { timeout: 120_000, intervals: [1_000] },
      )
      .toBe("ready");
    type Logged = { tools: string[]; text: string; repo_map: boolean };
    const modelLog = async () =>
      (await (await request.get(`${LLM_BASE_URL}/log`)).json()) as Logged[];
    const requestsOfARun = async () => {
      const before = (await modelLog()).length;
      const { context, page } = await openApp(browser, { width: 1280, height: 800 }, "light");
      await page.goto("/coding/new");
      await sendPrompt(page, "List the files.");
      await waitForRunToFinish(page);
      await context.close();
      const coding = (await modelLog())
        .slice(before)
        .filter((entry) => entry.tools.includes("graph_query"));
      expect(coding.length).toBeGreaterThan(0);
      return coding;
    };

    expect((await requestsOfARun()).some((entry) => entry.repo_map)).toBe(false);

    type GraphSettings = { code_graph: Record<string, unknown> };
    const settings = await api<GraphSettings>(request, "GET", "/settings");
    await api(request, "PUT", "/settings", {
      ...settings,
      code_graph: { ...settings.code_graph, repo_map: true },
    });
    try {
      expect((await requestsOfARun()).every((entry) => entry.repo_map)).toBe(true);
    } finally {
      await restoreSettings(request, settings);
    }
  });

  test("research: an attached file is read, cited as the user's own, with a follow-up", async ({
    browser,
  }) => {
    test.setTimeout(150_000);
    const { context, page, problems } = await openApp(
      browser,
      { width: 1280, height: 800 },
      "light",
    );
    await page.goto("/work/new?research=1");
    await page.locator("textarea.composer-input").waitFor();
    // The answer sits deep in the file: past what a first read shows.
    const notes = `Pilot review.\n${"Background on the support desk. ".repeat(60)}\nThe pilot cut ticket volume by 18 percent in the third quarter.\n`;
    await page
      .locator('input[type="file"][aria-label="Attach files"]')
      .setInputFiles([
        { name: "pilot-notes.txt", mimeType: "text/plain", buffer: Buffer.from(notes) },
      ]);
    await expect(page.locator(".attachment-strip")).toContainText("pilot-notes.txt");
    await sendPrompt(page, "What did the pilot change?");

    // The run starts at once (no plan to approve) and shows under the question.
    const block = page.getByRole("region", { name: "Research run" });
    await expect(block.getByRole("button", { name: /Researching · Standard/ })).toBeVisible();
    await waitForRunToFinish(page, 120_000);

    const report = page.locator(".assistant-message .markdown-message").last();
    await expect(report).toContainText("The pilot cut ticket volume by 18 percent");
    // Listed as the user's own file, with no address to open.
    await expect(report).toContainText("pilot-notes.txt — your file.");
    await expect(report.locator('a[href^="attachment:"]')).toHaveCount(0);
    await block.getByRole("button", { name: /Research complete/ }).click();
    await expect(block.getByRole("list", { name: "Your sources" })).toContainText("read");

    const followUp = block.getByRole("button", {
      name: "Which teams saw the largest drop in ticket volume?",
    });
    await expect(followUp).toBeVisible();
    // The report view, under Outputs in the side panel.
    await openPanelTab(page, "Report");
    await expect(
      page.getByRole("region", { name: "Research next" }).getByRole("button", {
        name: "Which teams saw the largest drop in ticket volume?",
      }),
    ).toBeVisible();
    expect(problems.filter((problem) => problem.kind !== "http")).toEqual([]);
    await context.close();
  });

  test("research: with no web search set up, a sourced answer is not called Web-verified", async ({
    browser,
    request,
  }) => {
    test.setTimeout(150_000);
    const settings = await api<{ research: Record<string, unknown> } & Record<string, unknown>>(
      request,
      "GET",
      "/settings",
    );
    await api(request, "PUT", "/settings", {
      ...settings,
      research: { ...settings.research, selected_search_profile_id: null, fallback_enabled: false },
    });
    const { context, page, problems } = await openApp(
      browser,
      { width: 1280, height: 800 },
      "light",
    );
    try {
      await page.goto("/work/new?research=1");
      await page.locator("textarea.composer-input").waitFor();
      await page.locator('input[type="file"][aria-label="Attach files"]').setInputFiles([
        {
          name: "pilot-notes.txt",
          mimeType: "text/plain",
          buffer: Buffer.from("The pilot cut ticket volume by 18 percent in the third quarter.\n"),
        },
      ]);
      await expect(page.locator(".attachment-strip")).toContainText("pilot-notes.txt");
      await sendPrompt(page, "What did the pilot change?");
      await waitForRunToFinish(page, 120_000);

      // B-183: the answer has a source and its citations check out, and still no web was searched.
      const block = page.getByRole("region", { name: "Research run" });
      await expect(block.locator(".research-basis-chip")).toHaveText("Limited sources");
      await block.getByRole("button", { name: /Research complete/ }).click();
      await expect(block).toContainText("No web search is set up");
      expect(problems.filter((problem) => problem.kind !== "http")).toEqual([]);
    } finally {
      await restoreSettings(request, settings);
      await context.close();
    }
  });

  test("web search: Ask shows a research round before it runs, and Off reads no web", async ({
    browser,
    request,
  }) => {
    test.setTimeout(180_000);
    const settings = await api<{ research: Record<string, unknown> } & Record<string, unknown>>(
      request,
      "GET",
      "/settings",
    );
    await api(request, "PUT", "/settings", {
      ...settings,
      research: { ...settings.research, web_search: "ask" },
    });
    const { context, page, problems } = await openApp(
      browser,
      { width: 1280, height: 800 },
      "light",
    );
    try {
      await page.goto("/work/new?research=1");
      await page.locator("textarea.composer-input").waitFor();
      const before = (await (await request.get(`${SEARCH_BASE_URL}/calls`)).json()) as unknown[];
      await sendPrompt(page, "What is example.com used for?");

      // One question for the round, listing its searches; nothing searched yet.
      const dialog = page.getByRole("dialog", { name: "Review the agent's proposed change" });
      await expect(dialog).toContainText("Search the web for this question");
      await expect(dialog).toContainText("example.com");
      const during = (await (await request.get(`${SEARCH_BASE_URL}/calls`)).json()) as unknown[];
      expect(during.length).toBe(before.length);
      await dialog.getByRole("button", { name: "Approve", exact: true }).click();
      await waitForRunToFinish(page, 120_000);
      const after = (await (await request.get(`${SEARCH_BASE_URL}/calls`)).json()) as unknown[];
      expect(after.length).toBeGreaterThan(before.length);

      // Off, from the chat box's ＋: the next run reads no web at all, and the
      // choice stays in view as a chip because it is not the default.
      await page.getByRole("button", { name: "Add files and options" }).click();
      await page
        .getByRole("group", { name: "Web search" })
        .getByRole("button", { name: "Off" })
        .click();
      await page.keyboard.press("Escape");
      await expect(page.getByRole("button", { name: "Web search: Off" })).toBeVisible();
      await page.goto("/work/new?research=1");
      await page.locator("textarea.composer-input").waitFor();
      await page.locator('input[type="file"][aria-label="Attach files"]').setInputFiles([
        {
          name: "pilot-notes.txt",
          mimeType: "text/plain",
          buffer: Buffer.from("The pilot cut ticket volume by 18 percent in the third quarter.\n"),
        },
      ]);
      await expect(page.locator(".attachment-strip")).toContainText("pilot-notes.txt");
      await sendPrompt(page, "What did the pilot change?");
      await waitForRunToFinish(page, 120_000);
      await expect(dialog).toHaveCount(0);
      const offCalls = (await (await request.get(`${SEARCH_BASE_URL}/calls`)).json()) as unknown[];
      expect(offCalls.length).toBe(after.length);
      const block = page.getByRole("region", { name: "Research run" });
      await expect(block.locator(".research-basis-chip")).toHaveText("Limited sources");
      expect(problems.filter((problem) => problem.kind !== "http")).toEqual([]);
    } finally {
      await restoreSettings(request, settings);
      await context.close();
    }
  });

  test("research: the Research menu picks Deep, which writes a report", async ({
    browser,
    request,
  }) => {
    test.setTimeout(240_000);
    const { context, page, problems } = await openApp(
      browser,
      { width: 1280, height: 800 },
      "light",
    );
    await page.goto("/work/new?research=1");
    await page.locator("textarea.composer-input").waitFor();
    // Claude-style menus: each choice says what it does; the keyboard works.
    const mode = page.getByRole("button", { name: /^Research: / });
    await mode.click();
    const menu = page.getByRole("menu", { name: "Research" });
    await expect(menu.getByRole("menuitemradio", { name: /Deep/ })).toContainText(
      "Plans the question, searches in rounds and writes a cited report",
    );
    await menu.getByRole("menuitemradio", { name: /Deep/ }).click();
    await expect(page.getByRole("button", { name: "Research: Deep" })).toBeFocused();
    // The format follows the mode: Deep writes a report.
    await expect(page.getByRole("button", { name: "Format: Report" })).toBeVisible();

    const before = (await (await request.get(`${SEARCH_BASE_URL}/calls`)).json()) as unknown[];
    const started = Date.now();
    await sendPrompt(page, "What is example.com used for?");
    const block = page.getByRole("region", { name: "Research run" });
    await expect(block.getByRole("button", { name: /Researching · Deep/ })).toBeVisible();
    // Progress is the work done, never a clock (the owner's review, 2026-11-08).
    await expect(block).not.toContainText(/\d:\d\d/);
    await waitForRunToFinish(page, 200_000);
    expect(Date.now() - started).toBeLessThan(190_000);

    const calls = (
      (await (await request.get(`${SEARCH_BASE_URL}/calls`)).json()) as { q?: string }[]
    ).slice(before.length);
    expect(calls.length).toBeGreaterThan(0);
    const answer = page.locator(".assistant-message .markdown-message").last();
    await expect(answer.getByRole("heading", { name: "Summary" })).toBeVisible();
    await expect(answer).toContainText("Example Domain");
    // A link to the report under the answer: Open shows it in the Report panel.
    const card = page.getByRole("region", { name: "Research report" });
    await expect(card).toContainText(/Research report · \d+ sources? · /);
    await expect(card.getByRole("button", { name: "Download PDF" })).toBeVisible();
    await card.getByRole("button", { name: "Open" }).click();
    await expect(page.getByRole("tab", { name: /Report/, selected: true })).toBeVisible();
    await expect(page.locator(".assistant-message")).not.toContainText(/minute|seconds/);
    expect(problems.filter((problem) => problem.kind !== "http")).toEqual([]);
    await context.close();
  });

  test("code graph: a real codebase indexes, answers queries and follows edits", async ({
    request,
  }) => {
    test.setTimeout(300_000);
    // This app's own backend package: ~200 Python files, a meaningful size.
    const repo = path.join(runDir(), "real-repo");
    cpSync(path.resolve(__dirname, "..", "..", "backend", "app"), path.join(repo, "app"), {
      recursive: true,
      filter: (source) => !source.includes("__pycache__"),
    });
    await api(request, "POST", "/workspaces", {
      id: "real",
      name: "real",
      path: repo,
      permission_mode: "supervised",
    }).catch(() => undefined);

    const started = Date.now();
    await api(request, "POST", "/workspaces/real/codegraph/build").catch(() => undefined);
    await expect
      .poll(
        async () =>
          (await api<{ state: string }>(request, "GET", "/workspaces/real/codegraph/status")).state,
        { timeout: 240_000, intervals: [1_000] },
      )
      .toBe("ready");
    const status = await api<Record<string, unknown>>(
      request,
      "GET",
      "/workspaces/real/codegraph/status",
    );
    test.info().annotations.push({
      type: "index",
      description: `${JSON.stringify(status)} in ${Date.now() - started} ms`,
    });

    type Ref = { id: string; label?: string; kind?: string; path?: string; line?: number };
    const find = async (query: string) =>
      (
        await api<{ results: Ref[] }>(
          request,
          "GET",
          `/workspaces/real/codegraph/search?q=${encodeURIComponent(query)}`,
        )
      ).results;

    // Search a symbol; its details carry the file and line the editor opens at,
    // and who calls it.
    const store = (await find("SessionStore")).find((item) => item.label === "SessionStore");
    expect(store, "SessionStore found").toBeTruthy();
    const details = await api<{ path?: string; line?: number; callers: Ref[] }>(
      request,
      "GET",
      `/workspaces/real/codegraph/node?id=${encodeURIComponent(store!.id)}`,
    );
    expect(details.path).toContain("memory/db.py");
    expect(details.line).toBeGreaterThan(0);
    expect(details.callers.length).toBeGreaterThan(0);

    // Impact: what a change to the store would affect, with a count.
    const impact = await api<{ count: number; file_count: number }>(
      request,
      "GET",
      `/workspaces/real/codegraph/impact?id=${encodeURIComponent(store!.id)}`,
    );
    expect(impact.count).toBeGreaterThan(0);
    expect(impact.file_count).toBeGreaterThan(1);

    // Module level: the overview names the main areas without a model.
    const view = await api<{ nodes: unknown[] }>(request, "GET", "/workspaces/real/codegraph/view");
    expect(view.nodes.length).toBeGreaterThan(0);

    // The folder tree as an architecture diagram, and why two files connect:
    // the routes call into the graph services through the imported module.
    const folders = await api<{ nodes: { id: string }[] }>(
      request,
      "GET",
      "/workspaces/real/codegraph/view?level=folders&focus=dir%3Aapp",
    );
    expect(folders.nodes.map((node) => node.id)).toContain("dir:app/codegraph");
    const link = await api<{ kinds: string[]; pairs: { target: { id: string } }[] }>(
      request,
      "GET",
      `/workspaces/real/codegraph/edge?source=${encodeURIComponent("file:app/api_graph.py")}&target=${encodeURIComponent("file:app/codegraph/services.py")}`,
    );
    expect(link.kinds).toEqual(expect.arrayContaining(["imports", "calls"]));
    expect(link.pairs.map((pair) => pair.target.id)).toContain(
      "sym:app/codegraph/services.py#resolve",
    );

    // An edit is picked up by the watcher and the new symbol becomes searchable.
    const target = path.join(repo, "app", "clock.py");
    writeFileSync(
      target,
      `${readFileSync(target, "utf8")}\n\ndef acceptance_marker_function() -> int:\n    return 1\n`,
    );
    await expect
      .poll(
        async () =>
          (await find("acceptance_marker_function")).some(
            (item) => item.label === "acceptance_marker_function",
          ),
        { timeout: 60_000, intervals: [1_000] },
      )
      .toBe(true);
  });
});
