import { describe, expect, it } from "vitest";
import { providerNeedsApiKey, providerOrder, providerPresets, runsInCloud } from "./providers";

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

  it("knows which models run on another computer, by the names Ollama gives them", () => {
    expect(runsInCloud({ kind: "ollama", model: "qwen3.5:9b" })).toBe(false);
    expect(runsInCloud({ kind: "ollama", model: "cloudy:7b" })).toBe(false);
    expect(runsInCloud({ kind: "ollama", model: "glm-5:cloud" })).toBe(true);
    expect(runsInCloud({ kind: "ollama", model: "gpt-oss:120b-cloud" })).toBe(true);
    expect(runsInCloud({ kind: "openrouter", model: "openrouter/free" })).toBe(true);
  });

  it("asks for a key only for OpenRouter", () => {
    expect(providerNeedsApiKey("ollama")).toBe(false);
    expect(providerNeedsApiKey("openrouter")).toBe(true);
  });
});
