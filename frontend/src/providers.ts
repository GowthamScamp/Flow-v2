import type { ProviderKind } from "./api/types";

export interface ProviderPreset {
  label: string;
  name: string;
  url: string;
  model: string;
  description: string;
  badge: string;
}

export interface ProviderTemplate extends ProviderPreset {
  id: ProviderKind;
  kind: ProviderKind;
}

/**
 * The two ways to run a model (ADR-035): on this machine with Ollama, or
 * through OpenRouter with one API key.
 */
export const providerOrder: ProviderKind[] = ["ollama", "openrouter"];

export const providerPresets: Record<ProviderKind, ProviderPreset> = {
  ollama: {
    label: "Ollama",
    name: "Local Ollama",
    url: "http://127.0.0.1:11434",
    model: "",
    description: "Local · private, runs on this computer",
    badge: "OL",
  },
  openrouter: {
    label: "OpenRouter",
    name: "OpenRouter",
    url: "https://openrouter.ai/api/v1",
    model: "openrouter/free",
    description: "Cloud · one API key, many models",
    badge: "OR",
  },
};

export function providerNeedsApiKey(kind: ProviderKind): boolean {
  return kind === "openrouter";
}

export const providerTemplates: ProviderTemplate[] = providerOrder.map((kind) => ({
  id: kind,
  kind,
  ...providerPresets[kind],
}));
