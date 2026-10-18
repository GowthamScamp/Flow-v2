import { create } from "zustand";
import type { ResearchRunOptions, ResumableResearch } from "../ws/events";

/**
 * The research run on screen: the depth and budgets chosen for the next run,
 * and everything the pipeline has reported about the current one -- stages,
 * plan, workers, progress against the budget, reflection, verification.
 *
 * Kept beside the transcript rather than in it: the run dock renders this
 * live, while the transcript keeps only the user's question and the report.
 */

export type ResearchPreset = "quick" | "standard" | "deep";
export type ReportStyle = NonNullable<ResearchRunOptions["style"]>;
export type Recency = NonNullable<ResearchRunOptions["recency"]>;

/** The sites and dates a run may use; each list holds at most `MAX_SITES`. */
export interface SourceRules {
  recency: Recency | null;
  only: string[];
  prefer: string[];
  exclude: string[];
}

export const MAX_SITES = 20;
/** Pages the user may name for one run. */
export const MAX_SOURCE_URLS = 10;

export const NO_RULES: SourceRules = { recency: null, only: [], prefer: [], exclude: [] };

const STYLES: readonly ReportStyle[] = [
  "detailed",
  "brief",
  "comparison",
  "literature",
  "fact_check",
];
const RECENCIES: readonly Recency[] = ["day", "week", "month", "year"];
const LABEL = /^(?!-)[a-z0-9-]{1,63}(?<!-)$/;

/**
 * `example.com` from `https://www.example.com/docs`, `*.example.com` or
 * `Example.com`; null for anything that is not a site name. The server
 * applies the same rule and refuses what fails it.
 */
export function normalizeSite(value: string): string | null {
  let text = value.trim().toLowerCase();
  if (!text) return null;
  if (text.includes("://")) {
    try {
      text = new URL(text).hostname;
    } catch {
      return null;
    }
  } else {
    text = text.split("/", 1)[0].split(":", 1)[0];
  }
  text = text
    .replace(/^\*\./, "")
    .replace(/^www\./, "")
    .replace(/\.$/, "");
  const labels = text.split(".");
  if (text.length > 253 || labels.length < 2) return null;
  return labels.every((label) => LABEL.test(label)) ? text : null;
}

/** An http(s) address, as the server accepts one for a page to read first. */
export function isPageUrl(value: string): boolean {
  const text = value.trim();
  if (text.length > 2048 || !/^https?:\/\/\S+$/i.test(text)) return false;
  try {
    return Boolean(new URL(text).hostname);
  } catch {
    return false;
  }
}

/** Whether any site or date rule is set. */
export function hasRules(rules: SourceRules): boolean {
  return Boolean(rules.recency || rules.only.length || rules.prefer.length || rules.exclude.length);
}

/** One of the user's own sources -- an attached file or a page they named --
 * and whether the run could read it. */
export interface UserSourceView {
  kind: "file" | "link";
  source: string;
  name: string;
  status: "read" | "skipped" | "failed";
  detail: string | null;
  chars: number | null;
}

export interface SubQuestionView {
  id: number;
  text: string;
  status: "pending" | "running" | "done" | "failed" | "skipped";
  notes: number;
  round: number;
  summary: string;
  error?: string | null;
}

export interface ResearchProgress {
  sources: number;
  notes: number;
  costUsd: number;
  elapsedS: number;
  maxSources: number;
  maxCostUsd: number;
  maxMinutes: number;
}

export interface ResearchRunView {
  /** The stage in progress, or the last one reached. */
  stage: string | null;
  done: string[];
  estimate: { costUsd: number | null; limitedSources: boolean } | null;
  plan: {
    brief: string;
    subQuestions: SubQuestionView[];
    awaiting: boolean;
    /** The pages the run will read first (editable while awaiting). */
    sourceUrls: string[];
    style: string;
    /** The site and date rules, as sentences ("" for none). */
    rules: string;
  } | null;
  progress: ResearchProgress | null;
  reflection: {
    saturated: boolean;
    gaps: string[];
    contradictions: { topic?: string; summary?: string }[];
  } | null;
  verification: {
    checked: number;
    supported: number;
    partial: number;
    unsupported: number;
    judgeFailed: boolean;
  } | null;
  clarify: string[] | null;
  steering: string[];
  limit: string | null;
  draftChars: number;
  resumed: boolean;
  userSources: UserSourceView[];
  /** What to research next, once the report is delivered. */
  followUps: string[];
}

export interface ResearchBudgets {
  maxSources?: number;
  maxMinutes?: number;
  maxCostUsd?: number;
}

const EMPTY_RUN: ResearchRunView = {
  stage: null,
  done: [],
  estimate: null,
  plan: null,
  progress: null,
  reflection: null,
  verification: null,
  clarify: null,
  steering: [],
  limit: null,
  draftChars: 0,
  resumed: false,
  userSources: [],
  followUps: [],
};

const STORAGE_KEY = "flow.research.options";

interface StoredOptions {
  preset: ResearchPreset;
  budgets: ResearchBudgets;
  style: ReportStyle;
  rules: SourceRules;
}

function sites(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  const found = value
    .map((item) => (typeof item === "string" ? normalizeSite(item) : null))
    .filter((item): item is string => item !== null);
  return [...new Set(found)].slice(0, MAX_SITES);
}

function storedRules(value: unknown): SourceRules {
  if (!value || typeof value !== "object") return NO_RULES;
  const item = value as Record<string, unknown>;
  return {
    recency: RECENCIES.includes(item.recency as Recency) ? (item.recency as Recency) : null,
    only: sites(item.only),
    prefer: sites(item.prefer),
    exclude: sites(item.exclude),
  };
}

function loadOptions(): StoredOptions {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    const parsed = raw
      ? (JSON.parse(raw) as {
          preset?: unknown;
          budgets?: unknown;
          style?: unknown;
          rules?: unknown;
        })
      : {};
    const preset =
      parsed.preset === "quick" || parsed.preset === "deep" || parsed.preset === "standard"
        ? parsed.preset
        : "standard";
    const budgets =
      parsed.budgets && typeof parsed.budgets === "object"
        ? (parsed.budgets as ResearchBudgets)
        : {};
    const style = STYLES.includes(parsed.style as ReportStyle)
      ? (parsed.style as ReportStyle)
      : "detailed";
    return { preset, budgets, style, rules: storedRules(parsed.rules) };
  } catch {
    // Storage can be unavailable (private window, blocked site data).
    return { preset: "standard", budgets: {}, style: "detailed", rules: NO_RULES };
  }
}

function saveOptions(options: StoredOptions): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(options));
  } catch {
    // A preference that cannot be stored simply resets next time.
  }
}

function userSource(value: unknown): UserSourceView | null {
  if (!value || typeof value !== "object") return null;
  const item = value as Record<string, unknown>;
  const status = String(item.status ?? "");
  if (status !== "read" && status !== "skipped" && status !== "failed") return null;
  return {
    kind: item.kind === "file" ? "file" : "link",
    source: String(item.source ?? ""),
    name: String(item.name ?? item.source ?? ""),
    status,
    detail: typeof item.detail === "string" ? item.detail : null,
    chars: typeof item.chars === "number" ? item.chars : null,
  };
}

function num(value: unknown, fallback = 0): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.map((item) => String(item)) : [];
}

function subQuestion(value: unknown): SubQuestionView | null {
  if (!value || typeof value !== "object") return null;
  const item = value as Record<string, unknown>;
  const status = String(item.status ?? "pending");
  return {
    id: num(item.id),
    text: String(item.text ?? ""),
    status: (["pending", "running", "done", "failed", "skipped"].includes(status)
      ? status
      : "pending") as SubQuestionView["status"],
    notes: num(item.notes),
    round: num(item.round),
    summary: String(item.summary ?? ""),
    error: typeof item.error === "string" ? item.error : null,
  };
}

export function applyResearchUpdate(
  run: ResearchRunView,
  kind: string,
  data: Record<string, unknown>,
): ResearchRunView {
  switch (kind) {
    case "stage": {
      const stage = String(data.stage ?? "");
      if (data.status === "done") {
        return { ...run, done: run.done.includes(stage) ? run.done : [...run.done, stage] };
      }
      return { ...run, stage };
    }
    case "estimate":
      return {
        ...run,
        estimate: {
          costUsd: typeof data.estimated_cost_usd === "number" ? data.estimated_cost_usd : null,
          limitedSources: Boolean(data.limited_sources),
        },
      };
    case "plan": {
      const subQuestions = (Array.isArray(data.sub_questions) ? data.sub_questions : [])
        .map(subQuestion)
        .filter((item): item is SubQuestionView => item !== null);
      return {
        ...run,
        clarify: null,
        plan: {
          brief: String(data.brief ?? ""),
          subQuestions,
          awaiting: Boolean(data.awaiting_confirmation),
          sourceUrls: strings(data.source_urls),
          style: typeof data.style === "string" ? data.style : "detailed",
          rules: typeof data.source_rules === "string" ? data.source_rules : "",
        },
      };
    }
    case "worker": {
      const update = subQuestion(data);
      if (!update || !run.plan) return run;
      const known = run.plan.subQuestions.some((item) => item.id === update.id);
      return {
        ...run,
        plan: {
          ...run.plan,
          subQuestions: known
            ? run.plan.subQuestions.map((item) => (item.id === update.id ? update : item))
            : [...run.plan.subQuestions, update],
        },
      };
    }
    case "progress":
      return {
        ...run,
        progress: {
          sources: num(data.sources),
          notes: num(data.notes),
          costUsd: num(data.cost_usd),
          elapsedS: num(data.elapsed_s),
          maxSources: num(data.max_sources),
          maxCostUsd: num(data.max_cost_usd),
          maxMinutes: num(data.max_minutes),
        },
      };
    case "reflection":
      return {
        ...run,
        reflection: {
          saturated: Boolean(data.saturated),
          gaps: strings(data.gaps),
          contradictions: Array.isArray(data.contradictions)
            ? data.contradictions
                .filter(
                  (item): item is Record<string, unknown> =>
                    Boolean(item) && typeof item === "object",
                )
                .map((item) => ({
                  topic: typeof item.topic === "string" ? item.topic : undefined,
                  summary: typeof item.summary === "string" ? item.summary : undefined,
                }))
            : [],
        },
      };
    case "verification":
      return {
        ...run,
        verification: {
          checked: num(data.checked),
          supported: num(data.supported),
          partial: num(data.partial),
          unsupported: num(data.unsupported),
          judgeFailed: Boolean(data.judge_failed),
        },
      };
    case "clarify":
      return { ...run, clarify: strings(data.questions) };
    case "steer":
      return { ...run, steering: [...run.steering, String(data.text ?? "")] };
    case "limit":
      return { ...run, limit: String(data.reason ?? "budget") };
    case "draft":
      return { ...run, draftChars: num(data.chars) };
    case "resumed":
      return { ...run, resumed: true };
    case "user_sources":
      return {
        ...run,
        userSources: (Array.isArray(data.sources) ? data.sources : [])
          .map(userSource)
          .filter((item): item is UserSourceView => item !== null),
      };
    case "follow_ups":
      return { ...run, followUps: strings(data.questions).slice(0, 3) };
    default:
      return run;
  }
}

interface ResearchRunState {
  preset: ResearchPreset;
  budgets: ResearchBudgets;
  style: ReportStyle;
  rules: SourceRules;
  run: ResearchRunView;
  resumable: ResumableResearch | null;
  setPreset: (preset: ResearchPreset) => void;
  setBudgets: (budgets: ResearchBudgets) => void;
  setStyle: (style: ReportStyle) => void;
  setRules: (rules: SourceRules) => void;
  apply: (kind: string, data: Record<string, unknown>) => void;
  startRun: () => void;
  setResumable: (value: ResumableResearch | null) => void;
  /** The options the next prompt carries. */
  options: () => ResearchRunOptions;
}

const initial = loadOptions();

function stored(state: StoredOptions): StoredOptions {
  const { preset, budgets, style, rules } = state;
  return { preset, budgets, style, rules };
}

export const useResearchRun = create<ResearchRunState>((set, get) => ({
  preset: initial.preset,
  budgets: initial.budgets,
  style: initial.style,
  rules: initial.rules,
  run: EMPTY_RUN,
  resumable: null,
  setPreset: (preset) => {
    set({ preset });
    saveOptions({ ...stored(get()), preset });
  },
  setBudgets: (budgets) => {
    set({ budgets });
    saveOptions({ ...stored(get()), budgets });
  },
  setStyle: (style) => {
    set({ style });
    saveOptions({ ...stored(get()), style });
  },
  setRules: (rules) => {
    set({ rules });
    saveOptions({ ...stored(get()), rules });
  },
  apply: (kind, data) => set((state) => ({ run: applyResearchUpdate(state.run, kind, data) })),
  startRun: () => set({ run: EMPTY_RUN, resumable: null }),
  setResumable: (resumable) => set({ resumable }),
  options: () => {
    const { preset, budgets, style, rules } = get();
    return {
      preset,
      ...(budgets.maxSources ? { max_sources: budgets.maxSources } : {}),
      ...(budgets.maxMinutes ? { max_minutes: budgets.maxMinutes } : {}),
      ...(budgets.maxCostUsd !== undefined ? { max_cost_usd: budgets.maxCostUsd } : {}),
      ...(style !== "detailed" ? { style } : {}),
      ...(rules.recency ? { recency: rules.recency } : {}),
      ...(rules.only.length ? { only_domains: rules.only } : {}),
      ...(rules.prefer.length ? { prefer_domains: rules.prefer } : {}),
      ...(rules.exclude.length ? { exclude_domains: rules.exclude } : {}),
    };
  },
}));
