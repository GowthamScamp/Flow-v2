import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AppSettings, Bootstrap } from "../../api/types";
import { SETTINGS_SECTIONS } from "../settingsSections";
import { CodeGraphSection } from "./CodeGraphSection";
import { DesktopSection } from "./DesktopSection";
import { LimitSection } from "./LimitSection";
import { PrivacySection } from "./PrivacySection";
import { NumberRow, SelectRow, ToggleRow } from "./rows";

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
    expect(screen.queryByLabelText("Restore window and panels")).not.toBeInTheDocument();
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

    expect(screen.getByLabelText("Restore window and panels")).toBeInTheDocument();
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
 * Semantic memory got an embedded backend that needs no Qdrant server, and the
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

    expect((screen.getByLabelText("Vector storage") as HTMLSelectElement).value).toBe("local");
  });

  it("records the chosen backend in the draft", () => {
    const setDraft = vi.fn();
    render(<PrivacySection draft={withMemory("local")} setDraft={setDraft} />);

    fireEvent.change(screen.getByLabelText("Vector storage"), { target: { value: "server" } });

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

  it("opens Vector memory on the memory switch, not on retention rows", () => {
    // "Privacy & retention" and "Vector memory" rendered the same page, so the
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
    expect(screen.queryByLabelText("Vector storage")).not.toBeInTheDocument();
  });

  it("still offers to test the embedded store", () => {
    // Local does not mean nothing can go wrong: the first test downloads the
    // embedding model, which is the slowest and most failure-prone step there
    // is, and finding that out at index time is worse than finding it here.
    render(<PrivacySection draft={withMemory("local")} setDraft={vi.fn()} />);

    expect(screen.getByRole("button", { name: /Test/ })).toBeEnabled();
  });
});
