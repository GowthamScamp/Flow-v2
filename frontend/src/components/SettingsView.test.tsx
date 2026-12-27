/**
 * How Settings saves. Every section edits one draft that is saved whole, so
 * these pin what whole saves got wrong: an old copy undoing a newer change, a
 * second save overtaking the first, an edit lost as the window closed, and a
 * failure said where nobody was looking.
 */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { AppSettings, Bootstrap } from "../api/types";
import { useToasts } from "../store/toasts";
import { ConfirmProvider } from "./ConfirmDialog";
import { SettingsView } from "./SettingsView";
import type { Section } from "./settingsSections";

const { refresh } = vi.hoisted(() => ({ refresh: vi.fn(async () => undefined) }));

vi.mock("../store/app", () => {
  const state = { refresh, bootstrap: null };
  const useApp = (selector: (value: object) => unknown) => selector(state);
  // The stores that keep what is typed follow the privacy setting.
  return { useApp: Object.assign(useApp, { getState: () => state, subscribe: () => vi.fn() }) };
});

vi.mock("../api/client", () => ({
  backend: {
    saveSettings: vi.fn(),
    updateWorkspace: vi.fn(async () => ({})),
    session: vi.fn(async () => ({})),
  },
}));

const base = {
  updated_at: "2026-12-22T10:00:00Z",
  selected_provider_id: "a",
  selected_workspace_id: null,
  default_permission_mode: "supervised",
  appearance: {
    theme: "light",
    theme_family: "flow",
    accent: "default",
    font_scale: 1,
    reduced_motion: false,
  },
  agent: { max_turns: 20, context_window: 32768, max_output_tokens: 4096, retry_count: 3 },
  chat: { custom_instructions: "", presets: [], auto_titles: true },
  permissions: {
    defaults: { filesystem_read: "allow", filesystem_write: "ask" },
    command_allowlist: [],
    workspace_commands: { w1: ["npm test"] },
    auto_verify: true,
  },
  keyboard_shortcuts: {},
} as unknown as AppSettings;

const provider = (id: string) => ({
  id,
  name: `Model ${id}`,
  kind: "openrouter",
  model: "m",
  base_url: "https://openrouter.ai/api/v1",
  enabled: true,
  api_key_configured: true,
  last_health: "healthy",
  last_error: null,
});

function bootstrapWith(settings: AppSettings): Bootstrap {
  return {
    settings,
    providers: [provider("a"), provider("b")],
    workspaces: [
      {
        id: "w1",
        name: "Flow",
        path: "C:/flow",
        permission_mode: "supervised",
        execution_profile: "no_exec",
        permission_overrides: {},
      },
    ],
    search_profiles: [],
  } as unknown as Bootstrap;
}

function view(settings: AppSettings, section: Section) {
  return (
    <ConfirmProvider>
      <SettingsView bootstrap={bootstrapWith(settings)} initialSection={section} />
    </ConfirmProvider>
  );
}

/** The server: trims text and stamps a later time, as the real one does. */
let clock = 0;
function saved(settings: AppSettings): AppSettings {
  clock += 1;
  return {
    ...settings,
    chat: { ...settings.chat, custom_instructions: settings.chat.custom_instructions.trim() },
    updated_at: `2026-12-22T11:00:${String(clock).padStart(2, "0")}Z`,
  };
}

const sent = () => vi.mocked(backend.saveSettings).mock.calls.map(([value]) => value);

async function pass(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  clock = 0;
  refresh.mockClear();
  useToasts.setState({ toasts: [] });
  vi.mocked(backend.saveSettings)
    .mockReset()
    .mockImplementation(async (value) => saved(value));
});

afterEach(() => {
  vi.useRealTimers();
  document.documentElement.removeAttribute("style");
});

describe("SettingsView saving", () => {
  it("does not undo a permission rule that was added while Settings was open", async () => {
    // "Always allow" in a session adds a command to the same settings.
    const { rerender } = render(view(base, "appearance"));
    fireEvent.change(screen.getByLabelText("Theme"), { target: { value: "dark" } });

    const elsewhere = {
      ...base,
      permissions: {
        ...base.permissions,
        workspace_commands: { w1: ["npm test", "npm run lint"] },
      },
      updated_at: "2026-12-22T10:30:00Z",
    };
    rerender(view(elsewhere, "appearance"));
    await pass(700);

    expect(sent()).toHaveLength(1);
    expect(sent()[0].appearance.theme).toBe("dark");
    expect(sent()[0].permissions.workspace_commands).toEqual({ w1: ["npm test", "npm run lint"] });
  });

  it("keeps a permission edit when a folder's own change reloads the settings", async () => {
    const { rerender } = render(view(base, "permissions"));
    // The general rule comes first; each folder has one of its own below.
    const rule = () => screen.getAllByLabelText("Create and change files")[0];
    fireEvent.change(rule(), { target: { value: "deny" } });
    // A folder's mode saves on the folder and reloads everything.
    rerender(view({ ...base, updated_at: "2026-12-22T10:30:00Z" }, "permissions"));

    expect(rule()).toHaveValue("deny");
    await pass(700);
    expect(sent()).toHaveLength(1);
    expect(sent()[0].permissions.defaults.filesystem_write).toBe("deny");
    expect(screen.getByText("All changes saved")).toBeInTheDocument();
  });

  it("saves one at a time, so an earlier save cannot land over a later one", async () => {
    let finishFirst: (value: AppSettings) => void = () => undefined;
    vi.mocked(backend.saveSettings).mockImplementationOnce(
      () => new Promise((resolve) => (finishFirst = resolve)),
    );
    render(view(base, "appearance"));
    fireEvent.change(screen.getByLabelText("Theme"), { target: { value: "dark" } });
    await pass(700);
    fireEvent.click(screen.getByLabelText("Reduce motion"));
    await pass(700);
    expect(sent()).toHaveLength(1);

    await act(async () => finishFirst(saved(sent()[0])));
    await pass(700);

    expect(sent()).toHaveLength(2);
    expect(sent()[1].appearance).toMatchObject({ theme: "dark", reduced_motion: true });
  });

  it("leaves the space at the end of what is being typed", async () => {
    // The server trims text. Its copy used to replace the box's, so a pause
    // after a word joined it to the next one.
    render(view(base, "chat"));
    const box = screen.getByLabelText<HTMLTextAreaElement>(/Custom instructions/);
    fireEvent.change(box, { target: { value: "Keep answers " } });
    await pass(700);

    expect(sent()).toHaveLength(1);
    expect(box.value).toBe("Keep answers ");
    await pass(2_000);
    expect(sent()).toHaveLength(1);
  });

  it("keeps a chosen model chosen when another change saves after it", async () => {
    render(view(base, "providers"));
    fireEvent.click(screen.getByRole("button", { name: "Use" }));
    // In two steps, so the window redraws after the choice is saved and before
    // the delay runs out: that redraw is where the old choice was put back.
    await pass(0);
    await pass(2_000);

    expect(sent().map((value) => value.selected_provider_id)).toEqual(["b"]);
  });

  it("saves the last edit as it closes", async () => {
    const { unmount } = render(view(base, "agent"));
    fireEvent.change(screen.getByLabelText("Maximum agent turns"), { target: { value: "31" } });
    unmount();
    await pass(0);

    expect(sent()).toHaveLength(1);
    expect(sent()[0].agent.max_turns).toBe(31);
  });

  it("says so when the save on closing fails, and shows the saved look again", async () => {
    vi.mocked(backend.saveSettings).mockRejectedValue(new Error("The disk is full."));
    const { unmount } = render(view(base, "appearance"));
    fireEvent.change(screen.getByLabelText("Text size"), { target: { value: "150" } });
    expect(document.documentElement.style.fontSize).toBe("150%");
    unmount();
    await pass(0);

    expect(document.documentElement.style.fontSize).toBe("100%");
    expect(useToasts.getState().toasts).toEqual([
      expect.objectContaining({ level: "error", message: "The disk is full." }),
    ]);
  });

  it("says when another app holds the stop key that was just chosen", async () => {
    window.flowDesktop = {
      platform: "win32",
      applyDesktopSettings: vi.fn(async () => ({ stop_key_works: false })),
    } as unknown as FlowDesktopBridge;
    try {
      const chosen = {
        ...base,
        desktop: { ...base.desktop, stop_key: "Control+Alt+K" },
      } as AppSettings;
      render(view(chosen, "appearance"));
      fireEvent.click(screen.getByLabelText("Reduce motion"));
      await pass(700);

      expect(screen.getByText(/another app uses Ctrl\+Alt\+K/)).toBeInTheDocument();
    } finally {
      delete window.flowDesktop;
    }
  });

  it("says a failed save in a section that has no save line of its own", async () => {
    vi.mocked(backend.saveSettings).mockRejectedValueOnce(new Error("That model was removed."));
    render(view(base, "providers"));
    fireEvent.click(screen.getByRole("button", { name: "Use" }));
    await pass(0);

    expect(screen.getByText("That model was removed.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await pass(0);
    expect(screen.queryByText("That model was removed.")).not.toBeInTheDocument();
  });

  it("keeps saying that the desktop shell refused a preference, and tries it again", async () => {
    const applyDesktopSettings = vi.fn().mockRejectedValueOnce(new Error("Access denied."));
    applyDesktopSettings.mockResolvedValue({});
    window.flowDesktop = { applyDesktopSettings } as unknown as FlowDesktopBridge;
    try {
      render(view(base, "appearance"));
      fireEvent.click(screen.getByLabelText("Reduce motion"));
      await pass(0);
      await pass(700);
      await pass(0);
      expect(screen.getByText(/could not be applied: Access denied\./)).toBeInTheDocument();

      fireEvent.click(screen.getByRole("button", { name: "Try again" }));
      await pass(0);
      expect(applyDesktopSettings).toHaveBeenCalledTimes(2);
      expect(screen.getByText("All changes saved")).toBeInTheDocument();
    } finally {
      delete window.flowDesktop;
    }
  });

  it("forgets a failed save once the edit is taken back", async () => {
    vi.mocked(backend.saveSettings).mockRejectedValue(new Error("offline"));
    render(view(base, "appearance"));
    fireEvent.click(screen.getByLabelText("Reduce motion"));
    await pass(0);
    await pass(700);
    expect(screen.getByText("offline")).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("Reduce motion"));
    await pass(0);
    expect(screen.getByText("Changes save automatically.")).toBeInTheDocument();
  });

  it("does not stay on Saving… when an edit is taken back before it is saved", async () => {
    render(view(base, "appearance"));
    fireEvent.click(screen.getByLabelText("Reduce motion"));
    await pass(0);
    expect(screen.getByText("Saving…")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Reduce motion"));
    await pass(1_000);

    expect(sent()).toHaveLength(0);
    expect(screen.getByText("Changes save automatically.")).toBeInTheDocument();
  });

  it("reads the settings again as it opens: an old copy would be saved back whole", async () => {
    render(view(base, "appearance"));
    await pass(0);
    expect(refresh).toHaveBeenCalledOnce();
    expect(sent()).toHaveLength(0);
  });
});
