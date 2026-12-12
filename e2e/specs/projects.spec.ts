/**
 * A conversation started from a project's page stays in that project, in any
 * mode, whatever was on screen before the project was opened (the owner's
 * review, 2026-11-14: "it doesn't stay in the project, by default it saves in
 * the normal chat").
 *
 * The owner opens a project from the sidebar, usually while reading another
 * conversation, and starts a new one with the project's button. Each case
 * checks where the conversation was saved, not only where the button points.
 */
import { expect, test, type APIRequestContext } from "@playwright/test";
import path from "node:path";
import { api, ensureSeeded, openApp, sendPrompt, waitForRunToFinish } from "../support/app";

interface Row {
  id: string;
  mode: string;
  project_id: string | null;
}

const PROMPT = { chat: "Think about a short greeting.", coding: "Read the project." } as const;
// Work's conversations are still saved with the mode "chat"; the shell shows them under /work/.
const ROUTE = { chat: "work", coding: "coding" } as const;

test.beforeEach(async ({ request }) => {
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir) throw new Error("Run through the Playwright configuration.");
  await ensureSeeded(request, path.join(runDir, "workspace"));
});

async function sessionIds(request: APIRequestContext): Promise<Set<string>> {
  const { sessions } = await api<{ sessions: Row[] }>(request, "GET", "/sessions");
  return new Set(sessions.map((row) => row.id));
}

for (const mode of ["chat", "coding"] as const) {
  for (const behind of ["another conversation", "a new conversation"] as const) {
    test(`a ${mode} conversation started from a project stays in it, with ${behind} open behind the project`, async ({
      browser,
      request,
    }) => {
      // Made in Chat, like the owner's "kaggle", and used from every mode.
      const project = await api<{ id: string; name: string }>(request, "POST", "/projects", {
        name: `Stays ${mode} ${behind === "a new conversation" ? "fresh" : "behind"}`,
        origin_mode: "chat",
      });
      const app = await openApp(browser, { width: 1280, height: 860 }, "dark");
      try {
        const { page } = app;
        await page.goto(`/${ROUTE[mode]}/new`);
        let earlier: string | null = null;
        if (behind === "another conversation") {
          await sendPrompt(page, PROMPT[mode]);
          await waitForRunToFinish(page);
          await expect(page).not.toHaveURL(/\/new/);
          earlier = new URL(page.url()).pathname.split("/").at(-1) ?? null;
        }

        await page.locator(".project-row", { hasText: project.name }).click();
        await page.getByRole("button", { name: /(task|session) in this project/i }).click();
        // A fresh conversation, still marked as joining the project.
        await expect(page).toHaveURL(new RegExp(`/${ROUTE[mode]}/new\\?in=${project.id}$`));
        await expect(page.locator(".markdown-message")).toHaveCount(0);

        const before = await sessionIds(request);
        await sendPrompt(page, PROMPT[mode]);
        await waitForRunToFinish(page);
        await expect(page).not.toHaveURL(/\/new/);

        const created = [...(await sessionIds(request))].filter((id) => !before.has(id));
        expect(created, "one new conversation").toHaveLength(1);
        const row = await api<Row>(request, "GET", `/sessions/${created[0]}`);
        expect(row.project_id, "saved in the project").toBe(project.id);
        expect(row.mode).toBe(mode);
        expect(new URL(page.url()).pathname).toBe(`/${ROUTE[mode]}/${created[0]}`);

        // Listed in the project, and not among the sidebar's Recents.
        const inProject = await api<{ sessions: Row[] }>(
          request,
          "GET",
          `/sessions?project_id=${project.id}`,
        );
        expect(inProject.sessions.map((item) => item.id)).toContain(created[0]);
        const recents = await api<{ sessions: Row[] }>(
          request,
          "GET",
          "/sessions?in_project=false",
        );
        expect(recents.sessions.map((item) => item.id)).not.toContain(created[0]);

        // The conversation that was open before is left as it was.
        if (earlier) {
          const previous = await api<Row>(request, "GET", `/sessions/${earlier}`);
          expect(previous.project_id).toBeNull();
        }
        expect(app.problems).toEqual([]);
      } finally {
        await app.context.close();
      }
    });
  }
}

/**
 * Working inside a project (the owner's review, 2026-11-14): New task, from
 * the sidebar or Ctrl+N, starts the next one in the same project, and the top
 * bar reads "project / task". "Start outside the project" is the
 * way to one that is not in it.
 */
test("inside a project, New task stays in it and the top bar says where you are", async ({
  browser,
  request,
}) => {
  const project = await api<{ id: string; name: string }>(request, "POST", "/projects", {
    name: "Where am I",
    origin_mode: "chat",
  });
  const inProject = new RegExp(`/work/new\\?in=${project.id}$`);
  const crumbs = (page: import("@playwright/test").Page) =>
    page.getByRole("navigation", { name: "Breadcrumb" });
  const app = await openApp(browser, { width: 1280, height: 860 }, "dark");
  try {
    const { page } = app;

    // A conversation in the project.
    await page.goto(`/work/new?in=${project.id}`);
    await expect(crumbs(page)).toHaveText(`${project.name}/New task`);
    let before = await sessionIds(request);
    await sendPrompt(page, PROMPT.chat);
    await waitForRunToFinish(page);
    let created = [...(await sessionIds(request))].filter((id) => !before.has(id));
    expect(created).toHaveLength(1);
    const first = await api<Row & { title: string }>(request, "GET", `/sessions/${created[0]}`);
    expect(first.project_id).toBe(project.id);
    await expect(crumbs(page)).toContainText(project.name);
    // The title can still change once the model names the conversation.
    await expect
      .poll(async () => {
        const row = await api<{ title: string }>(request, "GET", `/sessions/${first.id}`);
        const shown = await crumbs(page).locator("[aria-current='page']").textContent();
        return row.title.length > 0 && shown === row.title ? "shows the title" : shown;
      })
      .toBe("shows the title");

    // The sidebar's New task starts the next one in the same project.
    await page.locator(".sidebar-new").click();
    await expect(page).toHaveURL(inProject);
    await expect(crumbs(page)).toHaveText(`${project.name}/New task`);
    await expect(page.locator(".empty-in-project")).toContainText(project.name);
    before = await sessionIds(request);
    await sendPrompt(page, PROMPT.chat);
    await waitForRunToFinish(page);
    created = [...(await sessionIds(request))].filter((id) => !before.has(id));
    expect(created).toHaveLength(1);
    expect((await api<Row>(request, "GET", `/sessions/${created[0]}`)).project_id).toBe(project.id);

    // So does Ctrl+N, with the composer focused.
    await page.locator("textarea.composer-input").focus();
    await page.keyboard.press("Control+N");
    await expect(page).toHaveURL(inProject);

    // "Start outside the project" leaves it: no breadcrumb, saved in Recents.
    await page.getByRole("button", { name: "Start outside the project" }).click();
    await expect(page).toHaveURL(/\/work\/new$/);
    await expect(crumbs(page)).toHaveCount(0);
    before = await sessionIds(request);
    await sendPrompt(page, PROMPT.chat);
    await waitForRunToFinish(page);
    created = [...(await sessionIds(request))].filter((id) => !before.has(id));
    expect(created).toHaveLength(1);
    expect((await api<Row>(request, "GET", `/sessions/${created[0]}`)).project_id).toBeNull();

    // The project's name in the top bar opens the project.
    await page.goto(`/work/${first.id}`);
    await expect(crumbs(page)).toContainText(project.name);
    await crumbs(page).getByRole("button", { name: project.name }).click();
    await expect(page).toHaveURL(new RegExp(`\\?project=${project.id}$`));
    await expect(page.getByRole("heading", { name: project.name })).toBeVisible();
    await expect(crumbs(page).locator("[aria-current='page']")).toHaveText(project.name);
    expect(app.problems).toEqual([]);
  } finally {
    await app.context.close();
  }
});
