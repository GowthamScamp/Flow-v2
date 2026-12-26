import { create } from "zustand";
import type { ResearchBasis } from "../api/types";
import type { ResearchRunOptions, ResumableResearch } from "../ws/events";
import { useApp } from "./app";

/**
 * The research run on screen (ADR-040): the mode and format chosen for the
 * next run, and what the engine reports about the current one -- its stages
 * against the clock, the sources it ranked, the evidence it kept and the check
 * of its answer. The transcript shows it as one block under the question.
 */

export type ResearchMode = "standard" | "deep";
export type ResearchFormat = NonNullable<ResearchRunOptions["style"]>;

export interface Choice<T extends string> {
  value: T;
  label: string;
  hint: string;
}

export const MODES: readonly Choice<ResearchMode>[] = [
  {
    value: "standard",
    label: "Standard",
    hint: "Searches, reads the best sources and answers with citations",
  },
  {
    value: "deep",
    label: "Deep",
    hint: "Plans the question, searches in rounds and writes a cited report",
  },
];

/**
 * Two formats (the owner's review, 2026-11-08): an answer in the conversation,
 * or a report. A report takes the shape its question asks for -- a comparison,
 * a review of the research, a fact-check -- without a menu choice for each.
 */
export const FORMATS: readonly Choice<ResearchFormat>[] = [
  { value: "chat", label: "Answer", hint: "A cited answer in the task." },
  {
    value: "detailed",
    label: "Report",
    hint: "A cited report to open and download.",
  },
];

/** What a mode writes when nothing else was chosen. */
export const DEFAULT_FORMAT: Record<ResearchMode, ResearchFormat> = {
  standard: "chat",
  deep: "detailed",
};

const MODE_VALUES = MODES.map((item) => item.value);
const FORMAT_VALUES = FORMATS.map((item) => item.value);
const RETIRED_FORMATS = new Set(["comparison", "literature", "fact_check"]);

export function isMode(value: unknown): value is ResearchMode {
  return MODE_VALUES.includes(value as ResearchMode);
}

export function isFormat(value: unknown): value is ResearchFormat {
  return FORMAT_VALUES.includes(value as ResearchFormat);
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

/** A source the engine kept after ranking. */
export interface RankedSourceView {
  url: string;
  title: string;
  host: string;
  /** T1 primary or official, T2 reference or established news, T3 other. */
  tier: string;
  origin: string;
}

export interface StageView {
  stage: string;
  label: string;
  /** Seconds from the question when the stage started. */
  startedS: number;
}

export interface TimingView {
  stage: string;
  endS: number;
  /** "ok", or "deadline" when the stage's time ran out and its fallback ran. */
  outcome: string;
}

export interface ResearchRunView {
  /** The conversation the run belongs to. */
  sessionId: string | null;
  /** The question it answers, by its row and by its stored place. Other turns
   * may follow it, and its place is still under this one. */
  questionId: string | null;
  questionSeq: number | null;
  /** This run. Stored with its question too, unless it was resumed in place:
   * then the question keeps the run that was cut off. */
  runId: string | null;
  /** What its answer rests on; null until the server says so. */
  basis: ResearchBasis | null;
  /** It had no web search provider set up: key-free sources only. */
  limited: boolean;
  /** Why its web search was not the one chosen, if it was not. */
  warning: string | null;
  mode: ResearchMode | null;
  format: string | null;
  budgetS: number;
  /** When this client saw the run start (ms since the epoch). */
  startedAt: number | null;
  stages: StageView[];
  queries: string[];
  sources: RankedSourceView[];
  evidence: { count: number; domains: number } | null;
  subQuestions: string[];
  /** Deep's interim brief, kept as the fallback answer. */
  brief: string | null;
  gaps: string[];
  conflicts: string[];
  verification: {
    cited: number;
    matched: number;
    unmatchedNumbers: number;
    unconfirmed: number;
  } | null;
  finished: { timings: TimingView[]; credits: number; sources: number; report: boolean } | null;
  searchErrors: string[];
  steering: string[];
  resumed: boolean;
  userSources: UserSourceView[];
  /** What to research next, once the answer is delivered. */
  followUps: string[];
}

export const EMPTY_RUN: ResearchRunView = {
  sessionId: null,
  questionId: null,
  questionSeq: null,
  runId: null,
  basis: null,
  limited: false,
  warning: null,
  mode: null,
  format: null,
  budgetS: 0,
  startedAt: null,
  stages: [],
  queries: [],
  sources: [],
  evidence: null,
  subQuestions: [],
  brief: null,
  gaps: [],
  conflicts: [],
  verification: null,
  finished: null,
  searchErrors: [],
  steering: [],
  resumed: false,
  userSources: [],
  followUps: [],
};

const STORAGE_KEY = "flow.research.options";

interface StoredChoice {
  mode: ResearchMode | null;
  format: ResearchFormat | null;
}

/** The menus' last choice. Older builds stored `preset` and `style`, with a
 * Quick depth and a Brief style that are now Standard and Answer; the report
 * shapes (comparison, literature review, fact-check) are now Report. */
function loadChoice(): StoredChoice {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    const parsed = raw ? (JSON.parse(raw) as Record<string, unknown>) : {};
    const mode = parsed.mode ?? (parsed.preset === "quick" ? "standard" : parsed.preset);
    const stored = parsed.format ?? (parsed.style === "brief" ? "chat" : parsed.style);
    const format = RETIRED_FORMATS.has(String(stored)) ? "detailed" : stored;
    return { mode: isMode(mode) ? mode : null, format: isFormat(format) ? format : null };
  } catch {
    // Storage can be unavailable (private window, blocked site data).
    return { mode: null, format: null };
  }
}

function saveChoice(choice: StoredChoice): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(choice));
  } catch {
    // A choice that cannot be stored resets to the defaults next time.
  }
}

function num(value: unknown, fallback = 0): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

function strings(value: unknown): string[] {
  return Array.isArray(value)
    ? value.map((item) => String(item ?? "")).filter((item) => item.trim())
    : [];
}

function records(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value)
    ? value.filter(
        (item): item is Record<string, unknown> => Boolean(item) && typeof item === "object",
      )
    : [];
}

function userSource(item: Record<string, unknown>): UserSourceView | null {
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

export function applyResearchUpdate(
  run: ResearchRunView,
  kind: string,
  data: Record<string, unknown>,
): ResearchRunView {
  switch (kind) {
    case "run":
      return {
        ...run,
        mode: isMode(data.mode) ? data.mode : run.mode,
        format: typeof data.format === "string" ? data.format : run.format,
        budgetS: num(data.budget_s, run.budgetS),
        startedAt: run.startedAt ?? Date.now(),
      };
    case "stage": {
      const stage = String(data.stage ?? "");
      if (!stage || data.status === "done") return run;
      const view = { stage, label: String(data.label ?? stage), startedS: num(data.elapsed_s) };
      const known = run.stages.some((item) => item.stage === stage);
      return {
        ...run,
        stages: known
          ? run.stages.map((item) => (item.stage === stage ? view : item))
          : [...run.stages, view],
      };
    }
    case "route":
      return { ...run, queries: strings(data.queries).slice(0, 6) };
    case "sources":
      return {
        ...run,
        sources: records(data.sources).map((item) => ({
          url: String(item.url ?? ""),
          title: String(item.title ?? ""),
          host: String(item.host ?? ""),
          tier: String(item.tier ?? "T3"),
          origin: String(item.origin ?? "web"),
        })),
      };
    case "evidence":
      return { ...run, evidence: { count: num(data.count), domains: num(data.domains) } };
    case "plan":
      return {
        ...run,
        subQuestions: records(data.sub_questions)
          .map((item) => String(item.text ?? ""))
          .filter(Boolean),
      };
    case "brief":
      return { ...run, brief: typeof data.markdown === "string" ? data.markdown : null };
    case "reflection":
      return {
        ...run,
        gaps: strings(data.gaps).slice(0, 5),
        conflicts: strings(data.conflicts).slice(0, 5),
      };
    case "verification":
      return {
        ...run,
        verification: {
          cited: num(data.cited),
          matched: num(data.matched),
          unmatchedNumbers: num(data.unmatched_numbers),
          unconfirmed: num(data.unconfirmed),
        },
      };
    case "finished":
      return {
        ...run,
        finished: {
          timings: records(data.timings).map((item) => ({
            stage: String(item.stage ?? ""),
            endS: num(item.end_s),
            outcome: String(item.outcome ?? "ok"),
          })),
          credits: num(data.credits),
          sources: num(data.sources),
          report: Boolean(data.report),
        },
      };
    case "search_error": {
      const error = String(data.error ?? "").trim();
      if (!error || run.searchErrors.includes(error)) return run;
      return { ...run, searchErrors: [...run.searchErrors, error].slice(-3) };
    }
    case "steer":
      return { ...run, steering: [...run.steering, String(data.text ?? "")] };
    case "resumed":
      return { ...run, resumed: true };
    case "user_sources":
      return {
        ...run,
        userSources: records(data.sources)
          .map(userSource)
          .filter((item): item is UserSourceView => item !== null),
      };
    case "follow_ups":
      return { ...run, followUps: strings(data.questions).slice(0, 3) };
    default:
      return run;
  }
}

/** The default mode set in Settings -> Research. */
function settingsMode(): ResearchMode {
  const value = useApp.getState().bootstrap?.settings.research.default_preset;
  return isMode(value) ? value : "standard";
}

/** The mode and format a run will use: the menus' choice, else the default
 * mode from Settings and that mode's own format. */
export function effectiveChoice(
  choice: { mode: ResearchMode | null; format: ResearchFormat | null },
  defaultMode: ResearchMode = settingsMode(),
): { mode: ResearchMode; format: ResearchFormat } {
  const mode = choice.mode ?? defaultMode;
  return { mode, format: choice.format ?? DEFAULT_FORMAT[mode] };
}

interface ResearchRunState {
  /** The menus' choice. A null mode is the default from Settings; a null
   * format is the mode's own (Standard a chat answer, Deep a report). */
  mode: ResearchMode | null;
  format: ResearchFormat | null;
  run: ResearchRunView;
  /** Research that was cut off, and the task it belongs to: only there can it
   * go on. */
  resumable: (ResumableResearch & { sessionId: string }) | null;
  setMode: (mode: ResearchMode) => void;
  setFormat: (format: ResearchFormat) => void;
  /** Settings -> Research changed the default mode: the menu follows it. */
  followDefaults: () => void;
  apply: (kind: string, data: Record<string, unknown>) => void;
  startRun: (sessionId: string | null, questionId?: string | null) => void;
  /** The server began the run on screen: which it is, what it answers, and what
   * it can search. One that was cut off is not offered again once another has begun. */
  placeRun: (
    place: Pick<ResearchRunView, "runId" | "questionId" | "questionSeq" | "limited" | "warning">,
  ) => void;
  setResumable: (sessionId: string | null, value: ResumableResearch | null) => void;
  /** The mode and format the next prompt carries. */
  options: () => ResearchRunOptions;
}

const initial = loadChoice();

export const useResearchRun = create<ResearchRunState>((set, get) => ({
  mode: initial.mode,
  format: initial.format,
  run: EMPTY_RUN,
  resumable: null,
  setMode: (mode) => {
    set({ mode });
    saveChoice({ mode, format: get().format });
  },
  setFormat: (choice) => {
    // Picking the mode's own format means "follow the mode" again.
    const { mode } = effectiveChoice(get());
    const format = choice === DEFAULT_FORMAT[mode] ? null : choice;
    set({ format });
    saveChoice({ mode: get().mode, format });
  },
  followDefaults: () => {
    set({ mode: null });
    saveChoice({ mode: null, format: get().format });
  },
  apply: (kind, data) => set((state) => ({ run: applyResearchUpdate(state.run, kind, data) })),
  startRun: (sessionId, questionId = null) =>
    set({ run: { ...EMPTY_RUN, sessionId, questionId }, resumable: null }),
  placeRun: (place) => set((state) => ({ run: { ...state.run, ...place }, resumable: null })),
  setResumable: (sessionId, value) =>
    set({ resumable: sessionId && value ? { ...value, sessionId } : null }),
  options: () => {
    const { mode, format } = effectiveChoice(get());
    return { preset: mode, style: format };
  },
}));
