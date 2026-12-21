import { describe, expect, it } from "vitest";
import { researchCapability } from "./researchCapability";
import type { Bootstrap } from "../api/types";

function settings(research: {
  selected_search_profile_id?: string | null;
  fallback_enabled?: boolean;
}): Bootstrap["settings"] {
  return {
    research: {
      selected_search_profile_id: research.selected_search_profile_id ?? null,
      fallback_enabled: research.fallback_enabled ?? true,
    },
  } as unknown as Bootstrap["settings"];
}

describe("researchCapability", () => {
  it("reports a configured search service as verified", () => {
    const state = researchCapability(settings({ selected_search_profile_id: "px" }));

    expect(state.tone).toBe("verified");
    expect(state.title).toBe("Web verification available");
  });

  it("reports the built-in fallback when no profile is selected", () => {
    // The backend chains DuckDuckGo behind an empty selection, so this is the
    // zero-config default and the agent really is searching the web. The UI
    // used to call it "Model knowledge only" here.
    const state = researchCapability(settings({}));

    expect(state.tone).toBe("fallback");
    expect(state.title).toBe("Built-in web search");
    expect(state.detail).toMatch(/DuckDuckGo/);
  });

  it("reports no web search once the fallback is switched off", () => {
    const state = researchCapability(settings({ fallback_enabled: false }));

    expect(state.tone).toBe("");
    expect(state.title).toBe("No web search");
    // Research still reads key-free sources then; it is not model knowledge only.
    expect(state.detail).toMatch(/key-free scholarly and reference sources/);
  });

  it("prefers an explicit profile over the fallback", () => {
    const state = researchCapability(
      settings({ selected_search_profile_id: "tavily", fallback_enabled: true }),
    );

    expect(state.title).toBe("Web verification available");
  });
});
