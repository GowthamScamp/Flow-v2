import { describe, expect, it } from "vitest";
import { providerNeedsApiKey, providerOrder, providerPresets } from "./providers";

describe("provider presets", () => {
  it("offers OpenRouter as a recommended first-run cloud option", () => {
    expect(providerOrder).toEqual([
      "openrouter",
      "anthropic",
      "ollama",
      "vllm",
      "openai_compatible",
    ]);
    expect(providerPresets.openrouter).toMatchObject({
      label: "OpenRouter",
      url: "https://openrouter.ai/api/v1",
      model: "openrouter/free",
      recommended: true,
    });
  });

  it("requires a key for cloud adapters", () => {
    expect(providerNeedsApiKey("ollama")).toBe(false);
    expect(providerNeedsApiKey("openrouter")).toBe(true);
    expect(providerNeedsApiKey("anthropic")).toBe(true);
    expect(providerNeedsApiKey("openai_compatible")).toBe(false);
    expect(providerNeedsApiKey("vllm")).toBe(false);
  });
});
