import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../../api/client";
import type { AppSettings, ResearchUsage, UsageBreakdown, UsageSummary } from "../../api/types";
import { UsageSection } from "./UsageSection";

vi.mock("../../api/client", () => ({
  backend: { usageSummary: vi.fn(), researchRunsUsage: vi.fn() },
}));

const RESEARCH: ResearchUsage = {
  runs: [
    {
      run_id: "r2",
      session_id: "s",
      mode: "deep",
      format: "detailed",
      took_s: 181,
      budget_s: 180,
      credits: 21,
      searches: 12,
      extracts: 3,
      sources: 14,
      grounded: true,
      deadlines: ["wave2"],
      finished_at: 1_700_000_000,
    },
  ],
  modes: [
    {
      mode: "deep",
      runs: 1,
      credits: 21,
      searches: 12,
      extracts: 3,
      average_s: 181,
      over_time: 1,
    },
  ],
};

function breakdown(modes: [number, number, number], fields: Partial<UsageBreakdown> = {}) {
  const tokens = modes.reduce((sum, value) => sum + value, 0);
  const percents = modes.map((value) => (tokens ? Math.round((value * 100) / tokens) : 0));
  return {
    calls: tokens ? 3 : 0,
    tokens,
    estimated_tokens: 0,
    cost_usd: "0",
    unknown_cost_calls: 0,
    modes: (["chat", "coding", "research"] as const).map((mode, index) => ({
      mode,
      calls: modes[index] ? 1 : 0,
      tokens: modes[index],
      percent: percents[index],
    })),
    ...fields,
  };
}

const SUMMARY: UsageSummary = {
  period: "30d",
  since: 0,
  local: breakdown([600, 300, 100]),
  api: breakdown([0, 0, 2_000], { cost_usd: "0.4321", unknown_cost_calls: 1 }),
  unattributed_calls: 0,
};

const draft = { agent: { pricing_overrides: {} } } as unknown as AppSettings;

describe("Settings → Usage", () => {
  beforeEach(() => {
    vi.mocked(backend.usageSummary).mockReset().mockResolvedValue(SUMMARY);
    vi.mocked(backend.researchRunsUsage).mockReset().mockResolvedValue(RESEARCH);
  });

  it("lists research runs against their mode's time, with credits and deadlines", async () => {
    render(<UsageSection draft={draft} setDraft={vi.fn()} />);

    const card = await screen.findByRole("region", { name: "Research runs" });
    expect(
      await within(card).findByText(/1 run · 181 s on average · 21 credits/),
    ).toHaveTextContent("12 searches, 3 extracts");
    const row = within(card).getAllByRole("row")[1];
    expect(row).toHaveTextContent("Deep");
    expect(row).toHaveTextContent("181 s of 180 s");
    // The stage in words; its name in the code means nothing to a reader.
    expect(row).toHaveTextContent("Searching again");
    expect(row).not.toHaveTextContent("wave2");
  });

  it("shows local and API usage apart, each split by mode", async () => {
    render(<UsageSection draft={draft} setDraft={vi.fn()} />);

    const local = await screen.findByRole("region", { name: "Ollama" });
    const api = screen.getByRole("region", { name: "API" });
    expect(within(local).getByText("60%")).toBeInTheDocument();
    expect(within(local).getByText("30%")).toBeInTheDocument();
    expect(within(local).getByText("10%")).toBeInTheDocument();
    expect(within(api).getByText("100%")).toBeInTheDocument();
    // Cost belongs to the API card only: a local model costs nothing.
    expect(within(api).getByText("$0.43")).toBeInTheDocument();
    expect(within(local).queryByText(/\$/)).toBeNull();
    expect(within(api).getByText(/1 request had no known price/)).toBeInTheDocument();
  });

  it("asks again for the chosen period", async () => {
    render(<UsageSection draft={draft} setDraft={vi.fn()} />);
    await screen.findByRole("region", { name: "Ollama" });

    fireEvent.click(screen.getByRole("button", { name: "7 days" }));

    await waitFor(() => expect(backend.usageSummary).toHaveBeenLastCalledWith("7d"));
    expect(screen.getByRole("button", { name: "7 days" })).toHaveAttribute("aria-pressed", "true");
  });

  it("says when a provider has not answered in the period", async () => {
    vi.mocked(backend.usageSummary).mockResolvedValue({
      ...SUMMARY,
      api: breakdown([0, 0, 0]),
    });
    render(<UsageSection draft={draft} setDraft={vi.fn()} />);

    const api = await screen.findByRole("region", { name: "API" });
    expect(within(api).getByText("No API model has answered in this period.")).toBeInTheDocument();
  });

  it("offers a retry when usage cannot be read", async () => {
    vi.mocked(backend.usageSummary)
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValue(SUMMARY);
    render(<UsageSection draft={draft} setDraft={vi.fn()} />);

    fireEvent.click(await screen.findByRole("button", { name: "Retry" }));

    expect(await screen.findByRole("region", { name: "Ollama" })).toBeInTheDocument();
  });
});
