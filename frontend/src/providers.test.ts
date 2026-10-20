import { describe, expect, it } from "vitest";
import { providerNeedsApiKey, providerOrder, providerPresets } from "./providers";

describe("provider presets", () => {
  it("offers exactly two ways to run a model: Ollama, then OpenRouter", () => {
    expect(providerOrder).toEqual(["ollama", "openrouter"]);
    expect(providerPresets.ollama).toMatchObject({
      label: "Ollama",
      url: "http://127.0.0.1:11434",
    });
    expect(providerPresets.openrouter).toMatchObject({
      label: "OpenRouter",
      url: "https://openrouter.ai/api/v1",
      model: "openrouter/free",
    });
  });

  it("asks for a key only for OpenRouter", () => {
    expect(providerNeedsApiKey("ollama")).toBe(false);
    expect(providerNeedsApiKey("openrouter")).toBe(true);
  });
});
