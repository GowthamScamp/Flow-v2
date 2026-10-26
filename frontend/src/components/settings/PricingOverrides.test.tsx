import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import type { AppSettings, ProviderProfile } from "../../api/types";
import { PricingOverrides } from "./PricingOverrides";

const LOCAL = { id: "local", kind: "ollama", name: "Ollama", model: "qwen3.5:2b" };
const ROUTER = { id: "router", kind: "openrouter", name: "OpenRouter", model: "vendor/model" };

function Harness({
  providers,
  saved,
}: {
  providers: unknown[];
  saved: (draft: AppSettings) => void;
}) {
  const [draft, setDraft] = useState(
    () => ({ agent: { pricing_overrides: {} } }) as unknown as AppSettings,
  );
  return (
    <PricingOverrides
      draft={draft}
      setDraft={(next) => {
        setDraft(next);
        saved(next);
      }}
      providers={providers as ProviderProfile[]}
    />
  );
}

describe("custom pricing", () => {
  it("offers only API models: a local model costs nothing", () => {
    render(<Harness providers={[LOCAL, ROUTER]} saved={vi.fn()} />);

    const model = screen.getByRole("combobox", { name: /^Model/ });
    expect(
      within(model)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["Select an API model", "OpenRouter · vendor/model"]);
  });

  it("saves a model's rates once both are entered, and can go back to catalog prices", () => {
    const saved = vi.fn();
    render(<Harness providers={[ROUTER]} saved={saved} />);

    fireEvent.change(screen.getByRole("combobox", { name: /^Model/ }), {
      target: { value: "router" },
    });
    fireEvent.change(screen.getByRole("spinbutton", { name: /^Input/ }), {
      target: { value: "1.5" },
    });
    expect(saved).not.toHaveBeenCalled();
    fireEvent.change(screen.getByRole("spinbutton", { name: /^Output/ }), {
      target: { value: "6" },
    });

    expect(saved).toHaveBeenLastCalledWith({
      agent: {
        pricing_overrides: {
          "router:vendor/model": { input: "1.5", output: "6", cache_read: null, cache_write: null },
        },
      },
    });
    expect(screen.getByRole("status")).toHaveTextContent("Custom rates configured.");

    fireEvent.click(screen.getByRole("button", { name: "Use catalog prices" }));
    expect(saved).toHaveBeenLastCalledWith({ agent: { pricing_overrides: {} } });
  });

  it("points to Providers when there is no API model", () => {
    render(<Harness providers={[LOCAL]} saved={vi.fn()} />);

    expect(screen.getByText(/Add an OpenRouter model in Providers & models/)).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).toBeNull();
  });
});
