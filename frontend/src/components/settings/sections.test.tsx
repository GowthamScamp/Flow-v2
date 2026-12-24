import { fireEvent, render as renderBare, screen, waitFor, within } from "@testing-library/react";
import { useState, type ReactElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConfirmProvider } from "../ConfirmDialog";
import type { AppSettings, Bootstrap } from "../../api/types";
import { SETTINGS_SECTIONS } from "../settingsSections";
import { CodeGraphSection } from "./CodeGraphSection";
import { DesktopSection } from "./DesktopSection";
import { LimitSection } from "./LimitSection";
import { PrivacySection } from "./PrivacySection";
import { AppearanceSection } from "./AppearanceSection";
import { ChatSection } from "./ChatSection";
import { LinesRow, NumberRow, SelectRow, TextRow, ToggleRow } from "./rows";

/** Some sections ask before they delete, so all get the question's host. */
const render = (ui: ReactElement) =>
  renderBare(ui, { wrapper: ({ children }) => <ConfirmProvider>{children}</ConfirmProvider> });

/**
 * The settings surface was one 874-line file with no test at all, which is how
 * it accumulated a nav that did not sync to the URL, a deep link that silently
 * fell back to Providers, and a theme preview that rendered five identical
 * swatches. These cover the sections carrying the newest configuration.
 */
function settings(over: Partial<AppSettings> = {}): AppSettings {
  return {
    code_graph: {
      enabled: true,
      auto_update: true,
      repo_map: false,
    },
    agent: {
      max_turns: 40,
      context_window: 48_000,
      max_output_tokens: 4096,
      retry_count: 2,
    },
    ...over,
  } as unknown as AppSettings;
}

describe("CodeGraphSection", () => {
  it("reports the watcher toggle through the draft", () => {
    const setDraft = vi.fn();
    render(<CodeGraphSection draft={settings()} setDraft={setDraft} />);

    fireEvent.click(screen.getByLabelText("Keep the graph current as files change"));

    expect(setDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        code_graph: expect.objectContaining({ auto_update: false }),
      }),
    );
  });

  it("lets the repository map be switched on, saying what it costs", () => {
    const setDraft = vi.fn();
    render(<CodeGraphSection draft={settings()} setDraft={setDraft} />);

    expect(screen.getByText(/about 1,500\s+tokens to each request/)).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Give the agent a map of the repository"));

    expect(setDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        code_graph: expect.objectContaining({ repo_map: true }),
      }),
    );
  });

  it("tells the reader the graph stays out of the repository", () => {
    render(<CodeGraphSection draft={settings()} setDraft={vi.fn()} />);

    expect(screen.getByText(/never inside the\s+repository/)).toBeInTheDocument();
    expect(screen.queryByText(/graphify/)).not.toBeInTheDocument();
  });

  it("describes the section in the index's own terms, as its heading shows", () => {
    // The description is the section's eyebrow and its line in the nav.
    const section = SETTINGS_SECTIONS.find((item) => item.id === "code-graph");

    expect(section?.description).toBeTruthy();
    expect(section?.description).not.toMatch(/graphify/i);
  });

  it("keeps every other section of the draft intact", () => {
    const setDraft = vi.fn();
    const draft = settings();
    render(<CodeGraphSection draft={draft} setDraft={setDraft} />);

    fireEvent.click(screen.getByLabelText("Enable the code graph"));

    expect(setDraft.mock.calls[0][0].agent).toBe(draft.agent);
  });
});

describe("LimitSection", () => {
  it("edits one limit without disturbing the others", () => {
    const setDraft = vi.fn();
    render(<LimitSection draft={settings()} setDraft={setDraft} />);

    fireEvent.change(screen.getByLabelText("Provider retries"), {
      target: { value: "5" },
    });

    expect(setDraft.mock.calls[0][0].agent).toEqual({
      max_turns: 40,
      context_window: 48_000,
      max_output_tokens: 4096,
      retry_count: 5,
    });
  });
});

describe("DesktopSection", () => {
  const desktopDraft = settings({
    desktop: {
      launch_on_startup: false,
      restore_window: true,
      open_logs_on_error: false,
      notify_when_done: true,
      stop_key: "Control+Alt+Shift+S",
    },
  });
  const bootstrap = {
    security: {
      credential_store: "os_keyring",
      credential_store_durable: true,
      authenticated_transport: true,
    },
  } as unknown as Bootstrap;

  afterEach(() => {
    delete window.flowDesktop;
  });

  it("does not offer the unsupported launch-at-startup setting on Linux", () => {
    Object.defineProperty(window, "flowDesktop", {
      configurable: true,
      value: { platform: "linux" },
    });
    render(<DesktopSection bootstrap={bootstrap} draft={desktopDraft} setDraft={vi.fn()} />);

    expect(screen.queryByLabelText("Launch on startup")).not.toBeInTheDocument();
    expect(screen.getByText(/launch on startup is unavailable on Linux/i)).toBeInTheDocument();
  });

  it("shows the backend and its actions under Diagnostics, not window preferences", async () => {
    // Both nav entries rendered the whole section, so Diagnostics opened on
    // window toggles and never showed the backend it was named for.
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ status: "ok", version: "9.9.9" }))),
    );
    render(
      <DesktopSection
        bootstrap={bootstrap}
        draft={desktopDraft}
        setDraft={vi.fn()}
        view="diagnostics"
      />,
    );

    expect(await screen.findByText("Running · version 9.9.9")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open logs" })).toBeInTheDocument();
    expect(
      screen.queryByLabelText("Reopen the window at its last size and place"),
    ).not.toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it("keeps the desktop entry to window behaviour", () => {
    render(
      <DesktopSection
        bootstrap={bootstrap}
        draft={desktopDraft}
        setDraft={vi.fn()}
        view="desktop"
      />,
    );

    expect(
      screen.getByLabelText("Reopen the window at its last size and place"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open logs" })).not.toBeInTheDocument();
  });

  it("keeps launch-at-startup available on supported desktop platforms", () => {
    Object.defineProperty(window, "flowDesktop", {
      configurable: true,
      value: { platform: "win32" },
    });
    render(<DesktopSection bootstrap={bootstrap} draft={desktopDraft} setDraft={vi.fn()} />);

    expect(screen.getByLabelText("Launch on startup")).toBeInTheDocument();
  });
});

describe("settings rows", () => {
  it("ignores a non-numeric entry rather than writing NaN", () => {
    const onChange = vi.fn();
    render(<NumberRow label="Turns" value={4} onChange={onChange} />);

    fireEvent.change(screen.getByLabelText("Turns"), { target: { value: "abc" } });

    expect(onChange).not.toHaveBeenCalled();
  });

  it("never passes on a number the setting cannot hold, and says which it can", () => {
    // Typing 0.9 starts with 0: passed on, it scaled the whole interface to
    // nothing and saved it that way.
    const onChange = vi.fn();
    render(
      <NumberRow label="Scale" value={1} min={0.75} max={2} step={0.05} onChange={onChange} />,
    );
    const field = screen.getByLabelText("Scale");

    fireEvent.change(field, { target: { value: "0" } });
    expect(onChange).not.toHaveBeenCalled();
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(field).toHaveAccessibleDescription("Enter a number from 0.75 to 2.");

    fireEvent.change(field, { target: { value: "0.9" } });
    expect(onChange).toHaveBeenCalledExactlyOnceWith(0.9);
    expect(field).not.toHaveAttribute("aria-invalid");
  });

  it("takes whole numbers only where the setting is one", () => {
    const onChange = vi.fn();
    render(<NumberRow label="Turns" value={20} min={1} max={200} onChange={onChange} />);

    fireEvent.change(screen.getByLabelText("Turns"), { target: { value: "2.5" } });

    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByText("Enter a whole number from 1 to 200.")).toBeInTheDocument();
  });

  it("goes back to the saved number when a wrong one is left behind", () => {
    render(<NumberRow label="Turns" value={20} min={1} max={200} onChange={vi.fn()} />);
    const field = screen.getByLabelText<HTMLInputElement>("Turns");

    fireEvent.change(field, { target: { value: "" } });
    fireEvent.blur(field);

    expect(field.value).toBe("20");
    expect(screen.queryByText(/Enter a whole number/)).not.toBeInTheDocument();
  });

  it("keeps the spaces and new lines typed into a list, and passes on its entries", () => {
    // The box was rebuilt from its trimmed entries at every keystroke, so
    // "npm " lost its space at once and a new line could not be started.
    const seen = vi.fn();
    function Harness() {
      const [lines, setLines] = useState<string[]>([]);
      return (
        <LinesRow
          label="Commands"
          lines={lines}
          maxLines={3}
          maxLength={20}
          onChange={(next) => {
            seen(next);
            setLines(next);
          }}
        />
      );
    }
    render(<Harness />);
    const box = screen.getByLabelText<HTMLTextAreaElement>("Commands");

    for (const text of ["npm", "npm ", "npm test", "npm test\n", "npm test\n  pytest"]) {
      fireEvent.change(box, { target: { value: text } });
      expect(box.value).toBe(text);
    }
    expect(seen).toHaveBeenLastCalledWith(["npm test", "pytest"]);
  });

  it("holds a list back, and says why, rather than drop what does not fit", () => {
    const onChange = vi.fn();
    render(
      <LinesRow label="Commands" lines={["a"]} maxLines={2} maxLength={5} onChange={onChange} />,
    );
    const box = screen.getByLabelText("Commands");

    fireEvent.change(box, { target: { value: "a\nb\nc" } });
    expect(screen.getByText(/Keep this to 2 lines/)).toBeInTheDocument();
    fireEvent.change(box, { target: { value: "a\ntoolong" } });
    expect(screen.getByText(/longer than 5 characters/)).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("holds text that cannot be saved, and puts the saved one back when left", () => {
    const onChange = vi.fn();
    render(
      <TextRow
        label="Name"
        value="Reviewer"
        onChange={onChange}
        check={(value) => (value.trim() ? null : "It needs a name.")}
      />,
    );
    const field = screen.getByLabelText<HTMLInputElement>("Name");

    fireEvent.change(field, { target: { value: "" } });
    expect(field.value).toBe("");
    expect(field).toHaveAccessibleDescription("It needs a name.");
    expect(onChange).not.toHaveBeenCalled();

    fireEvent.blur(field);
    expect(field.value).toBe("Reviewer");
  });

  it("restores a select whose handler rejected the new value", async () => {
    // The <select> has already moved by the time a handler can ask the user to
    // confirm, and rejecting changes no state, so nothing re-renders to put it
    // back. See the comment on SelectRow.
    render(
      <SelectRow
        label="Mode"
        value="supervised"
        options={["supervised", "full"]}
        onChange={() => false}
      />,
    );
    const select = screen.getByLabelText("Mode") as HTMLSelectElement;

    fireEvent.change(select, { target: { value: "full" } });
    await vi.waitFor(() => expect(select.value).toBe("supervised"));
  });

  it("reports a toggle as a boolean", () => {
    const onChange = vi.fn();
    render(<ToggleRow label="Enabled" checked={false} onChange={onChange} />);

    fireEvent.click(screen.getByLabelText("Enabled"));

    expect(onChange).toHaveBeenCalledWith(true);
  });
});

/**
 * Memory got an embedded backend that needs no Qdrant server, and the
 * settings screen kept asking for a server URL and an API key regardless --
 * fields that are inert for the default store, presented as though the feature
 * depended on filling them in.
 */
describe("PrivacySection", () => {
  function withMemory(backend: "local" | "server"): AppSettings {
    return settings({
      privacy: {
        retain_history: true,
        history_retention_days: 90,
        audit_enabled: true,
        audit_retention_days: 90,
        vector_memory_enabled: true,
      },
      memory: {
        enabled: true,
        backend,
        url: "http://127.0.0.1:6333",
        collection_prefix: "flow",
        embedding_model: "BAAI/bge-small-en-v1.5",
        timeout_seconds: 30,
        api_key_configured: false,
      },
    } as unknown as Partial<AppSettings>);
  }

  it("offers a choice between the embedded store and a server", () => {
    render(<PrivacySection draft={withMemory("local")} setDraft={vi.fn()} />);

    expect((screen.getByLabelText("Where memory is kept") as HTMLSelectElement).value).toBe(
      "local",
    );
  });

  it("records the chosen backend in the draft", () => {
    const setDraft = vi.fn();
    render(<PrivacySection draft={withMemory("local")} setDraft={setDraft} />);

    fireEvent.change(screen.getByLabelText("Where memory is kept"), {
      target: { value: "server" },
    });

    expect(setDraft).toHaveBeenCalledWith(
      expect.objectContaining({ memory: expect.objectContaining({ backend: "server" }) }),
    );
  });

  it("does not ask for a server URL the embedded store never contacts", () => {
    render(<PrivacySection draft={withMemory("local")} setDraft={vi.fn()} />);

    expect(screen.queryByLabelText("Qdrant URL")).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Qdrant API key/)).not.toBeInTheDocument();
  });

  it("asks for the connection details a server does need", () => {
    render(<PrivacySection draft={withMemory("server")} setDraft={vi.fn()} />);

    expect(screen.getByLabelText("Qdrant URL")).toBeInTheDocument();
    expect(screen.getByLabelText(/Qdrant API key/)).toBeInTheDocument();
  });

  it("keeps the settings both backends share", () => {
    // The embedding model and collection prefix are not server settings: the
    // embedded store uses both, and hiding them with the URL would strand the
    // only control over what gets downloaded and indexed.
    render(<PrivacySection draft={withMemory("local")} setDraft={vi.fn()} />);

    expect(screen.getByLabelText("FastEmbed model")).toBeInTheDocument();
    expect(screen.getByLabelText("Collection prefix")).toBeInTheDocument();
  });

  it("opens Memory on the memory switch, not on retention rows", () => {
    // "Privacy & retention" and "Memory" rendered the same page, so the
    // memory entry -- where the library's "turn it on" link lands -- opened on
    // four unrelated retention rows.
    const { unmount } = render(
      <PrivacySection draft={withMemory("local")} setDraft={vi.fn()} view="memory" />,
    );
    expect(screen.getByLabelText("Enabled")).toBeInTheDocument();
    expect(screen.queryByLabelText("Keep task and session history")).not.toBeInTheDocument();
    unmount();

    render(<PrivacySection draft={withMemory("local")} setDraft={vi.fn()} view="privacy" />);
    expect(screen.getByLabelText("Keep task and session history")).toBeInTheDocument();
    expect(screen.queryByLabelText("Where memory is kept")).not.toBeInTheDocument();
  });

  it("asks before a shorter limit deletes history, and waits for the whole number", async () => {
    // Saved at every keystroke, 30 went through 3 on its way, and history
    // older than three days was deleted the next time the app loaded.
    const setDraft = vi.fn();
    render(<PrivacySection draft={withMemory("local")} setDraft={setDraft} view="privacy" />);
    const field = screen.getByLabelText<HTMLInputElement>(/Delete tasks and sessions/);

    fireEvent.change(field, { target: { value: "3" } });
    fireEvent.change(field, { target: { value: "30" } });
    expect(setDraft).not.toHaveBeenCalled();
    expect(screen.getByText("Press Enter to apply.")).toBeInTheDocument();

    fireEvent.blur(field);
    let question = await screen.findByRole("alertdialog");
    expect(question).toHaveTextContent("Delete tasks and sessions older than 30 days?");
    fireEvent.click(within(question).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(field.value).toBe("90"));
    expect(setDraft).not.toHaveBeenCalled();

    fireEvent.change(field, { target: { value: "30" } });
    fireEvent.blur(field);
    question = await screen.findByRole("alertdialog");
    fireEvent.click(within(question).getByRole("button", { name: "Delete older history" }));
    await waitFor(() =>
      expect(setDraft).toHaveBeenCalledExactlyOnceWith(
        expect.objectContaining({
          privacy: expect.objectContaining({ history_retention_days: 30 }),
        }),
      ),
    );
  });

  it("keeps history longer without a question", async () => {
    const setDraft = vi.fn();
    render(<PrivacySection draft={withMemory("local")} setDraft={setDraft} view="privacy" />);
    const field = screen.getByLabelText(/Delete tasks and sessions/);

    fireEvent.change(field, { target: { value: "365" } });
    fireEvent.blur(field);

    await waitFor(() => expect(setDraft).toHaveBeenCalled());
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("has one name for memory, and folds the technical fields under Advanced", () => {
    const { container } = render(
      <PrivacySection draft={withMemory("local")} setDraft={vi.fn()} view="memory" />,
    );
    const advanced = screen.getByText("Advanced").closest("details") as HTMLDetailsElement;

    expect(advanced.open).toBe(false);
    for (const field of ["Where memory is kept", "Collection prefix", "FastEmbed model"]) {
      expect(advanced).toContainElement(screen.getByLabelText(field));
    }
    expect(advanced).not.toContainElement(screen.getByLabelText("Enabled"));
    expect(container).not.toHaveTextContent(/semantic|vector/i);
    expect(SETTINGS_SECTIONS.find((item) => item.id === "memory")?.label).toBe("Memory");
  });

  it("shows a server's address without looking for it", () => {
    render(<PrivacySection draft={withMemory("server")} setDraft={vi.fn()} view="memory" />);

    expect(screen.getByText("Advanced").closest("details")).toHaveAttribute("open");
  });

  it("still offers to test the embedded store", () => {
    // Local does not mean nothing can go wrong: the first test downloads the
    // embedding model, which is the slowest and most failure-prone step there
    // is, and finding that out at index time is worse than finding it here.
    render(<PrivacySection draft={withMemory("local")} setDraft={vi.fn()} />);

    expect(screen.getByRole("button", { name: /Test/ })).toBeEnabled();
  });
});

describe("AppearanceSection text size", () => {
  const sized = (font_scale: number) =>
    settings({
      appearance: { theme: "system", font_scale, reduced_motion: false },
    } as unknown as Partial<AppSettings>);

  it("is chosen in percent, and kept as the factor the setting holds", () => {
    const setDraft = vi.fn();
    render(<AppearanceSection draft={sized(1)} setDraft={setDraft} view="appearance" />);
    const field = screen.getByLabelText<HTMLSelectElement>("Text size");

    expect(field.selectedOptions[0]).toHaveTextContent("100%");
    const sizes = [...field.options].map((option) => option.textContent);
    expect([sizes[0], sizes.at(-1)]).toEqual(["80%", "200%"]);
    fireEvent.change(field, { target: { value: "125" } });

    expect(setDraft).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ appearance: expect.objectContaining({ font_scale: 1.25 }) }),
    );
  });

  it("still shows a size that was typed before there was a list", () => {
    render(<AppearanceSection draft={sized(1.35)} setDraft={vi.fn()} view="appearance" />);
    const field = screen.getByLabelText<HTMLSelectElement>("Text size");

    expect(field.selectedOptions[0]).toHaveTextContent("135%");
  });
});

describe("AppearanceSection shortcuts", () => {
  it("holds a combination until it is whole and free, so it cannot stop other settings saving", () => {
    const setDraft = vi.fn();
    const draft = settings({
      keyboard_shortcuts: {},
      desktop: { stop_key: "Control+Alt+Shift+S" },
    } as unknown as Partial<AppSettings>);
    render(<AppearanceSection draft={draft} setDraft={setDraft} view="shortcuts" />);
    const field = screen.getByLabelText("Toggle sidebar");

    fireEvent.change(field, { target: { value: "Mod+" } });
    expect(screen.getByText(/has an invalid shortcut/)).toBeInTheDocument();
    fireEvent.change(field, { target: { value: "Mod+K" } });
    expect(screen.getByText(/conflicts with Command palette/)).toBeInTheDocument();
    expect(setDraft).not.toHaveBeenCalled();

    fireEvent.change(field, { target: { value: "Mod+L" } });
    expect(setDraft).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ keyboard_shortcuts: { toggle_sidebar: "Mod+L" } }),
    );
  });
});

describe("ChatSection presets", () => {
  function withPreset(system_prompt: string): AppSettings {
    return settings({
      chat: {
        custom_instructions: "",
        auto_titles: true,
        presets: [{ id: "p1", name: "Reviewer", system_prompt, effort: null, model: null }],
      },
    } as unknown as Partial<AppSettings>);
  }

  it("asks before deleting a preset's instructions", async () => {
    const setDraft = vi.fn();
    render(<ChatSection draft={withPreset("Review like a senior.")} setDraft={setDraft} />);

    fireEvent.click(screen.getByRole("button", { name: "Remove preset" }));
    const question = await screen.findByRole("alertdialog");
    expect(setDraft).not.toHaveBeenCalled();
    fireEvent.click(within(question).getByRole("button", { name: "Remove" }));

    await waitFor(() =>
      expect(setDraft).toHaveBeenCalledWith(
        expect.objectContaining({ chat: expect.objectContaining({ presets: [] }) }),
      ),
    );
  });

  it("removes an empty one at once", async () => {
    const setDraft = vi.fn();
    render(<ChatSection draft={withPreset("")} setDraft={setDraft} />);

    fireEvent.click(screen.getByRole("button", { name: "Remove preset" }));

    await waitFor(() => expect(setDraft).toHaveBeenCalled());
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });
});
