import { useResearchRun, type ResearchPreset } from "../../store/researchRun";

const PRESETS: { value: ResearchPreset; label: string; hint: string }[] = [
  { value: "quick", label: "Quick", hint: "a few sources, starts at once" },
  { value: "standard", label: "Standard", hint: "plan to review, one reflect round" },
  { value: "deep", label: "Deep", hint: "more sources and rounds" },
];

function optionalNumber(value: string): number | undefined {
  const parsed = Number(value);
  return value.trim() && Number.isFinite(parsed) && parsed > 0 ? parsed : undefined;
}

/** Depth and budgets for the next research run, shown under the composer. */
export function ResearchOptions() {
  const preset = useResearchRun((state) => state.preset);
  const budgets = useResearchRun((state) => state.budgets);
  const setPreset = useResearchRun((state) => state.setPreset);
  const setBudgets = useResearchRun((state) => state.setBudgets);
  const estimate = useResearchRun((state) => state.run.estimate);

  return (
    <div className="research-options">
      <label>
        Depth
        <select
          value={preset}
          onChange={(event) => setPreset(event.target.value as ResearchPreset)}
          aria-describedby="research-preset-hint"
        >
          {PRESETS.map((item) => (
            <option key={item.value} value={item.value}>
              {item.label}
            </option>
          ))}
        </select>
      </label>
      <span id="research-preset-hint" className="research-options-hint">
        {PRESETS.find((item) => item.value === preset)?.hint}
      </span>
      <details className="research-budgets">
        <summary>Budgets</summary>
        <label>
          Max sources
          <input
            type="number"
            min={1}
            max={200}
            value={budgets.maxSources ?? ""}
            placeholder="preset"
            onChange={(event) =>
              setBudgets({ ...budgets, maxSources: optionalNumber(event.target.value) })
            }
          />
        </label>
        <label>
          Max minutes
          <input
            type="number"
            min={1}
            max={120}
            value={budgets.maxMinutes ?? ""}
            placeholder="preset"
            onChange={(event) =>
              setBudgets({ ...budgets, maxMinutes: optionalNumber(event.target.value) })
            }
          />
        </label>
        <label>
          Max cost (US$)
          <input
            type="number"
            min={0}
            max={50}
            step={0.05}
            value={budgets.maxCostUsd ?? ""}
            placeholder="preset"
            onChange={(event) =>
              setBudgets({ ...budgets, maxCostUsd: optionalNumber(event.target.value) })
            }
          />
        </label>
        <p>
          Budgets only lower the preset&apos;s limits. When one is reached the run writes up what it
          has.
        </p>
      </details>
      {estimate?.costUsd !== undefined && estimate?.costUsd !== null && (
        <span className="research-options-hint">Last estimate ${estimate.costUsd.toFixed(3)}</span>
      )}
    </div>
  );
}
