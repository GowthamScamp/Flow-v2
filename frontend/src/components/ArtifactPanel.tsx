import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { useShallow } from "zustand/react/shallow";
import {
  CheckCircle2,
  ChevronRight,
  CircleX,
  FileCode2,
  Files,
  FileText,
  FlaskConical,
  FolderGit2,
  Layers,
  LoaderCircle,
  ListChecks,
  Microscope,
  Network,
  PackageOpen,
  PenSquare,
  X,
  type LucideIcon,
} from "lucide-react";
import type { Bootstrap } from "../api/types";
import { sandboxTier } from "../lib/sandboxTier";
import { TOOL_STATE_LABEL, toolVerb } from "../lib/toolLine";
import { useApp, type ArtifactTab } from "../store/app";
import { isProblem, researchViews, useSession, type ToolCard } from "../store/session";
import { requestFile } from "../store/workspaceFiles";
import { CapabilityChips } from "./CapabilityChips";
import { CheckpointWorkspace } from "./CheckpointWorkspace";
import { CodeWorkspace } from "./CodeWorkspace";
import { DocumentsList, documentsOf } from "./DocumentsList";
import { GraphPanel } from "./GraphPanel";
import { useCodeGraphLive } from "../store/codeGraphLive";
import { LibraryPanel } from "./LibraryPanel";
import { PlanChecklist } from "./PlanChecklist";
import { ResearchWorkspace } from "./ResearchWorkspace";
import { handleTabKeyDown } from "./tabKeyboard";

// CodeMirror and the merge view load with the first canvas, not the panel.
const CanvasPanel = lazy(() => import("./CanvasPanel"));

type WorkspaceProfile = Bootstrap["workspaces"][number];

/**
 * The rail's tabs. Steps, Outputs and In use are always there, in that
 * order, in every task, so they are where the eye expects them (UX.md §3);
 * Code adds its repository views after them.
 */
export type RailGroup = "steps" | "outputs" | "inuse" | "changes" | "files" | "graph";

const GROUP_META: Record<RailGroup, { label: string; icon: LucideIcon }> = {
  steps: { label: "Steps", icon: ListChecks },
  outputs: { label: "Outputs", icon: PackageOpen },
  inuse: { label: "In use", icon: Layers },
  changes: { label: "Changes", icon: FileCode2 },
  files: { label: "Files", icon: Files },
  graph: { label: "Graph", icon: Network },
};

/** Which tab shows each view the rest of the app can ask for. */
export const GROUP_OF: Record<ArtifactTab, RailGroup> = {
  plan: "steps",
  output: "steps",
  canvas: "outputs",
  documents: "outputs",
  report: "outputs",
  sources: "outputs",
  library: "inuse",
  changes: "changes",
  files: "files",
  graph: "graph",
};

/** The view a tab opens on when it is chosen by its own name. */
const FIRST_VIEW: Record<RailGroup, ArtifactTab> = {
  steps: "plan",
  outputs: "canvas",
  inuse: "library",
  changes: "changes",
  files: "files",
  graph: "graph",
};

type OutputView = "canvas" | "report" | "sources" | "documents";

const OUTPUT_META: Record<OutputView, { label: string; icon: LucideIcon }> = {
  report: { label: "Report", icon: Microscope },
  sources: { label: "Sources", icon: FlaskConical },
  documents: { label: "Documents", icon: FileText },
  canvas: { label: "Canvas", icon: PenSquare },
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
 * The right rail: what this task is doing and has done (Steps), what it has
 * made (Outputs), and what it is working with (In use). Code adds Changes,
 * Files and Graph. Command and test streams also appear in Code's runtime
 * panel below the conversation.
 */
export function ArtifactPanel({
  workspace,
  mode,
  onClose,
  onOpenSettings,
}: {
  workspace: WorkspaceProfile | undefined;
  mode: string;
  onClose?: () => void;
  onOpenSettings?: (section: string) => void;
}) {
  const tab = useApp((state) => state.artifactTab);
  const setTab = useApp((state) => state.setArtifactTab);
  const sessionId = useSession((state) => state.sessionId);
  const timeline = useSession((state) => state.timeline);
  const artifacts = useSession((state) => state.artifacts);
  const research = useSession(useShallow(researchViews));
  const [sourceId, setSourceId] = useState<string | null>(null);

  const errors = useMemo(() => timeline.filter(isProblem), [timeline]);
  const checkpoints = artifacts.filter((item) => item.kind === "file_checkpoint");
  const hasCanvas = artifacts.some((item) => item.kind === "canvas");
  const hasDocuments = useMemo(() => documentsOf(timeline).length > 0, [timeline]);
  const coding = mode === "coding";
  // A Work task (and a 2.x chat) reads the document library; Code reads its
  // repository instead.
  const readsLibrary = mode === "work" || mode === "chat" || mode === "research";

  /** What this task has made, newest kind first. */
  const outputViews = useMemo(() => {
    const list: OutputView[] = [...research];
    if (hasDocuments) list.push("documents");
    if (hasCanvas) list.push("canvas");
    return list;
  }, [hasCanvas, hasDocuments, research]);

  const groups = useMemo<RailGroup[]>(() => {
    const list: RailGroup[] = ["steps", "outputs", "inuse"];
    if (coding && checkpoints.length) list.push("changes");
    if (coding && workspace) list.push("files", "graph");
    return list;
  }, [checkpoints.length, coding, workspace]);

  // Keep the selection on a tab this task has, when a run ends or the
  // workspace changes.
  useEffect(() => {
    if (!groups.includes(GROUP_OF[tab])) setTab(FIRST_VIEW[groups[0]]);
  }, [groups, setTab, tab]);

  const activeGroup = groups.includes(GROUP_OF[tab]) ? GROUP_OF[tab] : groups[0];
  const outputView =
    activeGroup === "outputs"
      ? (outputViews.find((view) => view === tab) ?? outputViews[0] ?? null)
      : null;

  // "Show in graph" anywhere in the workbench brings the Graph tab forward;
  // the map then applies the request itself.
  const graphFocus = useCodeGraphLive((state) => state.focus);
  useEffect(() => {
    if (graphFocus && groups.includes("graph")) setTab("graph");
  }, [groups, graphFocus, setTab]);

  function choose(group: RailGroup): void {
    if (group === "outputs") {
      setTab(outputViews[0] ?? "canvas");
      return;
    }
    setTab(FIRST_VIEW[group]);
  }

  return (
    <aside className="artifact-panel" aria-label="Task details">
      <div className="artifact-tabs">
        <div className="artifact-tab-list" role="tablist" aria-label="Task details">
          {groups.map((group) => {
            const Icon = GROUP_META[group].icon;
            const count =
              group === "steps" ? errors.length : group === "changes" ? checkpoints.length : 0;
            return (
              <button
                key={group}
                role="tab"
                id={`artifact-tab-${group}`}
                aria-controls={`artifact-panel-${group}`}
                aria-selected={activeGroup === group}
                tabIndex={activeGroup === group ? 0 : -1}
                className={activeGroup === group ? "active" : ""}
                onClick={() => choose(group)}
                onKeyDown={handleTabKeyDown}
              >
                <Icon aria-hidden size={13} strokeWidth={1.8} />
                {GROUP_META[group].label}
                {count > 0 && (
                  <span className={`panel-count ${group === "steps" ? "alert" : ""}`}>{count}</span>
                )}
              </button>
            );
          })}
        </div>
        {onClose && (
          <button className="artifact-close" onClick={onClose} aria-label="Close the side panel">
            <X aria-hidden size={14} />
          </button>
        )}
      </div>

      {activeGroup === "steps" && (
        <div
          className="artifact-body padded"
          role="tabpanel"
          id="artifact-panel-steps"
          aria-labelledby="artifact-tab-steps"
        >
          <PlanTab />
          <OutputTab />
        </div>
      )}
      {activeGroup === "outputs" && (
        <div
          className="artifact-body rail-outputs"
          role="tabpanel"
          id="artifact-panel-outputs"
          aria-labelledby="artifact-tab-outputs"
        >
          {outputViews.length > 1 && (
            <div className="rail-subtabs" role="tablist" aria-label="Outputs">
              {outputViews.map((view) => {
                const Icon = OUTPUT_META[view].icon;
                return (
                  <button
                    key={view}
                    role="tab"
                    id={`artifact-tab-${view}`}
                    aria-selected={outputView === view}
                    tabIndex={outputView === view ? 0 : -1}
                    className={outputView === view ? "active" : ""}
                    onClick={() => setTab(view)}
                    onKeyDown={handleTabKeyDown}
                  >
                    <Icon aria-hidden size={12} strokeWidth={1.8} />
                    {OUTPUT_META[view].label}
                  </button>
                );
              })}
            </div>
          )}
          {outputView === null && (
            <div className="panel-empty">
              <strong>Nothing made yet</strong>
              <span>
                Reports, documents, drafts opened in the canvas and other things this task makes
                appear here.
              </span>
            </div>
          )}
          {(outputView === "sources" || outputView === "report") && (
            <ResearchWorkspace
              view={outputView}
              sessionId={sessionId}
              selectedSourceId={sourceId}
              onOpenSource={(next) => {
                setSourceId(next);
                setTab("sources");
              }}
            />
          )}
          {outputView === "documents" && <DocumentsList />}
          {outputView === "canvas" && (
            <Suspense fallback={<p role="status">Opening canvas…</p>}>
              <CanvasPanel />
            </Suspense>
          )}
        </div>
      )}
      {activeGroup === "inuse" && (
        <div
          className="artifact-body padded"
          role="tabpanel"
          id="artifact-panel-inuse"
          aria-labelledby="artifact-tab-inuse"
        >
          <InUseTab
            workspace={coding ? workspace : undefined}
            readsLibrary={readsLibrary}
            onOpenSettings={onOpenSettings}
          />
        </div>
      )}
      {activeGroup === "files" && (
        <div
          className="artifact-body"
          role="tabpanel"
          id="artifact-panel-files"
          aria-labelledby="artifact-tab-files"
        >
          <CodeWorkspace workspace={workspace} />
        </div>
      )}
      {activeGroup === "changes" && (
        <div
          className="artifact-body"
          role="tabpanel"
          id="artifact-panel-changes"
          aria-labelledby="artifact-tab-changes"
        >
          <CheckpointWorkspace sessionId={sessionId} />
        </div>
      )}
      {activeGroup === "graph" && workspace && (
        <div
          className="artifact-body padded"
          role="tabpanel"
          id="artifact-panel-graph"
          aria-labelledby="artifact-tab-graph"
        >
          {/* Another folder's map starts at its own top, not at a file of the last one. */}
          <GraphPanel
            key={workspace.id}
            workspaceId={workspace.id}
            onOpenFile={(path, line) => {
              // The editor is in another tab, which is not mounted yet: the
              // request waits in the store until it is.
              requestFile(workspace.id, path, line);
              setTab("files");
            }}
          />
        </div>
      )}
    </aside>
  );
}

/**
 * What this task works with: where it reads and writes, the model and the
 * services behind it, and -- in Work -- the documents it can search.
 */
function InUseTab({
  workspace,
  readsLibrary,
  onOpenSettings,
}: {
  workspace: WorkspaceProfile | undefined;
  readsLibrary: boolean;
  onOpenSettings?: (section: string) => void;
}) {
  const adapters = useSession((state) => state.adapters);
  const capabilities = useSession((state) => state.capabilities);
  return (
    <div className="rail-inuse">
      {workspace && (
        <section>
          <h3>Folder</h3>
          <p className="rail-inuse-folder">
            <FolderGit2 aria-hidden size={14} />
            <span>
              <strong>{workspace.name}</strong>
              <small>{workspace.path}</small>
            </span>
          </p>
        </section>
      )}
      {/* Known once the task has connected; no heading over nothing. */}
      {(adapters || capabilities) && (
        <section>
          <h3>Model and tools</h3>
          <CapabilityChips onOpenSettings={onOpenSettings} />
          {adapters && (
            <dl className="run-status-list run-status-adapters">
              <AdapterRow name="Model" value={adapters.llm} live={adapters.llm !== "mock"} />
              <AdapterRow
                name="Search"
                value={isOff(adapters.search) ? "Off" : adapters.search}
                live={!isOff(adapters.search) && adapters.search !== "mock"}
              />
              <AdapterRow
                name="Commands"
                value={sandboxTier(adapters.sandbox)?.label ?? adapters.sandbox}
                live={sandboxTier(adapters.sandbox)?.tone === "isolated"}
              />
              <AdapterRow
                name="Memory"
                value={MEMORY_LABEL[adapters.memory] ?? adapters.memory}
                live={adapters.memory === "qdrant" || adapters.memory === "qdrant-local"}
              />
            </dl>
          )}
        </section>
      )}
      {/* The library carries its own heading. */}
      {readsLibrary && (
        <section>
          <LibraryPanel onOpenSettings={onOpenSettings} />
        </section>
      )}
    </div>
  );
}

/** The agent's checklist and where the run is now. */
function PlanTab() {
  const plan = useSession((state) => state.plan);
  const agentState = useSession((state) => state.agentState);
  const busy = useSession((state) => state.busy);

  return (
    <>
      <PlanChecklist steps={plan} running={busy} />

      <div className="run-status">
        <div>
          <h3>Status</h3>
          <dl className="run-status-list">
            <div className="run-status-row">
              <dt>
                <span
                  className={`run-dot ${busy ? "busy" : agentState === "stopped" ? "stopped" : ""}`}
                />
              </dt>
              <dd className="run-status-state">{AGENT_STATE_LABEL[agentState] ?? agentState}</dd>
            </div>
          </dl>
        </div>
      </div>
    </>
  );
}

/** What the backend calls something that is not there. */
const isOff = (name: string) => name === "none" || name === "disabled";

/** The vector store's names, in the words of Settings. */
const MEMORY_LABEL: Record<string, string> = {
  none: "Off",
  disabled: "Off",
  "qdrant-local": "On this computer",
  qdrant: "Qdrant server",
  "qdrant-degraded": "Not working",
};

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
  const errors = timeline.filter(isProblem);

  if (!tools.length && !errors.length) {
    return (
      <div className="panel-empty">
        <strong>Nothing has run yet</strong>
        <span>
          Each step the agent takes (files read, searches, commands and their output) is recorded
          here as it happens.
        </span>
      </div>
    );
  }

  return (
    <div className="panel-output-list">
      <h3 className="rail-section-title">What ran</h3>
      {errors.map((item) => (
        <div key={item.id} className="problem-row">
          <CircleX aria-hidden size={13} />
          {item.message}
        </div>
      ))}
      {tools.map((item) => (
        <ToolRun key={item.id} tool={item} />
      ))}
    </div>
  );
}

/** What a call was about: the file, command, search or address it named. */
function toolTarget(args: Record<string, unknown>): string {
  for (const key of ["file_path", "path", "command", "query", "pattern", "url", "name"]) {
    const value = args[key];
    if (typeof value === "string" && value.trim()) return value.replace(/\s+/g, " ").trim();
  }
  return "";
}

/**
 * One call and its output. Folded once it is done: with every output open, a
 * task of any length was a wall of text in which no step could be found.
 */
function ToolRun({ tool }: { tool: ToolCard }) {
  const needsReading = tool.status === "error" || Boolean(tool.liveOutput && !tool.result);
  const [chosen, setChosen] = useState<boolean | null>(null);
  const open = chosen ?? needsReading;
  const target = toolTarget(tool.args);
  return (
    <section>
      <button
        type="button"
        className="panel-run-head"
        aria-expanded={open}
        title={`${tool.name}${target ? ` · ${target}` : ""}`}
        onClick={() => setChosen(!open)}
      >
        <ChevronRight aria-hidden size={12} className="panel-run-chevron" />
        <span>{toolVerb(tool.name)}</span>
        {target && <code>{target}</code>}
        <ToolState status={tool.status} />
      </button>
      {open && (
        // Not a live region: one growing text was read out again at every line.
        <pre>
          {tool.result ??
            tool.liveOutput ??
            (tool.status === "running" ? "Waiting for output…" : "No output was recorded.")}
        </pre>
      )}
    </section>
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
      {TOOL_STATE_LABEL[status]}
    </span>
  );
}
