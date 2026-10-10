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
  plan: { brief: string; subQuestions: SubQuestionView[]; awaiting: boolean } | null;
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
};

const STORAGE_KEY = "friday.research.options";

function loadOptions(): { preset: ResearchPreset; budgets: ResearchBudgets } {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    const parsed = raw ? (JSON.parse(raw) as { preset?: unknown; budgets?: unknown }) : {};
    const preset =
      parsed.preset === "quick" || parsed.preset === "deep" || parsed.preset === "standard"
        ? parsed.preset
        : "standard";
    const budgets =
      parsed.budgets && typeof parsed.budgets === "object"
        ? (parsed.budgets as ResearchBudgets)
        : {};
    return { preset, budgets };
  } catch {
    // Storage can be unavailable (private window, blocked site data).
    return { preset: "standard", budgets: {} };
  }
}

function saveOptions(preset: ResearchPreset, budgets: ResearchBudgets): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ preset, budgets }));
  } catch {
    // A preference that cannot be stored simply resets next time.
  }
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
    default:
      return run;
  }
}

interface ResearchRunState {
  preset: ResearchPreset;
  budgets: ResearchBudgets;
  run: ResearchRunView;
  resumable: ResumableResearch | null;
  setPreset: (preset: ResearchPreset) => void;
  setBudgets: (budgets: ResearchBudgets) => void;
  apply: (kind: string, data: Record<string, unknown>) => void;
  startRun: () => void;
  setResumable: (value: ResumableResearch | null) => void;
  /** The options the next prompt carries. */
  options: () => ResearchRunOptions;
}

const initial = loadOptions();

export const useResearchRun = create<ResearchRunState>((set, get) => ({
  preset: initial.preset,
  budgets: initial.budgets,
  run: EMPTY_RUN,
  resumable: null,
  setPreset: (preset) => {
    set({ preset });
    saveOptions(preset, get().budgets);
  },
  setBudgets: (budgets) => {
    set({ budgets });
    saveOptions(get().preset, budgets);
  },
  apply: (kind, data) => set((state) => ({ run: applyResearchUpdate(state.run, kind, data) })),
  startRun: () => set({ run: EMPTY_RUN, resumable: null }),
  setResumable: (resumable) => set({ resumable }),
  options: () => {
    const { preset, budgets } = get();
    return {
      preset,
      ...(budgets.maxSources ? { max_sources: budgets.maxSources } : {}),
      ...(budgets.maxMinutes ? { max_minutes: budgets.maxMinutes } : {}),
      ...(budgets.maxCostUsd !== undefined ? { max_cost_usd: budgets.maxCostUsd } : {}),
    };
  },
}));
