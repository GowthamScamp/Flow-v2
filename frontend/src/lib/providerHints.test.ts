import { describe, expect, it } from "vitest";
import { providerHint } from "./providerHints";

/** Every code a model's test can end with (`ProviderError.code`). */
const CODES = [
  "provider_configuration_error",
  "ollama_unavailable",
  "ollama_not_installed",
  "ollama_start_failed",
  "ollama_error",
  "model_missing",
  "provider_authentication_failed",
  "provider_payment_required",
  "provider_rate_limited",
  "provider_endpoint_or_model_missing",
  "provider_http_error",
  "provider_disabled",
  "provider_kind_invalid",
  "provider_kind_unsupported",
  "provider_inference_probe_failed",
  "provider_inference_probe_unsupported",
  "provider_unavailable",
  "provider_secret_missing",
  "model_out_of_memory",
  "provider_refused",
];

describe("providerHint", () => {
  it.each(CODES)("during setup, %s names nothing that setup does not have", (code) => {
    const hint = providerHint(code, "setup");

    expect(hint).not.toBe("");
    // Edit and Pull are buttons on a card in Settings, and Diagnostics is a
    // page there. Naming the way to it, "Settings → Diagnostics", is fine.
    expect(hint).not.toMatch(/\bEdit\b|use Pull|(?<!Settings → )Diagnostics/);
  });

  it("points to the card's own buttons in Settings", () => {
    expect(providerHint("model_missing")).toContain("use Pull in Edit");
    expect(providerHint("provider_authentication_failed")).toContain("in Edit");
  });

  it("says nothing for a code it does not know", () => {
    expect(providerHint("something_new", "setup")).toBe("");
    expect(providerHint(null)).toBe("");
  });
});
