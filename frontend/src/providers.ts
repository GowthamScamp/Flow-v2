import type { ProviderKind } from "./api/types";

export interface ProviderPreset {
  label: string;
  name: string;
  url: string;
  model: string;
  description: string;
  badge: string;
  recommended?: boolean;
}

export interface ProviderTemplate extends ProviderPreset {
  id: ProviderKind;
  kind: ProviderKind;
}

export const providerOrder: ProviderKind[] = [
  "openrouter",
  "anthropic",
  "ollama",
  "vllm",
  "openai_compatible",
];

export const providerPresets: Record<ProviderKind, ProviderPreset> = {
  openai_compatible: {
    label: "OpenAI-compatible",
    name: "Custom provider",
    url: "https://api.openai.com/v1",
    model: "",
    description: "OpenAI, LM Studio or a custom endpoint",
    badge: "AI",
  },
  anthropic: {
    label: "Anthropic",
    name: "Anthropic",
    url: "https://api.anthropic.com",
    model: "",
    description: "Cloud · Claude thinking and documents",
    badge: "AN",
  },
  openrouter: {
    label: "OpenRouter",
    name: "OpenRouter",
    url: "https://openrouter.ai/api/v1",
    model: "openrouter/free",
    description: "Cloud · one key, many models",
    badge: "OR",
    recommended: true,
  },
  ollama: {
    label: "Ollama",
    name: "Local Ollama",
    url: "http://127.0.0.1:11434",
    model: "",
    description: "Local · private inference",
    badge: "OL",
  },
  vllm: {
    label: "vLLM",
    name: "Local vLLM",
    url: "http://127.0.0.1:8000/v1",
    model: "",
    description: "Managed safetensors or external server",
    badge: "VL",
  },
};

export function providerNeedsApiKey(kind: ProviderKind): boolean {
  return kind === "openrouter" || kind === "anthropic";
}

export const providerTemplates: ProviderTemplate[] = providerOrder.map((kind) => ({
  id: kind,
  kind,
  ...providerPresets[kind],
}));
