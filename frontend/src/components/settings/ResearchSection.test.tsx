import { fireEvent, render as renderBare, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../../api/client";
import type { AppSettings, Bootstrap } from "../../api/types";
import { ConfirmProvider } from "../ConfirmDialog";
import { ResearchSection } from "./ResearchSection";

/** Removing a service asks first, so the section needs the question's host. */
const render = (ui: ReactElement) => renderBare(<ConfirmProvider>{ui}</ConfirmProvider>);

vi.mock("../../api/client", () => ({
  backend: {
    createSearchProfile: vi.fn(),
    testSearchProfile: vi.fn(),
    updateSearchProfile: vi.fn(),
    deleteSearchProfile: vi.fn(),
  },
}));

function settings(): AppSettings {
  return {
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
    },
  } as unknown as AppSettings;
}

function show() {
  const setDraft = vi.fn();
  render(
    <ResearchSection
      bootstrap={{ search_profiles: [], providers: [] } as unknown as Bootstrap}
      refresh={vi.fn()}
      draft={settings()}
      setDraft={setDraft}
      onDeactivate={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: /Add search profile/ }));
  return { setDraft };
}

function chooseKind(kind: string) {
  const select = screen.getByLabelText("Search service");
  fireEvent.change(select, { target: { value: kind } });
}

describe("ResearchSection search services", () => {
  beforeEach(() => {
    vi.mocked(backend.createSearchProfile)
      .mockReset()
      .mockResolvedValue({ id: "sx", kind: "searxng" } as never);
    vi.mocked(backend.testSearchProfile)
      .mockReset()
      .mockResolvedValue({ ok: true, message: "Connected", result_count: 3 } as never);
  });

  it("offers the five search services, Perplexica no longer among them", () => {
    show();
    const options = within(screen.getByLabelText("Search service"))
      .getAllByRole("option")
      .map((option) => option.getAttribute("value"));
    expect(options).toEqual(["tavily", "exa", "brave", "searxng", "duckduckgo"]);
  });

  it("sends only the settings every service has", async () => {
    show();
    chooseKind("searxng");
    fireEvent.click(screen.getByRole("button", { name: /Add & test search profile/ }));

    await waitFor(() => expect(backend.createSearchProfile).toHaveBeenCalled());
    const payload = vi.mocked(backend.createSearchProfile).mock.calls[0][0];
    expect(Object.keys(payload).sort()).toEqual([
      "base_url",
      "kind",
      "max_results",
      "name",
      "timeout_seconds",
    ]);
  });
});

describe("ResearchSection selection", () => {
  it("saves the chosen search service straight away", () => {
    // The choice lived only in the draft, behind a Save button below the fold,
    // so picking a service and closing the drawer silently kept the old one.
    const onSelectProfile = vi.fn(async () => undefined);
    render(
      <ResearchSection
        bootstrap={
          {
            search_profiles: [
              {
                id: "sx",
                name: "Local SearXNG",
                kind: "searxng",
                base_url: "http://127.0.0.1:8080",
                enabled: true,
                api_key_configured: false,
                max_results: 10,
                timeout_seconds: 20,
                last_health: "healthy",
                last_error: null,
              },
            ],
            providers: [],
          } as unknown as Bootstrap
        }
        refresh={vi.fn()}
        draft={settings()}
        setDraft={vi.fn()}
        onDeactivate={vi.fn()}
        onSelectProfile={onSelectProfile}
      />,
    );

    fireEvent.click(screen.getAllByRole("radio")[1]);

    expect(onSelectProfile).toHaveBeenCalledWith(
      expect.objectContaining({ selected_search_profile_id: "sx", search_backend: "searxng" }),
    );
  });
});

describe("ResearchSection removing a service", () => {
  const profile = {
    id: "tv",
    name: "Tavily",
    kind: "tavily",
    base_url: "https://api.tavily.com",
    enabled: true,
    api_key_configured: true,
    max_results: 10,
    timeout_seconds: 20,
    last_health: "healthy",
    last_error: null,
  };

  it("asks first, because its key goes with it", async () => {
    vi.mocked(backend.deleteSearchProfile)
      .mockReset()
      .mockResolvedValue({} as never);
    const onDeactivate = vi.fn(async () => undefined);
    render(
      <ResearchSection
        bootstrap={{ search_profiles: [profile], providers: [] } as unknown as Bootstrap}
        refresh={vi.fn()}
        draft={settings()}
        setDraft={vi.fn()}
        onDeactivate={onDeactivate}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    const question = await screen.findByRole("alertdialog");
    expect(question).toHaveTextContent("Its API key is deleted with it.");
    fireEvent.click(within(question).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(backend.deleteSearchProfile).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    fireEvent.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove" }),
    );
    await waitFor(() => expect(onDeactivate).toHaveBeenCalledWith("tv"));
    expect(backend.deleteSearchProfile).toHaveBeenCalledWith("tv");
  });
});

describe("ResearchSection research runs", () => {
  function showRuns() {
    const setDraft = vi.fn();
    render(
      <ResearchSection
        bootstrap={{ search_profiles: [], providers: [] } as unknown as Bootstrap}
        refresh={vi.fn()}
        draft={settings()}
        setDraft={setDraft}
        onDeactivate={vi.fn()}
      />,
    );
    return { setDraft };
  }

  it("offers the two modes, described by their work, and a spend cap, and no plan review", () => {
    const { setDraft } = showRuns();

    const mode = screen.getByLabelText("Default mode");
    expect(
      within(mode)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["Standard · moderate research", "Deep · in-depth report"]);
    fireEvent.change(mode, { target: { value: "deep" } });
    expect(setDraft).toHaveBeenLastCalledWith(
      expect.objectContaining({ research: expect.objectContaining({ default_preset: "deep" }) }),
    );

    fireEvent.change(screen.getByLabelText("Spend cap per run (US$, API models)"), {
      target: { value: "1.25" },
    });
    expect(setDraft).toHaveBeenLastCalledWith(
      expect.objectContaining({ research: expect.objectContaining({ max_cost_usd: 1.25 }) }),
    );
    expect(screen.queryByText(/plan for approval/i)).toBeNull();
    expect(screen.queryByText(/clarifying questions/i)).toBeNull();
  });
});
