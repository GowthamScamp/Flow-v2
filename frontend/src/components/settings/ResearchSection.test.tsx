import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../../api/client";
import type { AppSettings, Bootstrap } from "../../api/types";
import { ResearchSection } from "./ResearchSection";

/**
 * Perplexica can search academic and community corpora and take framing for its
 * answering model. Neither was reachable: the adapter hardcoded `["web"]` and
 * sent no instructions, so the research mode could only ever do a web search.
 * These cover the settings half of making that real.
 */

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
  const select = screen.getByDisplayValue("tavily");
  fireEvent.change(select, { target: { value: kind } });
}

describe("ResearchSection source scoping", () => {
  beforeEach(() => {
    vi.mocked(backend.createSearchProfile)
      .mockReset()
      .mockResolvedValue({
        id: "px",
        kind: "perplexica",
      } as never);
    vi.mocked(backend.testSearchProfile)
      .mockReset()
      .mockResolvedValue({
        ok: true,
        message: "Connected",
        result_count: 3,
      } as never);
  });

  it("offers corpus scoping only for the provider that has corpora", () => {
    show();

    // Tavily, SearXNG and DuckDuckGo have no corpus concept; showing the
    // control there would store a setting that can never take effect.
    expect(screen.queryByRole("group", { name: /Search these sources/ })).not.toBeInTheDocument();

    chooseKind("perplexica");
    expect(screen.getByRole("group", { name: /Search these sources/ })).toBeInTheDocument();
  });

  it("starts on the open web, which is what the old behaviour was", () => {
    show();
    chooseKind("perplexica");

    expect(screen.getByRole("checkbox", { name: "web" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "academic" })).not.toBeChecked();
  });

  it("sends the chosen corpora when the profile is created", async () => {
    show();
    chooseKind("perplexica");
    fireEvent.click(screen.getByRole("checkbox", { name: "academic" }));
    fireEvent.click(screen.getByRole("button", { name: /Add & test search profile/ }));

    await waitFor(() =>
      expect(backend.createSearchProfile).toHaveBeenCalledWith(
        expect.objectContaining({ sources: ["web", "academic"] }),
      ),
    );
  });

  it("refuses to clear the last corpus", () => {
    // An empty list is not "search everything" -- Perplexica rejects it. The
    // control has to stop at one rather than let the user build a profile the
    // backend will refuse.
    show();
    chooseKind("perplexica");
    fireEvent.click(screen.getByRole("checkbox", { name: "web" }));

    expect(screen.getByRole("checkbox", { name: "web" })).toBeChecked();
  });

  it("sends answering instructions when given", async () => {
    show();
    chooseKind("perplexica");
    fireEvent.change(screen.getByLabelText(/Answering instructions/), {
      target: { value: "  Separate evidence from inference.  " },
    });
    fireEvent.click(screen.getByRole("button", { name: /Add & test search profile/ }));

    await waitFor(() =>
      expect(backend.createSearchProfile).toHaveBeenCalledWith(
        expect.objectContaining({ system_instructions: "Separate evidence from inference." }),
      ),
    );
  });

  it("omits instructions entirely when left blank", async () => {
    // An empty string would override whatever framing the Perplexica instance
    // is configured with, which is not the same as adding none.
    show();
    chooseKind("perplexica");
    fireEvent.click(screen.getByRole("button", { name: /Add & test search profile/ }));

    await waitFor(() => expect(backend.createSearchProfile).toHaveBeenCalled());
    const payload = vi.mocked(backend.createSearchProfile).mock.calls[0][0];
    expect(payload).not.toHaveProperty("system_instructions");
  });

  it("sends no corpus settings for a provider that cannot use them", async () => {
    show();
    chooseKind("searxng");
    fireEvent.click(screen.getByRole("button", { name: /Add & test search profile/ }));

    await waitFor(() => expect(backend.createSearchProfile).toHaveBeenCalled());
    const payload = vi.mocked(backend.createSearchProfile).mock.calls[0][0];
    expect(payload).not.toHaveProperty("sources");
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
