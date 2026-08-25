import { useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  CircleX,
  FileCode2,
  Files,
  FlaskConical,
  LoaderCircle,
  ListChecks,
  Microscope,
  Network,
  TerminalSquare,
  X,
  type LucideIcon,
} from "lucide-react";
import type { Bootstrap } from "../api/types";
import { useApp, type ArtifactTab } from "../store/app";
import { useSession } from "../store/session";
import { CheckpointWorkspace } from "./CheckpointWorkspace";
import { CodeWorkspace } from "./CodeWorkspace";
import { GraphPanel } from "./GraphPanel";
import { PlanChecklist } from "./PlanChecklist";
import { ResearchWorkspace } from "./ResearchWorkspace";

type WorkspaceProfile = Bootstrap["workspaces"][number];

const TAB_META: Record<ArtifactTab, { label: string; icon: LucideIcon }> = {
  plan: { label: "Plan", icon: ListChecks },
  files: { label: "Files", icon: Files },
  changes: { label: "Changes", icon: FileCode2 },
  graph: { label: "Graph", icon: Network },
  sources: { label: "Sources", icon: FlaskConical },
  report: { label: "Report", icon: Microscope },
  output: { label: "Trace", icon: TerminalSquare },
};

const AGENT_STATE_LABEL: Record<string, string> = {
  idle: "Idle",
  calling_model: "Thinking",
  running_tool: "Running a tool",
  awaiting_approval: "Awaiting approval",
  stopped: "Stopped",
  done: "Done",
};

/**
 * One contextual panel for plans, artifacts, and the complete tool trace.
 * Command/test streams also appear in the dedicated runtime panel below.
 *
 * Tabs are contextual: a tab exists only when the run has produced something
 * for it, so an empty session shows Plan alone rather than six dead headings.
 */
export function ArtifactPanel({
  workspace,
  mode,
  onClose,
}: {
  workspace: WorkspaceProfile | undefined;
  mode: string;
  onClose?: () => void;
}) {
  const tab = useApp((state) => state.artifactTab);
  const setTab = useApp((state) => state.setArtifactTab);
  const sessionId = useSession((state) => state.sessionId);
  const timeline = useSession((state) => state.timeline);
  const artifacts = useSession((state) => state.artifacts);
  const [sourceId, setSourceId] = useState<string | null>(null);

  const tools = useMemo(() => timeline.filter((item) => item.kind === "tool"), [timeline]);
  const errors = useMemo(() => timeline.filter((item) => item.kind === "error"), [timeline]);
  const checkpoints = artifacts.filter((item) => item.kind === "file_checkpoint");
  const research = mode === "research";

  const available = useMemo<ArtifactTab[]>(() => {
    const list: ArtifactTab[] = ["plan"];
    if (workspace) list.push("files");
    if (checkpoints.length) list.push("changes");
    if (workspace && mode === "coding") list.push("graph");
    if (research && sessionId) list.push("sources", "report");
    if (tools.length || errors.length) list.push("output");
    return list;
  }, [checkpoints.length, errors.length, mode, research, sessionId, tools.length, workspace]);

  // Keep the selection valid when a run ends or the workspace changes.
  useEffect(() => {
    if (!available.includes(tab)) setTab(available[0]);
  }, [available, setTab, tab]);

  const active = available.includes(tab) ? tab : available[0];

  return (
    <aside className="artifact-panel" aria-label="Artifacts">
      <div className="artifact-tabs" role="tablist">
        {available.map((item) => {
          const Icon = TAB_META[item].icon;
          const count =
            item === "output" ? errors.length : item === "changes" ? checkpoints.length : 0;
          return (
            <button
              key={item}
              role="tab"
              aria-selected={active === item}
              className={active === item ? "active" : ""}
              onClick={() => setTab(item)}
            >
              <Icon aria-hidden size={13} strokeWidth={1.8} />
              {TAB_META[item].label}
              {count > 0 && (
                <span className={`panel-count ${item === "output" ? "alert" : ""}`}>{count}</span>
              )}
            </button>
          );
        })}
        {onClose && (
          <button className="artifact-close" onClick={onClose} aria-label="Close artifact panel">
            <X aria-hidden size={14} />
          </button>
        )}
      </div>

      {active === "plan" && (
        <div className="artifact-body padded">
          <PlanTab />
        </div>
      )}
      {active === "files" && (
        <div className="artifact-body">
          <CodeWorkspace workspace={workspace} />
        </div>
      )}
      {active === "changes" && (
        <div className="artifact-body">
          <CheckpointWorkspace sessionId={sessionId} />
        </div>
      )}
      {active === "graph" && workspace && (
        <div className="artifact-body padded">
          <GraphPanel workspaceId={workspace.id} />
        </div>
      )}
      {(active === "sources" || active === "report") && (
        <div className="artifact-body">
          <ResearchWorkspace
            view={active}
            sessionId={sessionId}
            selectedSourceId={sourceId}
            onOpenSource={(next) => {
              setSourceId(next);
              setTab("sources");
            }}
          />
        </div>
      )}
      {active === "output" && (
        <div className="artifact-body padded">
          <OutputTab />
        </div>
      )}
    </aside>
  );
}

/** The agent's checklist, plus the run status that used to have no home. */
function PlanTab() {
  const plan = useSession((state) => state.plan);
  const agentState = useSession((state) => state.agentState);
  const adapters = useSession((state) => state.adapters);
  const usage = useSession((state) => state.usage);
  const busy = useSession((state) => state.busy);
  const percent = usage?.budget
    ? Math.min(100, Math.round((usage.context / usage.budget) * 100))
    : 0;

  return (
    <>
      <PlanChecklist steps={plan} />

      <div className="run-status">
        <div>
          <h3>Status</h3>
          <div className="run-status-row">
            <dt>
              <span
                className={`run-dot ${busy ? "busy" : agentState === "stopped" ? "stopped" : ""}`}
              />
            </dt>
            <dd style={{ marginRight: "auto", marginLeft: 8 }}>
              {AGENT_STATE_LABEL[agentState] ?? agentState}
            </dd>
          </div>
        </div>

        {adapters && (
          <div>
            <h3>Adapters</h3>
            <dl style={{ display: "grid", gap: 6, margin: 0 }}>
              <AdapterRow name="Model" value={adapters.llm} live={adapters.llm !== "mock"} />
              <AdapterRow name="Search" value={adapters.search} live={adapters.search !== "mock"} />
              <AdapterRow
                name="Sandbox"
                value={adapters.sandbox}
                live={adapters.sandbox !== "local"}
              />
              <AdapterRow name="Memory" value={adapters.memory} live={adapters.memory !== "none"} />
            </dl>
          </div>
        )}

        {usage && (
          <div>
            <h3>Context budget</h3>
            <div className="budget-legend">
              <span>{usage.context.toLocaleString()} tok</span>
              <span>{usage.budget.toLocaleString()}</span>
            </div>
            <div className="budget-track">
              <i className={percent > 85 ? "high" : ""} style={{ width: `${percent}%` }} />
            </div>
          </div>
        )}
      </div>
    </>
  );
}

function AdapterRow({ name, value, live }: { name: string; value: string; live: boolean }) {
  return (
    <div className="run-status-row">
      <dt>{name}</dt>
      <dd>
        <span className={`run-dot ${live ? "live" : ""}`} />
        {value}
      </dd>
    </div>
  );
}

/**
 * The complete tool trace, including non-command tools. The runtime panel
 * separately focuses on command/test streams and actionable problems.
 */
function OutputTab() {
  const timeline = useSession((state) => state.timeline);
  const tools = timeline.filter((item) => item.kind === "tool");
  const errors = timeline.filter((item) => item.kind === "error");

  if (!tools.length && !errors.length) {
    return (
      <div className="panel-empty">
        <strong>No tool trace yet</strong>
        <span>
          Tool calls, streamed command output, and errors are recorded here. Commands run under
          the approval posture — this is not an unrestricted host shell.
        </span>
      </div>
    );
  }

  return (
    <div className="panel-output-list">
      {errors.map((item) => (
        <div key={item.id} className="problem-row">
          <CircleX aria-hidden size={13} />
          {item.message}
        </div>
      ))}
      {tools.map((item) => (
        <section key={item.id}>
          <header>
            <code>{item.name}</code>
            <ToolState status={item.status} />
          </header>
          <pre aria-live={item.status === "running" ? "polite" : "off"}>
            {item.result ?? item.liveOutput ?? "Waiting for output…"}
          </pre>
        </section>
      ))}
    </div>
  );
}

function ToolState({ status }: { status: "running" | "ok" | "error" }) {
  return (
    <span className={`tool-state ${status}`}>
      {status === "running" ? (
        <LoaderCircle aria-hidden size={11} />
      ) : status === "ok" ? (
        <CheckCircle2 aria-hidden size={11} />
      ) : (
        <CircleX aria-hidden size={11} />
      )}
      {status}
    </span>
  );
}
