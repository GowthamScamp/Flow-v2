import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { AppSettings, Bootstrap } from "../api/types";
import { useApp } from "./app";

/**
 * Settings are saved whole. A change made outside the Settings window went out
 * on the copy read at start-up, so choosing a theme took back an "Always allow"
 * that had been answered in a task since.
 */
function settings(patch: Record<string, unknown> = {}): AppSettings {
  return {
    selected_workspace_id: "w1",
    appearance: { theme: "light", theme_family: "flow", font_scale: 1 },
    research: { web_search: "ask" },
    permissions: { workspace_commands: {} },
    updated_at: "2026-12-22T08:00:00Z",
    ...patch,
  } as unknown as AppSettings;
}

const NEWER_RULE = { workspace_commands: { w1: ["npm test"] } };

/** What the server holds: the settings here, and what has changed since. */
let stored: AppSettings;

describe("settings changed outside the Settings window", () => {
  beforeEach(() => {
    stored = settings({ permissions: NEWER_RULE, updated_at: "2026-12-22T09:00:00Z" });
    vi.spyOn(backend, "settings").mockImplementation(async () => stored);
    vi.spyOn(backend, "saveSettings").mockImplementation(async (next) => (stored = next));
    useApp.setState({ bootstrap: { settings: settings() } as Bootstrap });
  });

  const onScreen = () => useApp.getState().bootstrap?.settings;

  it.each([
    [
      "a theme",
      () => useApp.getState().saveAppearance({ theme: "dark" }),
      (saved: AppSettings) => saved.appearance.theme === "dark",
    ],
    [
      "a folder",
      () => useApp.getState().changeSettings((now) => ({ ...now, selected_workspace_id: "w2" })),
      (saved: AppSettings) => saved.selected_workspace_id === "w2",
    ],
  ])("%s keeps a rule added since this copy was read", async (_what, change, applied) => {
    await change();

    expect(stored.permissions).toEqual(NEWER_RULE);
    expect(applied(stored)).toBe(true);
    // And the copy on screen has both now.
    expect(onScreen()).toEqual(stored);
  });

  it("does not put a theme back while a second choice waits to be saved", async () => {
    const seen: unknown[] = [];
    const stop = useApp.subscribe((state) => seen.push(state.bootstrap?.settings.appearance.theme));

    await Promise.all([
      useApp.getState().saveAppearance({ theme: "dark" }),
      useApp.getState().saveAppearance({ theme: "system" }),
    ]);
    stop();

    expect(stored.appearance.theme).toBe("system");
    // Never dark again once system was chosen.
    expect(seen.slice(seen.indexOf("system"))).not.toContain("dark");
  });

  it("saves two changes made together, neither over the other", async () => {
    await Promise.all([
      useApp.getState().changeSettings((now) => ({ ...now, selected_workspace_id: "w2" })),
      useApp.getState().saveAppearance({ theme: "dark" }),
    ]);

    expect(stored).toMatchObject({
      selected_workspace_id: "w2",
      appearance: { theme: "dark" },
      permissions: NEWER_RULE,
    });
  });

  it("says when a change could not be saved, and still saves the next one", async () => {
    vi.mocked(backend.saveSettings).mockRejectedValueOnce(new Error("The database is busy."));
    const change = () =>
      useApp.getState().changeSettings((now) => ({ ...now, selected_workspace_id: "w2" }));

    await expect(change()).rejects.toThrow("The database is busy.");
    expect(onScreen()?.selected_workspace_id).toBe("w1");
    await change();

    expect(stored.selected_workspace_id).toBe("w2");
  });
});
