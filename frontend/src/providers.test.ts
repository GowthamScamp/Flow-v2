import { describe, expect, it } from "vitest";
import { providerNeedsApiKey, providerOrder, providerPresets } from "./providers";

describe("provider presets", () => {
  it("offers OpenRouter as a recommended first-run cloud option", () => {
    expect(providerOrder).toEqual(["openrouter", "ollama", "vllm"]);
    expect(providerPresets.openrouter).toMatchObject({
      label: "OpenRouter",
      url: "https://openrouter.ai/api/v1",
      model: "openrouter/free",
      recommended: true,
    });
  });

  it("requires a key only for OpenRouter", () => {
    expect(providerNeedsApiKey("ollama")).toBe(false);
    expect(providerNeedsApiKey("openrouter")).toBe(true);
    expect(providerNeedsApiKey("vllm")).toBe(false);
  });
});
