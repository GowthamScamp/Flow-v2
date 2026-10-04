import type { ProviderCapabilities, ReasoningEffort, ReasoningOptions } from "../api/types";

export const unknownCapabilities: ProviderCapabilities = {
  tool_calling: null,
  vision: null,
  json_mode: null,
  reasoning: null,
  raw: [],
};
const efforts: ReasoningEffort[] = ["none", "minimal", "low", "medium", "high", "xhigh", "max"];
const fields = [
  ["tool_calling", "Tool calling"],
  ["vision", "Image input"],
  ["pdf", "PDF input"],
  ["reasoning", "Thinking"],
] as const;

export function ModelControls({
  capabilities,
  onCapabilities,
  reasoning,
  onReasoning,
  editable,
}: {
  capabilities: ProviderCapabilities;
  onCapabilities: (value: ProviderCapabilities) => void;
  reasoning: ReasoningOptions | null;
  onReasoning: (value: ReasoningOptions | null) => void;
  editable: boolean;
}) {
  const availableEfforts = efforts.filter(
    (effort) => effort !== "none" || capabilities.reasoning_mandatory !== true,
  );
  const reportedEfforts = capabilities.reasoning_efforts?.filter((effort) =>
    availableEfforts.includes(effort),
  );
  return (
    <>
      {editable && (
        <fieldset className="settings-stack">
          <legend>Model capabilities</legend>
          <p>Set these from the model's documentation when the server does not report them.</p>
          {fields.map(([key, label]) => (
            <label className="setting-row" key={key}>
              <span>{label}</span>
              <select
                value={capabilities[key] == null ? "unknown" : String(capabilities[key])}
                onChange={(event) => {
                  const next = {
                    ...capabilities,
                    [key]: event.target.value === "unknown" ? null : event.target.value === "true",
                  };
                  if (key === "reasoning" && next.reasoning !== true) {
                    next.reasoning_efforts = null;
                    onReasoning(null);
                  }
                  onCapabilities(next);
                }}
              >
                <option value="unknown">Unknown</option>
                <option value="true">Supported</option>
                <option value="false">Unsupported</option>
              </select>
            </label>
          ))}
          {capabilities.reasoning === true && (
            <fieldset>
              <legend>Supported reasoning efforts</legend>
              {availableEfforts.map((effort) => (
                <label key={effort}>
                  <input
                    type="checkbox"
                    checked={capabilities.reasoning_efforts?.includes(effort) ?? false}
                    onChange={(event) => {
                      const levels = (capabilities.reasoning_efforts ?? []).filter(
                        (item) => item !== effort,
                      );
                      if (event.target.checked) levels.push(effort);
                      onCapabilities({ ...capabilities, reasoning_efforts: levels });
                      if (reasoning?.effort && !levels.includes(reasoning.effort))
                        onReasoning(null);
                    }}
                  />{" "}
                  {effort}
                </label>
              ))}
            </fieldset>
          )}
        </fieldset>
      )}
      {capabilities.reasoning === true && !!reportedEfforts?.length && (
        <label className="setting-row">
          <span>Reasoning effort</span>
          <select
            value={reasoning?.effort ?? ""}
            onChange={(event) =>
              onReasoning(
                event.target.value ? { effort: event.target.value as ReasoningEffort } : null,
              )
            }
          >
            <option value="">Model default</option>
            {reportedEfforts.map((effort) => (
              <option key={effort} value={effort}>
                {effort}
              </option>
            ))}
          </select>
        </label>
      )}
      {capabilities.reasoning === true && capabilities.thinking_budget === true && (
        <label className="setting-row">
          <span>Thinking budget</span>
          <input
            type="number"
            min={1024}
            max={1_000_000}
            step={1}
            value={reasoning?.thinking_budget ?? ""}
            placeholder="Model default"
            onChange={(event) =>
              onReasoning(
                event.target.value ? { thinking_budget: Number(event.target.value) } : null,
              )
            }
          />
        </label>
      )}
    </>
  );
}
