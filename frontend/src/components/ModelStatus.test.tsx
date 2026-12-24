import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { ModelRuntimeStatus, ProviderProfile } from "../api/types";
import { useModelRuntime } from "../store/modelRuntime";
import { useSession } from "../store/session";
import { ModelStatus, formatBytes, processorOf } from "./ModelStatus";

vi.mock("../api/client", () => ({
  backend: {
    providerRuntime: vi.fn(),
    loadModel: vi.fn(),
    unloadModel: vi.fn(),
  },
}));

const LOCAL = {
  id: "local",
  name: "Ollama",
  kind: "ollama",
  model: "qwen3.5:2b",
  capabilities: { raw: [] },
} as unknown as ProviderProfile;

function status(over: Partial<ModelRuntimeStatus> = {}): ModelRuntimeStatus {
  return {
    provider_id: "local",
    kind: "ollama",
    model: "qwen3.5:2b",
    state: "ready",
    managed: true,
    message: null,
    size_bytes: 2_741_963_323,
    vram_bytes: 2_741_963_323,
    context_length: 32_768,
    expires_at: "2319-01-30T13:18:35Z",
    unloaded_by_user: false,
    ...over,
  };
}

function show(provider: ProviderProfile | undefined = LOCAL) {
  return render(
    <ModelStatus
      provider={provider}
      label="Ollama · qwen3.5:2b"
      healthy
      keepLoaded="until_close"
      useIntegratedGpu
      onOpenSettings={vi.fn()}
    />,
  );
}

describe("ModelStatus", () => {
  beforeEach(() => {
    vi.mocked(backend.providerRuntime).mockReset();
    vi.mocked(backend.loadModel).mockReset();
    vi.mocked(backend.unloadModel).mockReset();
    useModelRuntime.setState({ providerId: null, status: null, pending: null, error: null });
    useSession.setState({ busy: false, modelStatus: null });
  });

  it("shows a loaded model with its memory, where it runs and how long it stays", async () => {
    vi.mocked(backend.providerRuntime).mockResolvedValue(status());
    show();

    const chip = await screen.findByRole("button", { name: "Model: qwen3.5:2b" });
    expect(chip).toHaveClass("ok");
    fireEvent.click(chip);
    expect(await screen.findByText("2.6 GB")).toBeInTheDocument();
    expect(screen.getByText("GPU")).toBeInTheDocument();
    expect(screen.getByText("32,768 tokens")).toBeInTheDocument();
    expect(screen.getByText("Until Flow closes")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Unload from memory" })).toBeEnabled();
  });

  it("unloads from the popover, and offers Load once it is out of memory", async () => {
    vi.mocked(backend.providerRuntime).mockResolvedValue(status());
    vi.mocked(backend.unloadModel).mockResolvedValue(
      status({ state: "unloaded", size_bytes: null, vram_bytes: null, unloaded_by_user: true }),
    );
    vi.mocked(backend.loadModel).mockResolvedValue(status());
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Model: qwen3.5:2b" }));

    fireEvent.click(await screen.findByRole("button", { name: "Unload from memory" }));

    await waitFor(() => expect(backend.unloadModel).toHaveBeenCalledWith("local"));
    expect(
      await screen.findByRole("button", { name: "Model: qwen3.5:2b · not loaded" }),
    ).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Load now" }));
    await waitFor(() => expect(backend.loadModel).toHaveBeenCalledWith("local"));
  });

  it("shows a turn's own loading report at once, with a pulsing state", async () => {
    vi.mocked(backend.providerRuntime).mockResolvedValue(
      status({ state: "unloaded", size_bytes: null, vram_bytes: null }),
    );
    show();
    await screen.findByRole("button", { name: "Model: qwen3.5:2b · not loaded" });

    act(() =>
      useSession.setState({
        busy: true,
        modelStatus: {
          state: "loading",
          model: "qwen3.5:2b",
          message: "Loading qwen3.5:2b into memory…",
        },
      }),
    );

    const chip = screen.getByRole("button", { name: "Model: Loading qwen3.5:2b…" });
    expect(chip).toHaveClass("busy");
    expect(screen.getByRole("status")).toHaveTextContent("Loading qwen3.5:2b…");
  });

  it("says plainly when Ollama is not running", async () => {
    vi.mocked(backend.providerRuntime).mockResolvedValue(
      status({
        state: "offline",
        managed: false,
        size_bytes: null,
        vram_bytes: null,
        message: "Ollama isn't installed. Install it from ollama.com.",
      }),
    );
    show();

    const chip = await screen.findByRole("button", { name: "Model: Ollama is not running" });
    expect(chip).toHaveClass("bad");
    fireEvent.click(chip);
    expect(await screen.findByText(/Install it from ollama.com/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Load now" })).toBeInTheDocument();
  });

  it("suggests the GPU when an outside Ollama reads on the CPU", async () => {
    vi.mocked(backend.providerRuntime).mockResolvedValue(status({ managed: false, vram_bytes: 0 }));
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Model: qwen3.5:2b" }));

    expect(await screen.findByText("CPU")).toBeInTheDocument();
    expect(screen.getByText(/quit the Ollama app, then choose Load now/)).toBeInTheDocument();
  });

  it("asks nothing of a cloud model, and offers no memory actions", async () => {
    show({ ...LOCAL, id: "cloud", kind: "openrouter", model: "openrouter/free" });
    fireEvent.click(screen.getByRole("button", { name: "Model: Ollama · qwen3.5:2b" }));

    // Not "nothing is kept on this computer": the task and its files are.
    expect(
      await screen.findByText(
        "Runs in the cloud on OpenRouter: what you send to it leaves this computer.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Unload from memory" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Load now" })).toBeNull();
  });

  it("says a model in Ollama's own cloud is not on this computer", async () => {
    show({ ...LOCAL, id: "ollama-cloud", model: "glm-5:cloud" });
    fireEvent.click(screen.getByRole("button", { name: "Model: Ollama · qwen3.5:2b" }));

    expect(await screen.findByText("Ollama · cloud")).toBeInTheDocument();
    expect(screen.getByText(/leaves this computer/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Load now" })).toBeNull();
  });

  it("reports memory and processor split the way Ollama does", () => {
    expect(formatBytes(2_741_963_323)).toBe("2.6 GB");
    expect(formatBytes(300 * 1024 ** 2)).toBe("300 MB");
    expect(processorOf(status({ vram_bytes: 0 }))).toBe("CPU");
    expect(processorOf(status({ size_bytes: 100, vram_bytes: 40 }))).toBe("40% GPU, the rest CPU");
  });
});
