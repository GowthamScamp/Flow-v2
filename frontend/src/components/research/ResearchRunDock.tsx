import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  Circle,
  CircleDashed,
  FileText,
  Globe,
  Link2,
  Loader2,
  Play,
  Plus,
  RotateCcw,
  Search,
  ShieldCheck,
  X,
  XCircle,
} from "lucide-react";
import { backend } from "../../api/client";
import {
  isPageUrl,
  MAX_SOURCE_URLS,
  useResearchRun,
  type SubQuestionView,
  type UserSourceView,
} from "../../store/researchRun";
import { useSession } from "../../store/session";

/**
 * The live research run, docked above the composer.
 *
 * It shows where the run is (plan, workers, reflection, writing, checking),
 * what it has read (sources with their sites' icons), what it has spent
 * against its budget, and -- when the plan is waiting -- an editable plan to
 * start. Messages typed while a run is going steer it; the dock lists them.
 */

const STAGE_LABEL: Record<string, string> = {
  route: "Reading the question",
  clarify: "Waiting for your answers",
  plan: "Planning",
  research: "Researching",
  reflect: "Reviewing the evidence",
  synthesize: "Writing the report",
  verify: "Checking citations",
  deliver: "Delivering",
};

function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "") || url;
  } catch {
    return url;
  }
}

/** A file the user attached, registered as a source of the run. */
function isUserFile(url: string): boolean {
  return url.startsWith("attachment:");
}

function Favicon({ host }: { host: string }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    void backend.favicon(host).then((value) => {
      if (active) setSrc(value);
    });
    return () => {
      active = false;
    };
  }, [host]);
  return src ? (
    <img className="research-favicon" src={src} alt="" width={14} height={14} />
  ) : (
    <Globe className="research-favicon" aria-hidden size={14} />
  );
}

function StatusIcon({ status }: { status: SubQuestionView["status"] }) {
  if (status === "running") return <Loader2 className="spin" aria-label="running" size={13} />;
  if (status === "done") return <CheckCircle2 aria-label="done" size={13} />;
  if (status === "failed") return <XCircle aria-label="failed" size={13} />;
  if (status === "skipped") return <CircleDashed aria-label="skipped" size={13} />;
  return <Circle aria-label="pending" size={13} />;
}

function Meter({
  label,
  value,
  max,
  format,
}: {
  label: string;
  value: number;
  max: number;
  format: (value: number) => string;
}) {
  const ratio = max > 0 ? Math.min(1, value / max) : 0;
  return (
    <div className="research-meter">
      <span>{label}</span>
      <progress max={1} value={ratio} aria-label={`${label}: ${format(value)} of ${format(max)}`} />
      <span>
        {format(value)} / {format(max)}
      </span>
    </div>
  );
}

const money = (value: number) => `$${value.toFixed(value < 1 ? 3 : 2)}`;

/** The pages to read before the workers start: found in the question,
 * editable here. */
function PagesToRead({ urls, onChange }: { urls: string[]; onChange: (urls: string[]) => void }) {
  const [text, setText] = useState("");
  const [error, setError] = useState("");

  function add(): void {
    const url = text.trim();
    if (!url) return;
    if (!isPageUrl(url)) {
      setError("Enter a web address that starts with http:// or https://.");
      return;
    }
    if (!urls.includes(url)) onChange([...urls, url]);
    setText("");
    setError("");
  }

  return (
    <fieldset className="research-pages">
      <legend>Pages to read first</legend>
      {urls.map((url, index) => (
        <div className="research-plan-row" key={url}>
          <Link2 aria-hidden size={12} />
          <span className="research-page-url" title={url}>
            {url}
          </span>
          <button
            type="button"
            aria-label={`Remove page ${index + 1}`}
            onClick={() => onChange(urls.filter((item) => item !== url))}
          >
            <X aria-hidden size={12} />
          </button>
        </div>
      ))}
      {urls.length < MAX_SOURCE_URLS && (
        <div className="research-plan-row">
          <input
            type="url"
            value={text}
            placeholder="https://… a page the research should read"
            aria-label="Add a page to read first"
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? "research-page-error" : undefined}
            onChange={(event) => {
              setText(event.target.value);
              if (error) setError("");
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                add();
              }
            }}
          />
          <button type="button" onClick={add} disabled={!text.trim()}>
            <Plus aria-hidden size={12} /> Add
          </button>
        </div>
      )}
      {error && (
        <p id="research-page-error" className="research-site-error" role="alert">
          {error}
        </p>
      )}
    </fieldset>
  );
}

function PlanEditor({
  brief: initialBrief,
  subQuestions,
  sourceUrls,
  rules,
  files,
  onStart,
}: {
  brief: string;
  subQuestions: SubQuestionView[];
  sourceUrls: string[];
  rules: string;
  files: UserSourceView[];
  onStart: (brief: string, subQuestions: string[], sourceUrls: string[]) => void;
}) {
  const [brief, setBrief] = useState(initialBrief);
  const [items, setItems] = useState(subQuestions.map((item) => item.text));
  const [pages, setPages] = useState(sourceUrls);
  return (
    <form
      className="research-plan-editor"
      onSubmit={(event) => {
        event.preventDefault();
        onStart(brief, items, pages);
      }}
    >
      <label>
        Brief
        <textarea value={brief} rows={3} onChange={(event) => setBrief(event.target.value)} />
      </label>
      <fieldset>
        <legend>Sub-questions</legend>
        {items.map((item, index) => (
          <div className="research-plan-row" key={index}>
            <input
              value={item}
              aria-label={`Sub-question ${index + 1}`}
              onChange={(event) =>
                setItems((current) =>
                  current.map((value, at) => (at === index ? event.target.value : value)),
                )
              }
            />
            <button
              type="button"
              aria-label={`Remove sub-question ${index + 1}`}
              onClick={() => setItems((current) => current.filter((_value, at) => at !== index))}
              disabled={items.length <= 1}
            >
              <X aria-hidden size={12} />
            </button>
          </div>
        ))}
        {items.length < 12 && (
          <button
            type="button"
            className="research-plan-add"
            onClick={() => setItems((current) => [...current, ""])}
          >
            <Plus aria-hidden size={12} /> Add a sub-question
          </button>
        )}
      </fieldset>
      {files.length > 0 && <UserSources sources={files} label="Your files" />}
      <PagesToRead urls={pages} onChange={setPages} />
      {rules && (
        <p className="research-rules-line">
          <ShieldCheck aria-hidden size={12} /> {rules}
        </p>
      )}
      {/* Pinned to the bottom of the dock's scroll area: a long plan must not
          scroll its one action out of sight. */}
      <div className="research-plan-actions">
        <button
          type="submit"
          className="research-start"
          disabled={!items.some((item) => item.trim())}
        >
          <Play aria-hidden size={13} /> Start research
        </button>
        <p className="research-note">
          Starting lets the workers search and read public pages for this run without asking at each
          step.
        </p>
      </div>
    </form>
  );
}

const SOURCE_STATUS: Record<UserSourceView["status"], string> = {
  read: "read",
  skipped: "not read",
  failed: "could not be read",
};

/** The user's own files and pages, and whether the run could read each. */
function UserSources({ sources, label }: { sources: UserSourceView[]; label: string }) {
  return (
    <div className="research-user-sources">
      <strong>{label}</strong>
      <ul aria-label={label}>
        {sources.map((item) => (
          <li key={item.source} className={item.status}>
            {item.kind === "file" ? (
              <FileText aria-hidden size={13} />
            ) : (
              <Link2 aria-hidden size={13} />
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

export function ResearchRunDock() {
  const run = useResearchRun((state) => state.run);
  const resumable = useResearchRun((state) => state.resumable);
  const busy = useSession((state) => state.busy);
  const liveSources = useSession((state) => state.liveSources);
  const limited = useSession((state) => state.researchLimited);
  const confirmPlan = useSession((state) => state.confirmResearchPlan);
  const resume = useSession((state) => state.resumeResearch);
  const sendPrompt = useSession((state) => state.sendPrompt);
  const [open, setOpen] = useState(true);

  if (resumable && !busy && !run.stage) {
    return (
      <section className="research-dock research-resume" aria-label="Interrupted research">
        <AlertTriangle aria-hidden size={14} />
        <span>
          Research on “{resumable.question || "your question"}” was interrupted while{" "}
          {(STAGE_LABEL[resumable.stage] ?? resumable.stage).toLowerCase()}.
        </span>
        <button type="button" onClick={() => resume(resumable.run_id)}>
          <RotateCcw aria-hidden size={12} /> Resume
        </button>
      </section>
    );
  }
  if (!run.stage) return null;

  const awaiting = Boolean(run.plan?.awaiting) && busy;
  const finished = !busy;
  const stageLabel = finished
    ? run.verification
      ? "Report delivered"
      : "Finished"
    : (STAGE_LABEL[run.stage] ?? run.stage);
  const sources = liveSources.slice(-8).reverse();

  return (
    <section className="research-dock" aria-label="Research run">
      <header>
        <button
          type="button"
          className="research-dock-toggle"
          aria-expanded={open}
          onClick={() => setOpen((value) => !value)}
        >
          {!finished && !awaiting ? (
            <Loader2 className="spin" aria-hidden size={13} />
          ) : (
            <ChevronDown aria-hidden size={13} className={open ? "" : "collapsed"} />
          )}
          <strong>{awaiting ? "Plan ready — review and start" : stageLabel}</strong>
        </button>
        {(limited || run.estimate?.limitedSources) && (
          <span className="research-chip warning" title="No web search provider is configured">
            Limited sources
          </span>
        )}
        {run.estimate?.costUsd !== undefined && run.estimate?.costUsd !== null && !run.progress && (
          <span className="research-chip">Estimated {money(run.estimate.costUsd)}</span>
        )}
      </header>
      {open && (
        <div className="research-dock-body">
          {run.clarify && run.clarify.length > 0 && finished && (
            <div className="research-clarify">
              <p>Answer the questions above in the composer, or:</p>
              <button type="button" onClick={() => void sendPrompt("skip")}>
                Skip and start
              </button>
            </div>
          )}
          {run.plan && awaiting && (
            <PlanEditor
              key={run.plan.brief + run.plan.subQuestions.length}
              brief={run.plan.brief}
              subQuestions={run.plan.subQuestions}
              sourceUrls={run.plan.sourceUrls}
              rules={run.plan.rules}
              files={run.userSources.filter((item) => item.kind === "file")}
              onStart={(brief, items, pages) => confirmPlan(brief, items, pages)}
            />
          )}
          {!awaiting && run.userSources.length > 0 && (
            <UserSources sources={run.userSources} label="Your sources" />
          )}
          {run.plan && !awaiting && (
            <ol className="research-subquestions">
              {run.plan.subQuestions.map((item) => (
                <li key={item.id} className={item.status}>
                  <StatusIcon status={item.status} />
                  <span>{item.text}</span>
                  {item.notes > 0 && (
                    <small>
                      {item.notes} note{item.notes === 1 ? "" : "s"}
                    </small>
                  )}
                </li>
              ))}
            </ol>
          )}
          {run.progress && (
            <div className="research-meters">
              <Meter
                label="Sources"
                value={run.progress.sources}
                max={run.progress.maxSources}
                format={(value) => String(Math.round(value))}
              />
              <Meter
                label="Cost"
                value={run.progress.costUsd}
                max={run.progress.maxCostUsd}
                format={money}
              />
              <Meter
                label="Time"
                value={run.progress.elapsedS / 60}
                max={run.progress.maxMinutes}
                format={(value) => `${value.toFixed(1)} min`}
              />
            </div>
          )}
          {sources.length > 0 && (
            <ul className="research-sources-live" aria-label="Sources read">
              {sources.map((source) => (
                <li key={source.url} title={isUserFile(source.url) ? "Your file" : source.url}>
                  {isUserFile(source.url) ? (
                    <FileText className="research-favicon" aria-hidden size={14} />
                  ) : (
                    <Favicon host={hostOf(source.url)} />
                  )}
                  <span>{source.title || hostOf(source.url)}</span>
                </li>
              ))}
            </ul>
          )}
          {run.reflection && run.reflection.contradictions.length > 0 && (
            <div className="research-contradictions">
              <strong>Sources disagree</strong>
              <ul>
                {run.reflection.contradictions.map((item, index) => (
                  <li key={index}>{item.summary ?? item.topic}</li>
                ))}
              </ul>
            </div>
          )}
          {run.stage === "synthesize" && busy && run.draftChars > 0 && (
            <p className="research-note">Drafting… {run.draftChars.toLocaleString()} characters</p>
          )}
          {run.verification && (
            <p className="research-verification">
              <ShieldCheck aria-hidden size={13} />{" "}
              {run.verification.supported + run.verification.partial} of {run.verification.checked}{" "}
              cited claims supported by their sources
              {run.verification.unsupported > 0
                ? ` · ${run.verification.unsupported} marked unverified`
                : ""}
            </p>
          )}
          {run.limit && (
            <p className="research-note">Stopped early: the run reached its {run.limit}.</p>
          )}
          {finished && run.followUps.length > 0 && (
            <div className="research-follow-ups">
              <strong>Research next</strong>
              <ul aria-label="Suggested follow-up research">
                {run.followUps.map((question) => (
                  <li key={question}>
                    <button type="button" onClick={() => void sendPrompt(question)}>
                      <Search aria-hidden size={12} />
                      <span>{question}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {run.steering.length > 0 && (
            <div className="research-steering">
              <strong>Your steering</strong>
              <ul>
                {run.steering.map((text, index) => (
                  <li key={index}>{text}</li>
                ))}
              </ul>
            </div>
          )}
          {busy && !awaiting && (
            <p className="research-note">
              Type in the composer to steer the run — for example “focus more on recent studies”.
            </p>
          )}
        </div>
      )}
    </section>
  );
}
