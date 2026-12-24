import { useEffect, useState } from "react";
import type { PriceRates, ProviderProfile } from "../../api/types";
import type { DraftProps } from "./rows";

const RATE_FIELDS = ["input", "output", "cache_read", "cache_write"] as const;
const LABELS = {
  input: "Input",
  output: "Output",
  cache_read: "Cache read",
  cache_write: "Cache write",
};
type RateText = Record<(typeof RATE_FIELDS)[number], string>;

/**
 * Prices for API models. A local model costs nothing, so it is not offered.
 * Partial numeric editing stays local until the required pair is valid.
 */
export function PricingOverrides({
  draft,
  setDraft,
  providers: all,
}: DraftProps & { providers: ProviderProfile[] }) {
  const providers = all.filter((item) => item.kind !== "ollama");
  const [selected, setSelected] = useState("");
  const provider = providers.find((item) => item.id === selected);
  const key = provider ? `${provider.id}:${provider.model}` : "";
  const saved = draft.agent.pricing_overrides?.[key];
  const [rates, setRates] = useState<RateText>({
    input: "",
    output: "",
    cache_read: "",
    cache_write: "",
  });
  useEffect(() => {
    setRates({
      input: String(saved?.input ?? ""),
      output: String(saved?.output ?? ""),
      cache_read: String(saved?.cache_read ?? ""),
      cache_write: String(saved?.cache_write ?? ""),
    });
  }, [key, saved]);
  function edit(field: keyof RateText, value: string) {
    const next = { ...rates, [field]: value };
    setRates(next);
    if (!next.input.trim() || !next.output.trim()) return;
    if (
      RATE_FIELDS.some(
        (name) =>
          next[name].trim() &&
          (!Number.isFinite(Number(next[name])) ||
            Number(next[name]) < 0 ||
            Number(next[name]) > 100_000),
      )
    )
      return;
    const prices: PriceRates = {
      input: next.input,
      output: next.output,
      cache_read: next.cache_read || null,
      cache_write: next.cache_write || null,
    };
    setDraft({
      ...draft,
      agent: {
        ...draft.agent,
        pricing_overrides: { ...draft.agent.pricing_overrides, [key]: prices },
      },
    });
  }
  const outOfRange = RATE_FIELDS.find((name) => {
    const text = rates[name].trim();
    const rate = Number(text);
    return text && (!Number.isFinite(rate) || rate < 0 || rate > 100_000);
  });
  /** Why what is on screen is not what is used, if it is not. */
  const problem = outOfRange
    ? `${LABELS[outOfRange]} must be from 0 to 100,000. The last price that was is kept.`
    : RATE_FIELDS.some((name) => rates[name].trim()) && !(rates.input.trim() && rates.output.trim())
      ? "Enter both an input and an output price to use them."
      : null;
  function remove() {
    const overrides = { ...draft.agent.pricing_overrides };
    delete overrides[key];
    setDraft({ ...draft, agent: { ...draft.agent, pricing_overrides: overrides } });
  }
  return (
    <fieldset className="pricing-overrides">
      <legend>Custom pricing</legend>
      <p>
        US$ per million tokens, for API models. Overrides apply to future calls; recorded prices
        stay unchanged. Enter both input and output rates, and leave unsupported cache rates empty.
      </p>
      {providers.length === 0 ? (
        <p>Add an OpenRouter model in Providers &amp; models to set its prices.</p>
      ) : (
        <label className="setting-row">
          <span>Model</span>
          <select value={selected} onChange={(event) => setSelected(event.target.value)}>
            <option value="">Select an API model</option>
            {providers.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name} · {item.model}
              </option>
            ))}
          </select>
        </label>
      )}
      {provider && (
        <>
          {RATE_FIELDS.map((field) => (
            <label className="setting-row" key={field}>
              <span>{LABELS[field]}</span>
              <input
                type="number"
                step="any"
                min={0}
                max={100_000}
                value={rates[field]}
                onChange={(event) => edit(field, event.target.value)}
              />
            </label>
          ))}
          <p role="status">
            {problem ??
              (saved
                ? "Custom rates configured."
                : "Using the catalog's prices. A model without one is counted without a cost.")}
          </p>
          {saved && (
            <button type="button" className="secondary-action" onClick={remove}>
              Use catalog prices
            </button>
          )}
        </>
      )}
    </fieldset>
  );
}
