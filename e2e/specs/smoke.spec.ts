/** Small scripted-provider acceptance suite shared by Windows and Linux CI. */
import { expect, test } from "@playwright/test";
import path from "node:path";
import { api, ensureSeeded, openApp, sendPrompt, waitForRunToFinish } from "../support/app";

test.beforeEach(async ({ request }) => {
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir) throw new Error("Run through the Playwright configuration.");
  await ensureSeeded(request, path.join(runDir, "workspace"));
});

for (const mode of ["chat", "coding"] as const) {
  test(`${mode} streams and persists a scripted-provider answer`, async ({ browser, request }) => {
    const app = await openApp(browser, { width: 1280, height: 800 }, "dark");
    try {
      await app.page.goto(`/${mode}/new`);
      await sendPrompt(
        app.page,
        mode === "chat" ? "Think about a short greeting." : "Read the project.",
      );
      await expect(app.page.locator(".markdown-message").first()).toContainText("Summary", {
        timeout: 60_000,
      });
      await waitForRunToFinish(app.page);
      const id = new URL(app.page.url()).pathname.split("/").at(-1);
      expect(id).toBeTruthy();
      expect(id).not.toBe("new");
      const session = await api<{ history: { role: string; content: string | null }[] }>(
        request,
        "GET",
        `/sessions/${id}`,
      );
      expect(
        session.history.some(
          (message) => message.role === "assistant" && message.content?.includes("Summary"),
        ),
      ).toBe(true);
      await app.page.reload();
      await expect(app.page.locator(".markdown-message").first()).toContainText("Summary");
      expect(app.problems).toEqual([]);
    } finally {
      await app.context.close();
    }
  });
}
