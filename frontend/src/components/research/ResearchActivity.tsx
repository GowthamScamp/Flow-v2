import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
  FileText,
  Globe,
  Link2,
  Loader2,
  PenLine,
  RotateCcw,
  Search,
  ShieldCheck,
  Square,
} from "lucide-react";
import { useActivityToggle } from "../../store/activity";
import {
  FORMATS,
  MODES,
  useResearchRun,
  type RankedSourceView,
  type ResearchRunView,
  type UserSourceView,
} from "../../store/researchRun";
import { isResearchTurn, useSession } from "../../store/session";
import { safeHref } from "../SourceCard";
import { Favicon } from "../ui/Favicon";
import { MarkdownMessage } from "../MarkdownMessage";

/** Row key of the research block, placed under the question it answers. */
export const RESEARCH_ROW = "research:run";

const TIER_LABEL: Record<string, string> = {
  T1: "Primary",
  T2: "Reference",
  T3: "Other",
};

const SOURCE_STATUS: Record<UserSourceView["status"], string> = {
  read: "read",
  skipped: "not read",
  failed: "could not be read",
};

function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

function isUserFile(url: string): boolean {
  return url.startsWith("attachment:");
}

/**
 * The finished run in one line: "Research complete · 8 sources · 6 sites".
 * No clock anywhere on the run (the owner's review, 2026-11-08): what it read
 * says more than how long it took.
 */
export function researchSummary(run: ResearchRunView): string {
  const sources = run.finished?.sources ?? 0;
  const sites = new Set(run.sources.map((item) => item.host).filter(Boolean)).size;
  const parts = ["Research complete"];
  if (sources) parts.push(plural(sources, "source"));
  if (sources && sites) parts.push(plural(sites, "site"));
  if (!sources) parts.push("no sources");
  return parts.join(" · ");
}

/**
 * A research run as one block under its question (ADR-040): live, the stage
 * it is in and what it has found so far; done, what it read and checked in
 * one line. Like a reply's activity block it opens while it works, closes
 * when the answer starts, and the header or Mod+Shift+E toggles it.
 */
export function ResearchActivity() {
  const run = useResearchRun((state) => state.run);
  const busy = useSession((state) => state.busy);
  // A run stopped earlier is not at work while a later turn is.
  const working = useSession((state) => state.busy && isResearchTurn(state.timeline, run));
  const stop = useSession((state) => state.stop);
  const writeNow = useSession((state) => state.writeNowResearch);
  const [hurried, setHurried] = useState(false);
  const askResearch = useSession((state) => state.askResearch);
  const { basis, limited, warning } = run;
  const live = working && !run.finished;
  // "Write now" is for this run only; the next one starts with it offered again.
  useEffect(() => {
    if (!live) setHurried(false);
  }, [live]);
  const note = warning ?? (limited ? NO_WEB_SEARCH : null);
  const current = run.stages[run.stages.length - 1];
  const writing = ["write", "verify", "deliver"].includes(current?.stage ?? "");

  // Open while it searches and reads. The row remounts when it scrolls back
  // into view, so a finished run starts closed rather than open again.
  const [open, setOpen] = useState(() => live && !writing);
  // Close once, when the answer starts being written below.
  const closedForAnswer = useRef(writing || !live);
  useEffect(() => {
    if (writing && !closedForAnswer.current) {
      closedForAnswer.current = true;
      setOpen(false);
    }
  }, [writing]);

  const generation = useActivityToggle((state) => state.generation);
  const openAll = useActivityToggle((state) => state.open);
  const seenGeneration = useRef(generation);
  useEffect(() => {
    if (generation !== seenGeneration.current) {
      seenGeneration.current = generation;
      setOpen(openAll);
    }
  }, [generation, openAll]);

  if (!run.mode && !run.stages.length) return null;
  const modeLabel = MODES.find((item) => item.value === run.mode)?.label ?? "Research";
  const formatLabel = FORMATS.find((item) => item.value === run.format)?.label;
  const hosts = [...new Set(run.sources.map((item) => item.host).filter(Boolean))].slice(0, 5);
  const bodyId = "research-activity-body";

  let title: string;
  if (live) {
    title = `Researching · ${modeLabel}`;
  } else if (run.finished) {
    title = researchSummary(run);
  } else {
    title = `Research stopped · ${modeLabel}`;
  }

  return (
    <section
      className={`research-activity activity-block${live ? " live" : ""}`}
      aria-label="Research run"
    >
      <div className="research-activity-head">
        <button
          type="button"
          className="activity-head"
          aria-expanded={open}
          aria-controls={bodyId}
          onClick={() => setOpen((value) => !value)}
        >
          <span className="activity-icon" aria-hidden>
            {live ? (
              <Loader2 className="spin" size={14} />
            ) : run.finished ? (
              <Globe size={14} />
            ) : (
              <Square size={13} />
            )}
          </span>
          <span className="activity-title" aria-live={live ? "polite" : "off"}>
            {title}
            {live && current && <span className="research-activity-stage">{current.label}</span>}
          </span>
          {!live && hosts.length > 0 && (
            <span className="activity-sites" aria-hidden>
              {hosts.map((host) => (
                <Favicon key={host} host={host} size={14} />
              ))}
            </span>
          )}
          {live && run.sources.length > 0 && (
            <span className="activity-elapsed research-activity-found">
              {plural(run.sources.length, "source")}
            </span>
          )}
          {open ? (
            <ChevronDown aria-hidden size={14} className="activity-chevron" />
          ) : (
            <ChevronRight aria-hidden size={14} className="activity-chevron" />
          )}
        </button>
        {live && !writing && (
          <button
            type="button"
            className="research-activity-stop"
            disabled={hurried}
            title="Stop searching and write the answer from what has been found"
            onClick={() => setHurried(writeNow())}
          >
            <PenLine aria-hidden size={11} /> {hurried ? "Writing…" : "Write now"}
          </button>
        )}
        {live && (
          <button type="button" className="research-activity-stop" onClick={stop}>
            <Square aria-hidden size={11} /> Stop
          </button>
        )}
        {run.finished &&
          basis &&
          (limited && (basis === "externally_verified" || basis === "mixed") ? (
            <span className="research-basis-chip limited" title={note ?? undefined}>
              Limited sources
            </span>
          ) : (
            <span className={`research-basis-chip ${basis}`}>{basisLabel(basis)}</span>
          ))}
      </div>
      {open && (
        <div className="research-activity-body" id={bodyId}>
          <p className="research-activity-meta">
            {modeLabel}
            {formatLabel ? ` · ${formatLabel}` : ""}
            {run.resumed ? " · resumed" : ""}
          </p>
          <Stages run={run} live={live} />
          {run.queries.length > 0 && (
            <div className="research-activity-queries" role="group" aria-label="Searches">
              {run.queries.map((query) => (
                <span key={query} className="research-query">
                  <Search aria-hidden size={11} />
                  {query}
                </span>
              ))}
            </div>
          )}
          {run.subQuestions.length > 0 && (
            <div className="research-activity-section">
              <strong>Sub-questions</strong>
              <ol className="research-subquestions">
                {run.subQuestions.map((text) => (
                  <li key={text}>{text}</li>
                ))}
              </ol>
            </div>
          )}
          {run.userSources.length > 0 && <UserSources sources={run.userSources} />}
          {run.sources.length > 0 && <RankedSources sources={run.sources} />}
          {run.evidence && (
            <p className="research-activity-line">
              <FileText aria-hidden size={12} />
              {plural(run.evidence.count, "evidence item")} from{" "}
              {plural(run.evidence.domains, "site")}
            </p>
          )}
          {run.brief && (
            <details className="research-brief">
              <summary>Interim brief</summary>
              <MarkdownMessage text={run.brief} />
            </details>
          )}
          {run.gaps.length > 0 && (
            <div className="research-activity-section">
              <strong>Searched again for</strong>
              <ul>
                {run.gaps.map((gap) => (
                  <li key={gap}>{gap}</li>
                ))}
              </ul>
            </div>
          )}
          {run.conflicts.length > 0 && (
            <div className="research-activity-section">
              <strong>Sources disagree</strong>
              <ul>
                {run.conflicts.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </div>
          )}
          {run.verification && run.verification.cited > 0 && (
            <p className="research-activity-line research-verification">
              <ShieldCheck aria-hidden size={12} />
              {run.verification.matched} of {plural(run.verification.cited, "cited statement")}{" "}
              match their evidence
              {run.verification.unconfirmed > 0
                ? ` · ${run.verification.unconfirmed} not confirmed`
                : ""}
            </p>
          )}
          {[...run.searchErrors, ...(note ? [note] : [])].map((text) => (
            <p key={text} className="research-activity-line warning">
              <AlertTriangle aria-hidden size={12} />
              {text}
            </p>
          ))}
          {run.steering.length > 0 && (
            <div className="research-activity-section">
              <strong>Your direction</strong>
              <ul>
                {run.steering.map((text, index) => (
                  <li key={index}>{text}</li>
                ))}
              </ul>
            </div>
          )}
          {run.finished && run.finished.credits > 0 && (
            <p className="research-activity-line faint">
              {plural(run.finished.credits, "search credit")} used
            </p>
          )}
          {live && (
            <p className="research-activity-line faint">
              Type in the message box to steer the run, for example “focus on studies after 2020”.
            </p>
          )}
        </div>
      )}
      {!live && run.followUps.length > 0 && (
        <div className="research-follow-ups">
          <strong>Research next</strong>
          <ul aria-label="Suggested follow-up research">
            {run.followUps.map((question) => (
              <li key={question}>
                <button type="button" disabled={busy} onClick={() => void askResearch(question)}>
                  <Search aria-hidden size={12} />
                  <span>{question}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

/**
 * A limited run with no warning had no search profile and no fallback, so it read
 * only key-free sources. "Web-verified" would be false there: the check compares a
 * sentence with the source it cites, not whether that source is the right one (B-183).
 */
const NO_WEB_SEARCH =
  "No web search is set up, so this run searched only key-free scholarly and reference sources. Check its sources yourself.";

export function basisLabel(basis: string): string {
  if (basis === "externally_verified") return "Web-verified";
  if (basis === "mixed") return "Partly verified";
  if (basis === "verification_unavailable") return "Not verified";
  return "Model knowledge";
}

/** Each stage the run reached, with when it started and whether its time ran
 * out (its fallback then supplied the result). */
function Stages({ run, live }: { run: ResearchRunView; live: boolean }) {
  const outcome = new Map(run.finished?.timings.map((item) => [item.stage, item.outcome]) ?? []);
  return (
    <ol className="research-stages" aria-label="Stages">
      {run.stages.map((stage, index) => {
        const active = live && index === run.stages.length - 1;
        const cut = outcome.get(stage.stage) === "deadline";
        return (
          <li key={stage.stage} className={active ? "active" : cut ? "cut" : "done"}>
            {active ? (
              <Loader2 className="spin" aria-hidden size={12} />
            ) : cut ? (
              <Square aria-hidden size={11} />
            ) : live || run.finished ? (
              <CheckCircle2 aria-hidden size={12} />
            ) : (
              <Circle aria-hidden size={12} />
            )}
            <span>{stage.label}</span>
            {cut && <small>stopped early</small>}
          </li>
        );
      })}
    </ol>
  );
}

function RankedSources({ sources }: { sources: RankedSourceView[] }) {
  return (
    <div className="research-activity-section">
      <strong>Sources kept</strong>
      <ul className="research-ranked" aria-label="Sources kept">
        {sources.map((source) => {
          const href = isUserFile(source.url) ? undefined : safeHref(source.url);
          const content = (
            <>
              {isUserFile(source.url) ? (
                <FileText aria-hidden size={12} />
              ) : (
                <Favicon host={source.host} size={12} />
              )}
              <span className="research-ranked-title">{source.title || source.host}</span>
              <small>{isUserFile(source.url) ? "your file" : source.host}</small>
              <span className={`research-tier ${source.tier}`}>
                {TIER_LABEL[source.tier] ?? source.tier}
              </span>
            </>
          );
          return (
            <li key={source.url}>
              {href ? (
                <a href={href} target="_blank" rel="noreferrer noopener">
                  {content}
                </a>
              ) : (
                <span>{content}</span>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** The user's own files and pages, and whether the run could read each. */
function UserSources({ sources }: { sources: UserSourceView[] }) {
  return (
    <div className="research-activity-section research-user-sources">
      <strong>Your sources</strong>
      <ul aria-label="Your sources">
        {sources.map((item) => (
          <li key={item.source} className={item.status}>
            {item.kind === "file" ? (
              <FileText aria-hidden size={12} />
            ) : (
              <Link2 aria-hidden size={12} />
            )}
            <span className="research-user-source-name" title={item.source}>
              {item.name}
            </span>
            <span className="research-user-source-status">
              {item.status === "read" ? (
                <CheckCircle2 aria-hidden size={12} />
              ) : (
                <AlertTriangle aria-hidden size={12} />
              )}
              {SOURCE_STATUS[item.status]}
              {item.detail ? ` — ${item.detail}` : ""}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Research cut off by closing the app, offered again above the composer. */
export function ResearchResume() {
  const resumable = useResearchRun((state) => state.resumable);
  const sessionId = useSession((state) => state.sessionId);
  const busy = useSession((state) => state.busy);
  const resume = useSession((state) => state.resumeResearch);
  if (!resumable || resumable.sessionId !== sessionId || busy) return null;
  return (
    <section className="research-resume" aria-label="Interrupted research">
      <AlertTriangle aria-hidden size={14} />
      <span>Research on “{resumable.question || "your question"}” was interrupted.</span>
      <button type="button" onClick={() => resume(resumable.run_id)}>
        <RotateCcw aria-hidden size={12} /> Resume
      </button>
    </section>
  );
}
