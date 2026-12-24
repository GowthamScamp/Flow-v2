import { useEffect, useRef, useState } from "react";
import { useShallow } from "zustand/react/shallow";
import {
  AlertCircle,
  BookOpen,
  Brain,
  ChevronDown,
  ChevronRight,
  FileText,
  Folder,
  Globe,
  History,
  Library,
  Loader2,
  Network,
  Search,
  type LucideIcon,
} from "lucide-react";
import { activitySteps, useActivityToggle, type ActivityStep } from "../store/activity";
import { useSession, type ThinkingCard, type ToolCard } from "../store/session";
import {
  activitySummary,
  hostOf,
  isNotice,
  liveLabel,
  searchHits,
  seconds,
  siteHosts,
  stepTitle,
} from "./activitySummary";
import { safeHref, SourceChipRow } from "./SourceCard";
import { Favicon } from "./ui/Favicon";

const STEP_ICON: Record<string, LucideIcon> = {
  web_search: Search,
  fetch_page: Globe,
  read_source: FileText,
  search_papers: BookOpen,
  search_wikipedia: BookOpen,
  search_documents: Library,
  recall_memory: History,
  read_file: FileText,
  list_dir: Folder,
  glob: Search,
  grep: Search,
  search_code: Search,
  graph_query: Network,
  code_graph: Network,
};

function isRunning(step: ActivityStep): boolean {
  return step.kind === "thinking" ? step.streaming : step.status === "running";
}

/** Matches backend/app/agent/budget.py's _CHARS_PER_TOKEN, as ThinkingCard did. */
function approximateTokens(text: string): number {
  return Math.max(1, Math.floor(text.length / 4));
}

/**
 * A reply's thinking, searching and reading as one block (the owner's review,
 * 2026-10-30): one line while it works, saying what it is doing, and one line
 * once it is done, saying what it did. It opens while live and closes when the
 * answer starts; the header, or Mod+Shift+E for every block, toggles it.
 */
export function ActivityBlock({ firstId }: { firstId: string }) {
  const steps = useSession(useShallow((state) => activitySteps(state.timeline, firstId)));
  const last = steps[steps.length - 1];
  // At the end of a reply still being written, the block is live between steps
  // too: the model is deciding what to do next.
  const atTail = useSession(
    (state) => state.busy && state.timeline[state.timeline.length - 1]?.id === last?.id,
  );
  const live = atTail || steps.some(isRunning);
  const inCode = useSession((state) => state.mode === "coding");

  const [open, setOpen] = useState(live);
  const wasLive = useRef(live);
  useEffect(() => {
    if (live !== wasLive.current) {
      wasLive.current = live;
      setOpen(live);
    }
  }, [live]);

  const generation = useActivityToggle((state) => state.generation);
  const openAll = useActivityToggle((state) => state.open);
  const seenGeneration = useRef(generation);
  useEffect(() => {
    if (generation !== seenGeneration.current) {
      seenGeneration.current = generation;
      setOpen(openAll);
    }
  }, [generation, openAll]);

  const startedAt = steps.reduce<number | null>((earliest, step) => {
    const at = step.startedAt;
    if (!at) return earliest;
    return earliest === null ? at : Math.min(earliest, at);
  }, null);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!live) return undefined;
    const tick = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(tick);
  }, [live]);

  const toolCallIds = steps.flatMap((step) => (step.kind === "tool" ? [step.toolCallId] : []));
  const sources = useSession(
    useShallow((state) =>
      state.liveSources.filter((source) => toolCallIds.includes(source.toolCallId ?? "")),
    ),
  );
  const documents = useSession(
    useShallow((state) =>
      state.liveDocuments.filter((item) => toolCallIds.includes(item.toolCallId ?? "")),
    ),
  );

  if (!steps.length) return null;
  const current = [...steps].reverse().find(isRunning) ?? (live ? undefined : last);
  const hosts = live ? [] : siteHosts(steps);
  const bodyId = `activity-${firstId}`;

  return (
    <div className={`activity-block${live ? " live" : ""}`}>
      <button
        type="button"
        className="activity-head"
        aria-expanded={open}
        aria-controls={bodyId}
        onClick={() => setOpen((value) => !value)}
      >
        <span className="activity-icon" aria-hidden>
          {live ? <Loader2 className="spin" size={14} /> : <HeadIcon steps={steps} />}
        </span>
        <span className="activity-title" aria-live={live ? "polite" : "off"}>
          {live ? liveLabel(current) : activitySummary(steps, inCode)}
        </span>
        {hosts.length > 0 && (
          <span className="activity-sites" aria-hidden>
            {hosts.map((host) => (
              <Favicon key={host} host={host} size={14} />
            ))}
          </span>
        )}
        {live && startedAt !== null && now - startedAt >= 1000 && (
          <span className="activity-elapsed">{seconds(now - startedAt)}</span>
        )}
        {open ? (
          <ChevronDown aria-hidden size={14} className="activity-chevron" />
        ) : (
          <ChevronRight aria-hidden size={14} className="activity-chevron" />
        )}
      </button>
      {open && (
        <ol className="activity-steps" id={bodyId}>
          {steps.map((step) =>
            step.kind === "thinking" ? (
              <ThoughtStep key={step.id} step={step} />
            ) : (
              <ToolStep key={step.id} step={step} />
            ),
          )}
        </ol>
      )}
      {open && <SourceChipRow sources={sources} documents={documents} />}
    </div>
  );
}

function HeadIcon({ steps }: { steps: ActivityStep[] }) {
  const tools = steps.filter((step): step is ToolCard => step.kind === "tool");
  if (tools.some((step) => step.status === "error")) return <AlertCircle size={14} />;
  if (!tools.length) return <Brain size={14} />;
  if (tools.some((step) => ["web_search", "fetch_page", "read_source"].includes(step.name)))
    return <Globe size={14} />;
  const Icon = STEP_ICON[tools[0].name] ?? Search;
  return <Icon size={14} />;
}

function ThoughtStep({ step }: { step: ThinkingCard }) {
  const ms = step.startedAt && step.endedAt ? step.endedAt - step.startedAt : 0;
  const tokens = step.tokens ?? approximateTokens(step.text);
  return (
    <li className="activity-step thinking">
      <span className="activity-step-icon" aria-hidden>
        <Brain size={13} />
      </span>
      <div className="activity-step-main">
        <div className="activity-step-title">
          {step.streaming ? "Thinking" : ms >= 1000 ? `Thought for ${seconds(ms)}` : "Thought"}
          <small title={step.tokens != null ? "Reported by the provider" : "Approximate"}>
            {step.tokens != null ? "" : "~"}
            {tokens.toLocaleString()} tokens
          </small>
        </div>
        <p className="activity-thought">
          {step.text}
          {step.streaming && (
            <span className="caret" aria-hidden>
              ▋
            </span>
          )}
        </p>
      </div>
    </li>
  );
}

function ToolStep({ step }: { step: ToolCard }) {
  const [details, setDetails] = useState(false);
  const Icon = STEP_ICON[step.name] ?? Search;
  const hits = step.name === "web_search" ? searchHits(step.result) : [];
  const url = safeHref(typeof step.args.url === "string" ? step.args.url : "") ?? "";
  const notice = isNotice(step);
  const firstLine = (step.result ?? "").replace(/^ERROR:\s*/, "").split("\n")[0];
  return (
    <li className={`activity-step ${step.status}${notice ? " notice" : ""}`}>
      <span className="activity-step-icon" aria-hidden>
        {step.status === "running" ? <Loader2 className="spin" size={13} /> : <Icon size={13} />}
      </span>
      <div className="activity-step-main">
        <div className="activity-step-title">
          {step.status === "running" ? liveLabel(step) : stepTitle(step)}
          {url && (step.name === "fetch_page" || step.name === "read_source") && (
            <a href={url} target="_blank" rel="noreferrer noopener" className="activity-host">
              {hostOf(url)}
            </a>
          )}
          {step.name === "web_search" && step.status === "ok" && !notice && (
            <small>
              {hits.length} result{hits.length === 1 ? "" : "s"}
            </small>
          )}
          {step.durationMs !== undefined && step.durationMs >= 1000 && (
            <small>{seconds(step.durationMs)}</small>
          )}
        </div>
        {(step.status === "error" || notice) && firstLine && (
          <p className={step.status === "error" ? "activity-step-error" : "activity-step-note"}>
            {firstLine}
          </p>
        )}
        {hits.length > 0 && (
          <ul className="activity-hits">
            {hits.slice(0, 6).map((hit) => (
              <li key={hit.url}>
                <a href={safeHref(hit.url)} target="_blank" rel="noreferrer noopener">
                  <Favicon host={hostOf(hit.url)} size={12} />
                  <span>{hit.title}</span>
                  <small>{hostOf(hit.url)}</small>
                </a>
              </li>
            ))}
          </ul>
        )}
        {step.status !== "running" && (
          <button
            type="button"
            className="activity-details-toggle"
            aria-expanded={details}
            onClick={() => setDetails((value) => !value)}
          >
            {details ? "Hide details" : "Details"}
          </button>
        )}
        {details && (
          <div className="activity-details">
            <pre>{JSON.stringify(step.args, null, 2)}</pre>
            {step.result !== undefined && <pre>{step.result}</pre>}
          </div>
        )}
      </div>
    </li>
  );
}
