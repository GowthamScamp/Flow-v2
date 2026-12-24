import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import { ProviderSettingsPanel } from "./ProviderSettings";
import type { Bootstrap, ProviderProfile } from "../api/types";

/**
 * The panel that owns Test, Discover, Start and Pull had no test at all, which
 * is how it kept an `await refresh()` in a `finally` with no catch -- a failing
 * refresh threw out of the handler as an unhandled rejection and replaced the
 * result the user had just asked for.
 */
vi.mock("../api/client", () => ({
  backend: {
    testProvider: vi.fn(),
    providerCatalog: vi.fn(async () => []),
    models: vi.fn(async () => []),
    updateProvider: vi.fn(),
    createProvider: vi.fn(),
    operations: vi.fn(async () => []),
    operation: vi.fn(),
    cancelOperation: vi.fn(),
  },
}));

it("shows only discovered reasoning efforts and saves the selected default", async () => {
  const reasoningProvider = provider({
    capabilities: {
      tool_calling: true,
      vision: false,
      json_mode: false,
      reasoning: true,
      reasoning_efforts: ["low", "high"],
      thinking_budget: false,
      raw: [],
    },
  });
  vi.mocked(backend.updateProvider).mockResolvedValue(reasoningProvider);
  render(
    <ProviderSettingsPanel
      bootstrap={bootstrap({ providers: [reasoningProvider] })}
      refresh={vi.fn(async () => {})}
      onSelect={vi.fn(async () => {})}
      onRuntimeChange={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Edit" }));
  const control = screen.getByLabelText("Reasoning effort");
  expect(screen.queryByRole("option", { name: "medium" })).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Thinking budget")).not.toBeInTheDocument();
  fireEvent.change(control, { target: { value: "high" } });
  fireEvent.click(screen.getByRole("button", { name: "Save provider" }));
  await waitFor(() =>
    expect(backend.updateProvider).toHaveBeenCalledWith(
      "ollama",
      expect.objectContaining({ reasoning: { effort: "high" } }),
    ),
  );
});

it("hides reasoning controls on a model without thinking", () => {
  renderPanel();
  fireEvent.click(screen.getByRole("button", { name: "Edit" }));
  expect(screen.queryByLabelText("Reasoning effort")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Thinking budget")).not.toBeInTheDocument();
});

vi.mock("./ConfirmDialog", () => ({
  useConfirm: () => vi.fn(async () => true),
}));

function provider(over: Partial<ProviderProfile> = {}): ProviderProfile {
  return {
    id: "ollama",
    name: "Ollama",
    kind: "ollama",
    base_url: "http://127.0.0.1:11434",
    model: "qwen3:8b",
    api_key_configured: false,
    context_window: 32_768,
    max_output_tokens: 4_096,
    temperature: 0.2,
    capabilities: { tool_calling: null, vision: null, json_mode: null, reasoning: null, raw: [] },
    enabled: true,
    last_health: "unknown",
    last_error: null,
    last_checked_at: null,
    ...over,
  } as unknown as ProviderProfile;
}

function bootstrap(over: Partial<Bootstrap> = {}): Bootstrap {
  return {
    providers: [provider()],
    settings: { selected_provider_id: "ollama" },
    sessions: [],
    ...over,
  } as unknown as Bootstrap;
}

function renderPanel(refresh = vi.fn(async () => {})) {
  render(
    <ProviderSettingsPanel
      bootstrap={bootstrap()}
      refresh={refresh}
      onSelect={vi.fn(async () => {})}
      onRuntimeChange={vi.fn()}
    />,
  );
  return refresh;
}

it("edits the OpenRouter key and discovers its model catalog", async () => {
  render(
    <ProviderSettingsPanel
      bootstrap={bootstrap({
        providers: [
          provider({
            id: "openrouter",
            kind: "openrouter",
            name: "OpenRouter",
            base_url: "https://openrouter.ai/api/v1",
            model: "openrouter/free",
            api_key_configured: true,
          }),
        ],
      })}
      refresh={vi.fn(async () => {})}
      onSelect={vi.fn(async () => {})}
      onRuntimeChange={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Edit" }));
  expect(screen.getByLabelText("OpenRouter API key")).toHaveAttribute("type", "password");
  expect(screen.queryByLabelText("Base URL")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Discover" }));
  await waitFor(() => expect(backend.models).toHaveBeenCalledWith("openrouter"));
});

it("offers exactly two providers, and asks Ollama for no key", () => {
  renderPanel();
  fireEvent.click(screen.getByRole("button", { name: /Add provider profile/ }));
  const options = within(screen.getByLabelText("Provider"))
    .getAllByRole("option")
    .map((option) => option.textContent);
  expect(options).toEqual(["Ollama", "OpenRouter"]);
  expect(screen.queryByLabelText(/API key/)).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Provider"), { target: { value: "openrouter" } });
  expect(screen.getByLabelText("OpenRouter API key")).toBeInTheDocument();
});

describe("ProviderSettingsPanel connection test", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("explains how to correct provider configuration failures", async () => {
    vi.mocked(backend.testProvider).mockResolvedValue({
      ok: false,
      provider_id: "ollama",
      checked_at: "2026-10-04T00:00:00Z",
      message: "Invalid controls",
      code: "provider_configuration_error",
      models: [],
    });
    renderPanel();
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    expect(
      await screen.findByText(/Check the model, endpoint and generation controls in Edit/),
    ).toBeInTheDocument();
  });

  it("turns a failure code into an actionable next step", async () => {
    vi.mocked(backend.testProvider).mockResolvedValue({
      ok: false,
      provider_id: "ollama",
      checked_at: "2026-08-26T00:00:00Z",
      message: "Install Ollama and start its daemon.",
      code: "ollama_unavailable",
      models: [],
    });
    renderPanel();

    fireEvent.click(screen.getByRole("button", { name: "Test" }));

    expect(await screen.findByText(/Start Ollama, then test again\./)).toBeInTheDocument();
  });

  it("distinguishes a missing model from an unreachable daemon", async () => {
    vi.mocked(backend.testProvider).mockResolvedValue({
      ok: false,
      provider_id: "ollama",
      checked_at: "2026-08-26T00:00:00Z",
      message: "Ollama model 'qwen3:8b' is not installed.",
      code: "model_missing",
      models: [],
    });
    renderPanel();

    fireEvent.click(screen.getByRole("button", { name: "Test" }));

    expect(await screen.findByText(/Pull the model first/)).toBeInTheDocument();
  });

  it("shows a success message unadorned", async () => {
    vi.mocked(backend.testProvider).mockResolvedValue({
      ok: true,
      provider_id: "ollama",
      checked_at: "2026-08-26T00:00:00Z",
      message: "Connected successfully; discovered 3 model(s); streamed inference verified.",
      code: null,
      models: [],
      inference_verified: true,
    });
    renderPanel();

    fireEvent.click(screen.getByRole("button", { name: "Test" }));

    expect(await screen.findByText(/streamed inference verified/)).toBeInTheDocument();
  });

  it("keeps the test result when the follow-up refresh fails", async () => {
    vi.mocked(backend.testProvider).mockResolvedValue({
      ok: true,
      provider_id: "ollama",
      checked_at: "2026-08-26T00:00:00Z",
      message: "Connected successfully; discovered 3 model(s).",
      code: null,
      models: [],
    });
    const refresh = vi.fn(async () => {
      throw new Error("backend went away");
    });

    // The status text alone does not prove the fix: it is set before the
    // refresh runs, so it survives either way. The defect was the handler
    // rejecting, so that is what this watches for.
    const rejections: unknown[] = [];
    const onRejection = (reason: unknown) => rejections.push(reason);
    process.on("unhandledRejection", onRejection);
    try {
      renderPanel(refresh);

      fireEvent.click(screen.getByRole("button", { name: "Test" }));

      expect(await screen.findByText(/Connected successfully/)).toBeInTheDocument();
      await waitFor(() => expect(refresh).toHaveBeenCalled());
      // Let the microtask queue settle so a rejection would have been reported.
      await new Promise((resolve) => setTimeout(resolve, 0));

      expect(rejections).toEqual([]);
    } finally {
      process.off("unhandledRejection", onRejection);
    }
  });

  it("surfaces a thrown request rather than swallowing it", async () => {
    vi.mocked(backend.testProvider).mockRejectedValue(new Error("Request timed out"));
    renderPanel();

    fireEvent.click(screen.getByRole("button", { name: "Test" }));

    expect(await screen.findByText(/Request timed out/)).toBeInTheDocument();
  });
});

describe("ProviderSettingsPanel adding and downloading", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(backend.operations).mockResolvedValue([]);
  });

  function show(over: Partial<Bootstrap>, onSelect = vi.fn(async () => {})) {
    render(
      <ProviderSettingsPanel
        bootstrap={bootstrap(over)}
        refresh={vi.fn(async () => {})}
        onSelect={onSelect}
        onRuntimeChange={vi.fn()}
      />,
    );
    return onSelect;
  }

  it("uses the first model added, and tests it, without two more trips to its card", async () => {
    const saved = provider({ id: "new", model: "qwen3:8b" });
    vi.mocked(backend.createProvider).mockResolvedValue(saved);
    vi.mocked(backend.testProvider).mockResolvedValue({
      ok: true,
      provider_id: "new",
      checked_at: "2026-12-22T00:00:00Z",
      message: "Connected successfully.",
      models: [],
    });
    const onSelect = show({
      providers: [],
      settings: { selected_provider_id: null } as Bootstrap["settings"],
    });
    fireEvent.click(screen.getByRole("button", { name: /Add provider profile/ }));
    expect(screen.getByLabelText("Name")).toHaveFocus();
    expect(screen.getByRole("button", { name: "Save and test" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/^Model/), { target: { value: "qwen3:8b" } });

    fireEvent.click(screen.getByRole("button", { name: "Save and test" }));

    await waitFor(() => expect(backend.testProvider).toHaveBeenCalledWith("new"));
    expect(onSelect).toHaveBeenCalledExactlyOnceWith("new");
  });

  it("leaves the model in use alone when another is added", async () => {
    vi.mocked(backend.createProvider).mockResolvedValue(provider({ id: "new", model: "m" }));
    const onSelect = show({});
    fireEvent.click(screen.getByRole("button", { name: /Add provider profile/ }));
    fireEvent.change(screen.getByLabelText(/^Model/), { target: { value: "m" } });
    fireEvent.click(screen.getByRole("button", { name: "Save provider" }));

    await waitFor(() => expect(backend.createProvider).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByLabelText("Name")).not.toBeInTheDocument());
    expect(onSelect).not.toHaveBeenCalled();
    expect(backend.testProvider).not.toHaveBeenCalled();
  });

  it("finds the installed models of a new profile and starts from one of them", async () => {
    // Discover used to appear only after saving and coming back, so a first
    // model had to be typed from memory.
    vi.mocked(backend.createProvider).mockResolvedValue(provider({ id: "new", model: "" }));
    vi.mocked(backend.models).mockResolvedValue([
      { id: "qwen3:8b", name: "qwen3:8b", capabilities: {} },
    ] as never);
    show({ providers: [], settings: { selected_provider_id: null } as Bootstrap["settings"] });
    fireEvent.click(screen.getByRole("button", { name: /Add provider profile/ }));
    fireEvent.click(screen.getByRole("button", { name: "Discover" }));

    await waitFor(() => expect(screen.getByLabelText(/^Model/)).toHaveValue("qwen3:8b"));
    expect(backend.models).toHaveBeenCalledWith("new");
    expect(screen.getByText("Found 1 model. Choose one in Model.")).toBeInTheDocument();
  });

  it("shows a download that went on while Settings was closed, with its Cancel", async () => {
    vi.mocked(backend.operations).mockResolvedValue([
      { id: "op", provider_id: "ollama", status: "running", target: "llama3:8b", message: "" },
    ] as never);
    show({});
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));

    expect(await screen.findByRole("button", { name: "Cancel the download" })).toBeInTheDocument();
    expect(screen.getByLabelText(/Pull a model/)).toHaveValue("llama3:8b");
    expect(screen.getByRole("button", { name: "Pull" })).toBeDisabled();
  });
});
