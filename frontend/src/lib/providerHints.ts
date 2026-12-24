/**
 * What to do about a model that did not answer its test, by the code the
 * backend gives with the message (`ProviderError.code`). Prose alone could not
 * be acted on: "not running", "not downloaded" and "key rejected" all arrived
 * as a sentence. Used by Settings and by first-run setup.
 */
const HINTS: Record<string, string> = {
  provider_configuration_error: "Check the model, endpoint and generation controls in Edit.",
  ollama_unavailable: "Start Ollama, then test again.",
  ollama_not_installed: "Install Ollama from ollama.com; Flow starts it for you after that.",
  ollama_start_failed:
    "Ollama would not start. Its own message comes first here; Diagnostics has the full log.",
  ollama_error: "Ollama answered with an error; its own message comes first here.",
  model_missing: "Pull the model first: use Pull in Edit, or run `ollama pull <model>`.",
  provider_authentication_failed: "The provider rejected this API key. Check it in Edit.",
  provider_payment_required:
    "This account is out of credit. Add credit with the provider, or pick a free model.",
  provider_rate_limited:
    "The provider is limiting this key. Wait and try again, or choose a less busy model: free ones are limited hardest.",
  provider_endpoint_or_model_missing:
    "Nothing is served at that path. Check the base URL, and that the model name matches exactly.",
  provider_http_error: "The provider returned an error; its own message comes first here.",
  provider_disabled: "This profile is switched off. Enable it in Edit, then test again.",
  provider_kind_invalid:
    "This build does not support this kind of provider. Remove it and add Ollama or OpenRouter.",
  provider_kind_unsupported:
    "This build does not support this kind of provider. Remove it and add Ollama or OpenRouter.",
  provider_inference_probe_failed:
    "It answered but could not write a reply. The model may be too large to load.",
  provider_inference_probe_unsupported:
    "Only the connection was checked: this kind of model cannot be asked for a test reply.",
  provider_unavailable:
    "Nothing answered at this address. Check your connection, the base URL, and that the server is up.",
  provider_secret_missing: "No API key is stored for this profile. Add one in Edit.",
  model_out_of_memory:
    "The model needs more memory than is free. Close other apps, lower the context size in Edit, or choose a smaller model.",
  provider_refused:
    "The provider refused the request itself; the key was accepted. Choose another model.",
};

/**
 * The same, where it is said during first-run setup: there is no Edit, Pull or
 * Diagnostics there yet, only the form above the message.
 */
const SETUP_HINTS: Record<string, string> = {
  provider_configuration_error: "Check what is entered above, then test again.",
  ollama_start_failed:
    "Ollama would not start. Try starting it yourself; after setup, Settings → Diagnostics has the full log.",
  model_missing:
    "This model is not installed. Discover models lists the ones that are; you can pull another after setup, in Settings → Providers & models.",
  provider_authentication_failed: "The provider rejected this API key. Enter it again above.",
  provider_disabled:
    "This profile is switched off. Go on without it, and switch it on later in Settings → Providers & models.",
  provider_kind_invalid: "Flow does not support this kind of provider. Choose one above.",
  provider_kind_unsupported: "Flow does not support this kind of provider. Choose one above.",
  provider_secret_missing: "No API key is stored yet. Enter one above.",
  model_out_of_memory:
    "The model needs more memory than is free. Close other apps, or choose a smaller model.",
};

export function providerHint(
  code: string | null | undefined,
  place: "settings" | "setup" = "settings",
): string {
  if (!code) return "";
  return (place === "setup" ? SETUP_HINTS[code] : undefined) ?? HINTS[code] ?? "";
}
