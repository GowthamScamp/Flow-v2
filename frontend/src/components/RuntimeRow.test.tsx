import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Bootstrap } from "../api/types";
import { backend } from "../api/client";
import { RuntimeRow, runtimeHealth } from "./RuntimeRow";

vi.mock("../api/client", () => ({ backend: { testProvider: vi.fn() } }));
vi.mock("../store/app", () => ({
  useApp: (selector: (state: { refresh: () => Promise<void> }) => unknown) =>
    selector({ refresh: async () => undefined }),
}));

const provider = {
  id: "p1",
  kind: "ollama",
  model: "qwen3.5:9b",
  enabled: true,
  last_health: "healthy",
  api_key_configured: false,
} as Bootstrap["providers"][number];

const bootstrap = {
  settings: { selected_provider_id: "p1" },
  providers: [provider],
} as unknown as Bootstrap;

describe("RuntimeRow", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it.each([
    [true, "It answered.", 6_000],
    // Longer, because there is something to do about it.
    [false, "Ollama is not running.", 20_000],
  ])("says how a check went, then uncovers the list again (ok: %s)", async (ok, message, ms) => {
    vi.mocked(backend.testProvider).mockResolvedValue({
      ok,
      message,
      provider_id: "p1",
      checked_at: "",
      models: [],
    });
    render(<RuntimeRow bootstrap={bootstrap} onOpenSettings={vi.fn()} />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Check the model connection" }));
    });
    expect(screen.getByRole("status")).toHaveTextContent(message);

    act(() => vi.advanceTimersByTime(ms - 100));
    expect(screen.getByRole("status")).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(200));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it.each([
    ["qwen3.5:9b", "On this device · ready"],
    ["glm-5:cloud", "Cloud · ready"],
  ])("says where %s runs", (model, where) => {
    render(
      <RuntimeRow
        bootstrap={{ ...bootstrap, providers: [{ ...provider, model }] } as Bootstrap}
        onOpenSettings={vi.fn()}
      />,
    );
    expect(screen.getByText(where)).toBeInTheDocument();
  });

  it("tells ready, failed, not checked and not set up apart", () => {
    expect(runtimeHealth(provider)).toBe("ready");
    expect(runtimeHealth({ ...provider, last_health: "unhealthy" })).toBe("failed");
    expect(runtimeHealth({ ...provider, last_health: "unknown" })).toBe("unverified");
    expect(runtimeHealth({ ...provider, model: " " })).toBe("unconfigured");
    expect(runtimeHealth({ ...provider, kind: "openrouter" })).toBe("unconfigured");
    expect(runtimeHealth(undefined)).toBe("unconfigured");
  });
});
