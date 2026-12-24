/**
 * With no model ready, the new-task screen said "Set up a model" whatever the
 * reason, so Ollama simply not running sent the user into Settings to find out.
 * The card now says why, and offers the step that fixes it (UX.md §7).
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Bootstrap } from "../api/types";
import { backend } from "../api/client";
import { ModelSetupCard } from "./ModelSetupCard";

const { state } = vi.hoisted(() => ({
  state: {
    bootstrap: null as unknown,
    refresh: vi.fn(async () => undefined),
  },
}));

vi.mock("../store/app", () => ({
  useApp: (selector: (value: typeof state) => unknown) => selector(state),
}));

vi.mock("../api/client", () => ({
  backend: {
    testProvider: vi.fn(async () => ({ ok: true, message: "It answered." })),
  },
}));

type Provider = Bootstrap["providers"][number];

function withProvider(provider: Partial<Provider>, startOllama = true) {
  state.bootstrap = {
    settings: {
      selected_provider_id: "p1",
      local_models: { start_ollama: startOllama },
    },
    providers: [
      {
        id: "p1",
        name: "Ollama",
        kind: "ollama",
        model: "qwen3.5:9b",
        enabled: true,
        last_health: "unhealthy",
        api_key_configured: false,
        ...provider,
      },
    ],
  };
}

const onOpenSettings = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  state.bootstrap = null;
});

describe("ModelSetupCard", () => {
  it("offers to start Ollama when it isn't answering", async () => {
    withProvider({});
    render(<ModelSetupCard onOpenSettings={onOpenSettings} />);

    expect(screen.getByText("Ollama isn't answering")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Start Ollama" }));

    // The check starts the server first when Settings allows it.
    await waitFor(() => expect(backend.testProvider).toHaveBeenCalledWith("p1"));
    // What it learned reaches the rest of the app, which then lets a task start.
    await waitFor(() => expect(state.refresh).toHaveBeenCalled());
  });

  it("offers a cloud model instead", () => {
    withProvider({});
    render(<ModelSetupCard onOpenSettings={onOpenSettings} />);

    fireEvent.click(screen.getByRole("button", { name: "Use a cloud model" }));

    expect(onOpenSettings).toHaveBeenCalledWith("providers");
  });

  it("does not promise to start Ollama when Settings says not to", () => {
    withProvider({}, false);
    render(<ModelSetupCard onOpenSettings={onOpenSettings} />);

    expect(screen.queryByRole("button", { name: "Start Ollama" })).toBeNull();
    expect(screen.getByRole("button", { name: "Check again" })).toBeInTheDocument();
  });

  it("says what went wrong when the check fails", async () => {
    vi.mocked(backend.testProvider).mockResolvedValueOnce({
      ok: false,
      provider_id: "p1",
      checked_at: "",
      message: "Ollama is not installed on this computer.",
      models: [],
    });
    withProvider({});
    render(<ModelSetupCard onOpenSettings={onOpenSettings} />);

    fireEvent.click(screen.getByRole("button", { name: "Start Ollama" }));

    expect(
      await screen.findByText("Ollama is not installed on this computer."),
    ).toBeInTheDocument();
  });

  it("asks for the key when OpenRouter has none", () => {
    withProvider({ kind: "openrouter", name: "OpenRouter", last_health: "unknown" });
    render(<ModelSetupCard onOpenSettings={onOpenSettings} />);

    expect(screen.getByText("OpenRouter needs an API key")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add the key" }));
    expect(onOpenSettings).toHaveBeenCalledWith("providers");
  });

  it("offers the first check when the model has never been checked", () => {
    withProvider({ last_health: "unknown" });
    render(<ModelSetupCard onOpenSettings={onOpenSettings} />);

    expect(screen.getByText("Check qwen3.5:9b before the first task")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Check the model" }));
    expect(backend.testProvider).toHaveBeenCalledWith("p1");
  });

  it("sends set-up to Settings when no model is chosen", () => {
    render(<ModelSetupCard onOpenSettings={onOpenSettings} />);

    expect(screen.getByText("No model is ready yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Set up a model" }));
    expect(onOpenSettings).toHaveBeenCalledWith("providers");
  });

  describe("above a saved task", () => {
    const onUseCurrent = vi.fn();
    const gone = { noun: "task", provider: undefined, onUseCurrent };

    it("says its model is gone, and carries on with the current one", () => {
      withProvider({ last_health: "healthy" });
      render(<ModelSetupCard onOpenSettings={onOpenSettings} task={gone} />);

      expect(screen.getByText("The model this task used is no longer set up")).toBeInTheDocument();
      expect(screen.getByText(/carry on with qwen3.5:9b/)).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Use the current model" }));
      expect(onUseCurrent).toHaveBeenCalled();
    });

    it("does not offer a current model that is not ready either", () => {
      withProvider({ last_health: "unhealthy" });
      render(<ModelSetupCard onOpenSettings={onOpenSettings} task={gone} />);

      expect(screen.queryByRole("button", { name: "Use the current model" })).toBeNull();
      expect(screen.getByRole("button", { name: "Set up a model" })).toBeInTheDocument();
    });

    it("offers the current model beside fixing the task's own", () => {
      withProvider({ last_health: "healthy" });
      const own = {
        ...(state.bootstrap as Bootstrap).providers[0],
        id: "p2",
        model: "gemma4:12b",
        last_health: "unhealthy" as const,
      };
      render(<ModelSetupCard onOpenSettings={onOpenSettings} task={{ ...gone, provider: own }} />);

      fireEvent.click(screen.getByRole("button", { name: "Start Ollama" }));
      expect(backend.testProvider).toHaveBeenCalledWith("p2");
      expect(screen.getByRole("button", { name: "Use the current model" })).toBeInTheDocument();
    });
  });
});
