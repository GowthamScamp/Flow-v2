import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ChevronDown, FileText, Gauge, Globe, SlidersHorizontal, X } from "lucide-react";
import { useConversationModel } from "../../store/conversationModel";
import {
  hasRules,
  MAX_SITES,
  NO_RULES,
  normalizeSite,
  useResearchRun,
  type Recency,
  type ReportStyle,
  type ResearchPreset,
  type SourceRules,
} from "../../store/researchRun";

const PRESETS: { value: ResearchPreset; label: string; hint: string }[] = [
  { value: "quick", label: "Quick", hint: "a few sources, starts at once" },
  { value: "standard", label: "Standard", hint: "plan to review, one reflect round" },
  { value: "deep", label: "Deep", hint: "more sources and rounds" },
];

const STYLES: { value: ReportStyle; label: string; hint: string }[] = [
  { value: "detailed", label: "Detailed report", hint: "findings, an evidence table, limits" },
  { value: "brief", label: "Brief", hint: "a short answer and the key points" },
  { value: "comparison", label: "Comparison", hint: "options side by side, per criterion" },
  { value: "literature", label: "Literature review", hint: "lines of research and findings" },
  { value: "fact_check", label: "Fact-check", hint: "a verdict, evidence for and against" },
];

const RECENCY: { value: Recency | ""; label: string }[] = [
  { value: "", label: "Any time" },
  { value: "day", label: "Past day" },
  { value: "week", label: "Past week" },
  { value: "month", label: "Past month" },
  { value: "year", label: "Past year" },
];

type SiteList = "only" | "prefer" | "exclude";

const SITE_LISTS: { key: SiteList; label: string; hint: string }[] = [
  { key: "only", label: "Only these sites", hint: "Nothing else is searched or read." },
  { key: "prefer", label: "Prefer", hint: "Ranked first when they answer." },
  { key: "exclude", label: "Never use", hint: "Never searched, read or cited." },
];

function optionalNumber(value: string): number | undefined {
  const parsed = Number(value);
  return value.trim() && Number.isFinite(parsed) && parsed > 0 ? parsed : undefined;
}

function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

function rulesSummary(rules: SourceRules): string {
  const sites = rules.only.length + rules.prefer.length + rules.exclude.length;
  const parts = [
    sites ? plural(sites, "site") : "",
    rules.recency ? (RECENCY.find((item) => item.value === rules.recency)?.label ?? "") : "",
  ].filter(Boolean);
  return parts.join(" · ");
}

/** One list of sites: removable chips and a field that adds what is typed. */
function SiteField({
  list,
  label,
  hint,
  rules,
  onChange,
}: {
  list: SiteList;
  label: string;
  hint: string;
  rules: SourceRules;
  onChange: (rules: SourceRules) => void;
}) {
  const id = useId();
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const sites = rules[list];

  function add(raw: string): boolean {
    const entries = raw
      .split(/[\s,]+/)
      .map((item) => item.trim())
      .filter(Boolean);
    if (!entries.length) return true;
    let next = { ...rules };
    for (const entry of entries) {
      const site = normalizeSite(entry);
      if (!site) {
        setError(`“${entry}” is not a site name such as example.com.`);
        return false;
      }
      if (list !== "exclude" && next.exclude.includes(site)) {
        setError(`${site} is under Never use; remove it there first.`);
        return false;
      }
      if (next[list].includes(site)) continue;
      if (next[list].length >= MAX_SITES) {
        setError(`At most ${MAX_SITES} sites in one list.`);
        return false;
      }
      next = { ...next, [list]: [...next[list], site] };
      // A site never used cannot also be the only one, or preferred.
      if (list === "exclude") {
        next = {
          ...next,
          only: next.only.filter((item) => item !== site),
          prefer: next.prefer.filter((item) => item !== site),
        };
      }
    }
    setError("");
    onChange(next);
    return true;
  }

  return (
    <div className="research-site-field" role="group" aria-labelledby={`${id}-label`}>
      <span id={`${id}-label`} className="research-site-label">
        {label}
      </span>
      <div className="research-site-input">
        {sites.map((site) => (
          <span className="research-site-chip" key={site}>
            {site}
            <button
              type="button"
              aria-label={`Remove ${site} from ${label}`}
              onClick={() => onChange({ ...rules, [list]: sites.filter((item) => item !== site) })}
            >
              <X aria-hidden size={10} />
            </button>
          </span>
        ))}
        <input
          value={text}
          placeholder={sites.length ? "" : "example.com"}
          aria-label={`Add a site to ${label}`}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-error` : `${id}-hint`}
          onChange={(event) => {
            setText(event.target.value);
            if (error) setError("");
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === ",") {
              event.preventDefault();
              if (add(text)) setText("");
            } else if (event.key === "Backspace" && !text && sites.length) {
              onChange({ ...rules, [list]: sites.slice(0, -1) });
            }
          }}
          onBlur={() => {
            if (text.trim() && add(text)) setText("");
          }}
        />
      </div>
      {error ? (
        <p id={`${id}-error`} className="research-site-error" role="alert">
          {error}
        </p>
      ) : (
        <p id={`${id}-hint`} className="research-site-hint">
          {hint}
        </p>
      )}
    </div>
  );
}

/** Depth, report style, source rules and budgets for the next research run,
 * as pills in the composer's toolbar. What each choice means is its tooltip
 * and its description to assistive technology. */
export function ResearchOptions() {
  const preset = useResearchRun((state) => state.preset);
  const style = useResearchRun((state) => state.style);
  const setPreset = useResearchRun((state) => state.setPreset);
  const setStyle = useResearchRun((state) => state.setStyle);
  const presetHint = PRESETS.find((item) => item.value === preset)?.hint ?? "";
  const styleHint = STYLES.find((item) => item.value === style)?.hint ?? "";

  return (
    <div className="research-options" role="group" aria-label="Research options">
      <label className="research-pill" title={`Depth: ${presetHint}`}>
        <Gauge aria-hidden size={14} />
        <span className="sr-only">Depth</span>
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
        <ChevronDown aria-hidden size={12} />
      </label>
      <label className="research-pill" title={`Report: ${styleHint}`}>
        <FileText aria-hidden size={14} />
        <span className="sr-only">Report</span>
        <select
          value={style}
          onChange={(event) => setStyle(event.target.value as ReportStyle)}
          aria-describedby="research-style-hint"
        >
          {STYLES.map((item) => (
            <option key={item.value} value={item.value}>
              {item.label}
            </option>
          ))}
        </select>
        <ChevronDown aria-hidden size={12} />
      </label>
      <ResearchRulesAndBudgets />
      <span id="research-preset-hint" className="sr-only">
        {presetHint}
      </span>
      <span id="research-style-hint" className="sr-only">
        {styleHint}
      </span>
    </div>
  );
}

/**
 * A pill that opens a panel above the composer. A click anywhere else, or
 * Escape, closes it, as a menu would.
 */
function Popover({
  label,
  icon,
  badge,
  className,
  children,
}: {
  label: string;
  icon: ReactNode;
  badge?: string;
  className?: string;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDetailsElement>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!open) return;
    const close = (event: Event) => {
      const details = ref.current;
      if (!details) return;
      if (event instanceof KeyboardEvent) {
        if (event.key !== "Escape") return;
        details.open = false;
        details.querySelector("summary")?.focus();
        return;
      }
      if (event.target instanceof Node && !details.contains(event.target)) details.open = false;
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  return (
    <details
      ref={ref}
      className={["research-pill", "research-popover", className].filter(Boolean).join(" ")}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>
        {icon}
        {label}
        {badge && <span className="research-rules-badge">{badge}</span>}
      </summary>
      <div className="research-popover-panel">{children}</div>
    </details>
  );
}

/** The run's source rules and budgets, each behind its own pill. */
function ResearchRulesAndBudgets() {
  const budgets = useResearchRun((state) => state.budgets);
  const rules = useResearchRun((state) => state.rules);
  const setBudgets = useResearchRun((state) => state.setBudgets);
  const setRules = useResearchRun((state) => state.setRules);
  // A local model costs nothing to run: a spending cap would be noise.
  const local = useConversationModel((state) => state.local);
  const active = hasRules(rules);

  return (
    <>
      <Popover
        label="Sources"
        icon={<Globe aria-hidden size={14} />}
        badge={active ? rulesSummary(rules) : undefined}
        className="research-source-rules"
      >
        <div className="research-site-field">
          <label htmlFor="research-recency" className="research-site-label">
            Published
          </label>
          <select
            id="research-recency"
            value={rules.recency ?? ""}
            onChange={(event) =>
              setRules({ ...rules, recency: (event.target.value || null) as Recency | null })
            }
          >
            {RECENCY.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </div>
        {SITE_LISTS.map((item) => (
          <SiteField
            key={item.key}
            list={item.key}
            label={item.label}
            hint={item.hint}
            rules={rules}
            onChange={setRules}
          />
        ))}
        <div className="research-rules-footer">
          <p>
            Rules hold for every search result, page and paper, and the report says which applied.
            Files you attach and links you paste are always read.
          </p>
          {active && (
            <button
              type="button"
              className="research-rules-clear"
              onClick={() => setRules(NO_RULES)}
            >
              Clear source rules
            </button>
          )}
        </div>
      </Popover>
      <Popover
        label="Budgets"
        icon={<SlidersHorizontal aria-hidden size={14} />}
        className="research-budgets"
      >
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
        {!local && (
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
        )}
        <p>
          Budgets only lower the preset&apos;s limits. When one is reached the run writes up what it
          has.
        </p>
      </Popover>
    </>
  );
}
