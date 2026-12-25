import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { Bootstrap, ProviderProfile, WorkspaceProfile } from "../api/types";
import { Onboarding } from "./Onboarding";

const provider: ProviderProfile = {
  id: "provider-1",
  name: "OpenRouter",
  kind: "openrouter",
  base_url: "https://openrouter.ai/api/v1",
  model: "openrouter/free",
  context_window: 131_072,
  max_output_tokens: 4_096,
  temperature: 0.2,
  capabilities: { tool_calling: true, vision: null, json_mode: null, raw: ["tools"] },
  enabled: true,
  last_health: "healthy",
  last_error: null,
  last_checked_at: "2026-07-23T00:00:00Z",
  created_at: "2026-07-23T00:00:00Z",
  updated_at: "2026-07-23T00:00:00Z",
  api_key_configured: true,
  api_key_masked: "sk-or-••••",
};

const workspace: WorkspaceProfile = {
  id: "workspace-1",
  name: "Flow",
  path: "C:\\Projects\\Flow",
  permission_mode: "supervised",
  execution_profile: "no_exec",
  trusted: false,
  research_enabled: false,
  permission_overrides: {},
};

const bootstrap: Bootstrap = {
  api_version: "v1",
  auth_required: true,
  onboarding_required: true,
  settings: {
    schema_version: 1,
    onboarding_completed: false,
    selected_provider_id: provider.id,
    selected_workspace_id: workspace.id,
    default_permission_mode: "supervised",
    permissions: {
      defaults: {
        filesystem_read: "allow",
        filesystem_write: "ask",
        filesystem_delete: "ask",
        terminal_access: "ask",
        shell_commands: "ask",
        code_execution: "ask",
        package_installation: "ask",
        git_read: "allow",
        git_write: "ask",
        git_remote: "ask",
        browser_automation: "ask",
        mcp_servers: "ask",
        external_apis: "ask",
        local_models: "allow",
        computer_use: "ask",
      },
    },
    agent: {
      max_turns: 20,
      context_window: 131_072,
      max_output_tokens: 4_096,
      retry_count: 3,
    },
    research: {
      selected_search_profile_id: null,
      search_backend: "disabled",
      searxng_base_url: null,
      max_sources: 20,
      fetch_timeout_seconds: 20,
      fallback_enabled: true,
      fallback_cooldown_seconds: 120,
      default_preset: "standard",
      default_format: "chat",
      max_cost_usd: 0.5,
      review_plan: true,
      clarify: true,
      worker_provider_id: null,
      web_search: "ask",
    },
    local_models: {
      start_ollama: true,
      use_integrated_gpu: true,
      load_on_start: true,
      context_window: 32_768,
      keep_loaded: "until_close",
      prepare_conversations: true,
      think_by_default: false,
    },
    code_graph: {
      enabled: true,
      auto_update: true,
      repo_map: true,
    },
    privacy: {
      retain_history: true,
      history_retention_days: 90,
      audit_enabled: true,
      audit_retention_days: 90,
      vector_memory_enabled: true,
    },
    memory: {
      enabled: false,
      backend: "local" as const,
      url: "http://127.0.0.1:6333",
      collection_prefix: "open_friday_memory",
      embedding_model: "BAAI/bge-small-en-v1.5",
      timeout_seconds: 10,
      api_key_configured: false,
    },
    appearance: {
      theme: "system",
      theme_family: "flow",
      accent: "default",
      reduced_motion: false,
      font_scale: 1,
    },
    chat: { custom_instructions: "", presets: [], auto_titles: true },
    desktop: {
      launch_on_startup: false,
      restore_window: true,
      open_logs_on_error: true,
      notify_when_done: true,
      stop_key: "Control+Alt+Shift+S",
    },
    apps: { computer_use: false, cloud_screenshots: false, browser: true, mcp: true },
    keyboard_shortcuts: {},
    updated_at: "2026-07-23T00:00:00Z",
  },
  providers: [provider],
  search_profiles: [],
  workspaces: [workspace],
  sessions: [],
  features: {},
  security: {
    credential_store: "windows_credential_manager",
    credential_store_durable: true,
    authenticated_transport: true,
  },
  memory: { enabled: false, adapter: "disabled", healthy: true },
};

const healthy = {
  ok: true,
  provider_id: provider.id,
  checked_at: "2026-07-23T00:00:00Z",
  message: "Connected successfully.",
  models: [],
};

async function reachSafetyStep() {
  fireEvent.click(screen.getByRole("button", { name: /^continue$/i }));
  expect(
    await screen.findByRole("heading", { name: /open a project folder/i }),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /continue/i }));
  expect(
    await screen.findByRole("heading", { name: /how the coding agent may act/i }),
  ).toBeInTheDocument();
}

describe("Onboarding", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(backend, "createProvider").mockResolvedValue(provider);
    vi.spyOn(backend, "updateProvider").mockResolvedValue(provider);
    vi.spyOn(backend, "testProvider").mockResolvedValue(healthy);
    vi.spyOn(backend, "bootstrap").mockResolvedValue(bootstrap);
    vi.spyOn(backend, "updateWorkspace").mockResolvedValue(workspace);
    vi.spyOn(backend, "saveSettings").mockResolvedValue(bootstrap.settings);
  });

  it("persists the selected workspace permission before completing setup", async () => {
    const onComplete = vi.fn().mockResolvedValue(undefined);
    render(<Onboarding bootstrap={bootstrap} onComplete={onComplete} />);
    await reachSafetyStep();

    fireEvent.click(screen.getByRole("radio", { name: /^plan$/i }));
    fireEvent.click(screen.getByRole("button", { name: /open workbench/i }));

    await waitFor(() =>
      expect(backend.updateWorkspace).toHaveBeenCalledWith(workspace.id, {
        permission_mode: "strict",
      }),
    );
    expect(backend.saveSettings).toHaveBeenCalledWith(
      expect.objectContaining({
        selected_provider_id: provider.id,
        selected_workspace_id: workspace.id,
        default_permission_mode: "strict",
      }),
    );
    expect(onComplete).toHaveBeenCalledOnce();
  });

  it("says it is open source, asks nobody to accept anything, and shows the license on request", async () => {
    render(<Onboarding bootstrap={bootstrap} onComplete={vi.fn()} />);
    await reachSafetyStep();

    const summary = screen.getByText(/Flow is open source under the MIT License/);
    expect(screen.queryByText(/you accept|agreement/i)).toBeNull();
    expect(screen.queryByRole("region", { name: "License text" })).not.toBeVisible();
    fireEvent.click(summary);
    expect(screen.getByRole("region", { name: "License text" })).toHaveTextContent(
      "Permission is hereby granted, free of charge",
    );
  });

  it("says that Flow can act on this computer, and how to stop it", async () => {
    render(<Onboarding bootstrap={bootstrap} onComplete={vi.fn()} />);
    await reachSafetyStep();

    // In a browser there is no key that works from any window.
    expect(screen.getByText(/only where you allow it/)).toHaveTextContent(
      "Stop, beside the message box, ends what it is doing.",
    );
    expect(screen.queryByText(/Ctrl\+Alt/)).toBeNull();
  });

  it("names the stop key that is set, in the desktop app", async () => {
    window.flowDesktop = {} as unknown as FlowDesktopBridge;
    try {
      const { settings } = bootstrap;
      const desktop = { ...settings.desktop, stop_key: "Control+Alt+K" };
      render(
        <Onboarding
          bootstrap={{ ...bootstrap, settings: { ...settings, desktop } }}
          onComplete={vi.fn()}
        />,
      );
      await reachSafetyStep();
      expect(screen.getByText(/only where you allow it/)).toHaveTextContent(
        "Ctrl+Alt+K stops everything it is doing, from any window",
      );
    } finally {
      delete window.flowDesktop;
    }
  });

  it("completes setup without requiring a provider health check", async () => {
    const onComplete = vi.fn().mockResolvedValue(undefined);
    render(<Onboarding bootstrap={bootstrap} onComplete={onComplete} />);
    await reachSafetyStep();

    fireEvent.click(screen.getByRole("button", { name: /open workbench/i }));

    await waitFor(() => expect(onComplete).toHaveBeenCalledOnce());
    expect(backend.testProvider).not.toHaveBeenCalled();
  });

  it("saves a typed provider before moving on instead of discarding it", async () => {
    // The first step offered "Continue" beside "Save provider", and Continue --
    // the prominent button -- advanced without saving, so a freshly pasted API
    // key was silently lost and setup finished with no model.
    const created = { ...provider, id: "provider-new" };
    vi.spyOn(backend, "createProvider").mockResolvedValue(created);
    const emptyBootstrap = {
      ...bootstrap,
      providers: [],
      settings: { ...bootstrap.settings, selected_provider_id: null },
    };
    render(<Onboarding bootstrap={emptyBootstrap} onComplete={vi.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: /^OpenRouter/ }));
    expect(screen.getByRole("button", { name: /save and continue/i })).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/openrouter api key/i), {
      target: { value: "sk-or-typed" },
    });
    fireEvent.click(screen.getByRole("button", { name: /save and continue/i }));

    expect(
      await screen.findByRole("heading", { name: /open a project folder/i }),
    ).toBeInTheDocument();
    expect(backend.createProvider).toHaveBeenCalledWith(
      expect.objectContaining({ kind: "openrouter", api_key: "sk-or-typed" }),
    );
  });

  it("stays on the provider step when saving fails", async () => {
    vi.spyOn(backend, "createProvider").mockRejectedValue(new Error("Key rejected"));
    const emptyBootstrap = {
      ...bootstrap,
      providers: [],
      settings: { ...bootstrap.settings, selected_provider_id: null },
    };
    render(<Onboarding bootstrap={emptyBootstrap} onComplete={vi.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: /^OpenRouter/ }));
    fireEvent.change(screen.getByLabelText(/openrouter api key/i), {
      target: { value: "sk-or-bad" },
    });
    fireEvent.click(screen.getByRole("button", { name: /save and continue/i }));

    expect(await screen.findByText("Key rejected")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /connect a model/i })).toBeInTheDocument();
  });

  it("can skip both provider and workspace configuration", async () => {
    const onComplete = vi.fn().mockResolvedValue(undefined);
    const emptyBootstrap = {
      ...bootstrap,
      providers: [],
      workspaces: [],
      settings: {
        ...bootstrap.settings,
        selected_provider_id: null,
        selected_workspace_id: null,
      },
    };
    render(<Onboarding bootstrap={emptyBootstrap} onComplete={onComplete} />);

    expect(
      screen
        .getAllByRole("button", { name: /openrouter|ollama/i })
        .map((button) => button.textContent),
    ).toEqual([expect.stringMatching(/^Ollama/), expect.stringMatching(/^OpenRouter/)]);
    fireEvent.click(screen.getByRole("button", { name: /configure later/i }));
    expect(
      await screen.findByRole("heading", { name: /open a project folder/i }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /configure later/i }));
    expect(
      await screen.findByRole("heading", { name: /how the coding agent may act/i }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /open workbench/i }));

    await waitFor(() => expect(onComplete).toHaveBeenCalledOnce());
    expect(backend.saveSettings).toHaveBeenCalledWith(
      expect.objectContaining({
        onboarding_completed: true,
        selected_provider_id: null,
        selected_workspace_id: null,
        default_permission_mode: "supervised",
      }),
    );
    expect(backend.testProvider).not.toHaveBeenCalled();
    expect(backend.createProvider).not.toHaveBeenCalled();
  });
});

it("offers OpenRouter with a required credential", async () => {
  render(
    <Onboarding
      bootstrap={{
        ...bootstrap,
        providers: [],
        settings: { ...bootstrap.settings, selected_provider_id: null },
      }}
      onComplete={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: /OpenRouter/ }));
  expect(screen.getByLabelText("OpenRouter API key")).toHaveAttribute("type", "password");
  expect(screen.queryByLabelText("Base URL")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: /Save and continue/ })).toBeDisabled();
});

it("saves an OpenRouter key before discovering its model picker options", async () => {
  const openrouter = { ...provider, id: "openrouter", api_key_configured: false, model: "" };
  vi.spyOn(backend, "createProvider").mockResolvedValue(openrouter);
  vi.spyOn(backend, "models").mockResolvedValue([
    {
      id: "openai/gpt-oss-20b:free",
      name: "gpt-oss-20b (free)",
      size: null,
      modified_at: null,
      context_window: 131072,
      capabilities: provider.capabilities,
      details: {},
    },
  ]);
  render(
    <Onboarding
      bootstrap={{
        ...bootstrap,
        providers: [],
        settings: { ...bootstrap.settings, selected_provider_id: null },
      }}
      onComplete={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: /OpenRouter/ }));
  fireEvent.change(screen.getByLabelText("OpenRouter API key"), {
    target: { value: "fixture-openrouter-key" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Discover models" }));
  await waitFor(() => expect(backend.models).toHaveBeenCalledWith("openrouter"));
  expect(backend.createProvider).toHaveBeenCalledWith(
    expect.objectContaining({ kind: "openrouter", api_key: "fixture-openrouter-key" }),
  );
  expect(await screen.findByText("Found 1 model. Choose one in Model.")).toBeInTheDocument();
  const input = screen.getByLabelText("Model");
  expect(document.getElementById(input.getAttribute("list") ?? "")).toContainHTML(
    'value="openai/gpt-oss-20b:free"',
  );
  expect(screen.getByLabelText("OpenRouter API key")).toHaveValue("");
});

describe("Onboarding for someone starting from nothing", () => {
  const empty: Bootstrap = {
    ...bootstrap,
    providers: [],
    workspaces: [],
    settings: {
      ...bootstrap.settings,
      selected_provider_id: null,
      selected_workspace_id: null,
    },
  };

  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(backend, "createProvider").mockResolvedValue({ ...provider, id: "local", model: "" });
    vi.spyOn(backend, "updateProvider").mockResolvedValue({ ...provider, id: "local" });
  });

  it("says what to do when Ollama is not there, as a problem", async () => {
    vi.spyOn(backend, "testProvider").mockResolvedValue({
      ...healthy,
      ok: false,
      message: "Ollama isn't installed.",
      code: "ollama_not_installed",
    });
    render(<Onboarding bootstrap={empty} onComplete={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Test connection" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Ollama isn't installed. Install Ollama from ollama.com; Flow starts it for you after that.",
    );
  });

  it("names only what setup has when a model is missing", async () => {
    // It said "use Pull in Edit": two buttons of a card in Settings.
    vi.spyOn(backend, "testProvider").mockResolvedValue({
      ...healthy,
      ok: false,
      message: "qwen3:8b is not installed.",
      code: "model_missing",
    });
    render(<Onboarding bootstrap={empty} onComplete={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Test connection" }));

    const said = await screen.findByRole("alert");
    expect(said).toHaveTextContent("Discover models lists the ones that are");
    expect(said).not.toHaveTextContent("Edit");
  });

  it("fills in an installed model when none was chosen, and saves it on the way on", async () => {
    vi.spyOn(backend, "models").mockResolvedValue([{ id: "qwen3:8b" }] as never);
    render(<Onboarding bootstrap={empty} onComplete={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Discover models" }));
    await waitFor(() => expect(screen.getByLabelText("Model")).toHaveValue("qwen3:8b"));

    fireEvent.click(screen.getByRole("button", { name: "Save and continue" }));

    await waitFor(() =>
      expect(backend.updateProvider).toHaveBeenCalledWith(
        "local",
        expect.objectContaining({ model: "qwen3:8b" }),
      ),
    );
  });

  it("moves the focus to each step's heading", async () => {
    render(<Onboarding bootstrap={empty} onComplete={vi.fn()} />);
    expect(screen.getByRole("heading", { level: 1 })).not.toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "Configure later" }));

    expect(screen.getByRole("heading", { name: "Open a project folder" })).toHaveFocus();
    // No folder picker in a browser: the button did nothing at all there.
    expect(screen.queryByRole("button", { name: "Browse…" })).not.toBeInTheDocument();
  });
});
