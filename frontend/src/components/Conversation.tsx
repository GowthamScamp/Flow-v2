import { memo, useCallback, useEffect, useRef, useState } from "react";
import { useShallow } from "zustand/react/shallow";
import { useVirtualizer } from "@tanstack/react-virtual";
import { ArrowDown, Clock3, FlaskConical, FolderClosed, RefreshCw, WifiOff } from "lucide-react";
import {
  appModeOf,
  draftRoute,
  ITEM_NOUN,
  rememberScroll,
  savedScroll,
  type StartKind,
} from "../lib/modeMemory";
import {
  isNotice,
  isResearchTurn,
  researchQuestion,
  useSession,
  type RetryItem,
  type TimelineItem,
} from "../store/session";
import { addToDraft, FOCUS_COMPOSER_EVENT, useComposer } from "../store/composer";
import { ACTIVITY_PREFIX, transcriptRowKeys } from "../store/activity";
import { useProjects } from "../store/projects";
import { useApp } from "../store/app";
import { researchCapability } from "../lib/researchCapability";
import { useNavigate } from "../app/navigation";
import { AnswerControls, AttachmentList, PromptControls } from "./MessageControls";
import { ActivityBlock } from "./ActivityBlock";
import { ToolCallCard } from "./ToolCallCard";
import { TurnReportCard } from "./TurnReportCard";
import { VerificationCard } from "./VerificationCard";
import { ModelSetupCard } from "./ModelSetupCard";
import { Composer } from "./Composer";
import { RESEARCH_ROW, ResearchActivity, ResearchResume } from "./research/ResearchActivity";
import { ResearchReportCard } from "./research/ResearchReportCard";
import { useResearchRun } from "../store/researchRun";
import { MarkdownMessage } from "./MarkdownMessage";
import { useScrollGutter } from "../hooks/useScrollGutter";
import { FlowLogo } from "./brand/FlowLogo";

/** Within this of the end, the reader is "at the latest" and it follows again. */
const RESUME_PX = 8;

function prefersReducedMotion(): boolean {
  return (
    document.documentElement.classList.contains("reduced-motion") ||
    window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true
  );
}

interface Starter {
  /** What the chip says. */
  title: string;
  /** What choosing it puts in the composer, to edit before sending. */
  prompt: string;
  /** Turns research on for it. */
  research?: boolean;
}

/**
 * Short, safe sample tasks under the composer of a new task. Choosing one
 * fills the composer rather than sending, so the prompt can be edited first.
 */
const STARTERS: Record<StartKind, Starter[]> = {
  work: [
    {
      title: "Think through a decision",
      prompt: "Help me think through this decision, laying out the options and tradeoffs.",
    },
    {
      title: "Research a topic, with sources",
      prompt: "Research this topic and clearly separate verified evidence from model knowledge.",
      research: true,
    },
    {
      title: "Draft some writing",
      prompt: "Draft this, then tell me what is weak about it.",
    },
    {
      title: "Compare approaches",
      prompt:
        "Compare the leading approaches, their tradeoffs, and the strength of available evidence.",
      research: true,
    },
  ],
  coding: [
    {
      title: "Understand this project",
      prompt: "Explain how this project is structured and identify its main entry points.",
    },
    {
      title: "Fix failing tests",
      prompt:
        "Run the relevant tests, diagnose the failures, implement a focused fix, and verify it.",
    },
    {
      title: "Review my changes",
      prompt: "Review the current changes for bugs, security issues, and missing tests.",
    },
    {
      title: "Build a feature",
      prompt: "Help me plan and implement a production-quality feature in this project.",
    },
  ],
  research: [
    {
      title: "Explain from first principles",
      prompt: "Explain this topic from first principles.",
    },
    {
      title: "Compare approaches",
      prompt: "Compare the leading approaches and their tradeoffs.",
    },
    {
      title: "Check a claim",
      prompt: "Assess this claim and clearly state the uncertainty.",
    },
  ],
};

/** "Good morning" before noon, "Good afternoon" until six, then evening. */
export function greeting(now = new Date()): string {
  const hour = now.getHours();
  if (hour >= 5 && hour < 12) return "Good morning";
  if (hour >= 12 && hour < 18) return "Good afternoon";
  return "Good evening";
}

/** Interleaved message/tool timeline with reconnect-safe composition. */
export function Conversation({
  workspaceId,
  modelChip,
  approval,
  onOpenSettings,
  aboveComposer,
  workingIn,
}: {
  workspaceId?: string;
  /** On a new task, where it will work (Code's folder), under the composer. */
  workingIn?: React.ReactNode;
  /** Something for the person to decide, just above where they would reply. */
  aboveComposer?: React.ReactNode;
  /** The model this conversation's messages go to, shown beside Send. */
  modelChip?: React.ReactNode;
  /** How the agent may act (Code), beside the model. */
  approval?: React.ReactNode;
  /** Opens Settings at a section ("research" for web search). */
  onOpenSettings?: (section?: string) => void;
}) {
  // Rows, not items: a reply's thinking, searching and reading share one row,
  // and a research run's progress is one row under its question.
  const research = useResearchRun(
    useShallow(({ run }) => ({
      sessionId: run.mode ? run.sessionId : undefined,
      questionId: run.questionId,
      questionSeq: run.questionSeq,
      runId: run.runId,
    })),
  );
  const rowKeys = useSession(
    useShallow((state) =>
      withResearchRow(
        transcriptRowKeys(state.timeline),
        research.sessionId === state.sessionId
          ? state.timeline[researchQuestion(state.timeline, research)]?.id
          : undefined,
      ),
    ),
  );
  const waiting = useSession(waitingForReply);
  const typed = useSession((state) => state.waitingMessages.length);
  const connected = useSession((state) => state.connected);
  const historyLoaded = useSession((state) => state.historyLoaded);
  const reconnectAttempt = useSession((state) => state.reconnectAttempt);
  const connectionHalted = useSession((state) => state.connectionHalted);
  const reconnectNow = useSession((state) => state.reconnectNow);
  const sessionId = useSession((state) => state.sessionId);
  const transportEnabled = useSession((state) => state.transportEnabled);
  const mode = useSession((state) => state.mode);
  const usage = useSession((state) => state.usage);
  const scrollerRef = useRef<HTMLDivElement>(null);
  const transcriptRef = useRef<HTMLDivElement>(null);
  const shellRef = useRef<HTMLDivElement>(null);
  // The chat box matches the transcript's scrollbar gutter, so the answer
  // column and the box share both edges.
  useScrollGutter(scrollerRef, shellRef);
  // Whether new output keeps the view pinned to the end. The ref is the truth:
  // the input handlers below change it synchronously, so a frame already
  // scheduled to follow the tail sees the reader's scroll before it runs. The
  // state only drives the "Jump to latest" button.
  const followingRef = useRef(true);
  const [following, setFollowingState] = useState(true);
  const setFollowing = useCallback((next: boolean) => {
    followingRef.current = next;
    setFollowingState(next);
  }, []);
  // The offset this component last scrolled to itself: that scroll event is
  // ours, not the reader's.
  const ownScrollRef = useRef<number | null>(null);
  const lastTopRef = useRef(0);
  const frameRef = useRef(0);
  const contextRatio = usage?.budget ? usage.context / usage.budget : 0;
  const rows = useVirtualizer({
    count: rowKeys.length,
    getScrollElement: () => scrollerRef.current,
    getItemKey: (index) => rowKeys[index] ?? index,
    estimateSize: (index) => {
      const key = rowKeys[index] ?? "";
      // A header row. A live block is expanded and much taller, but that is
      // one row at the tail that `measureElement` corrects on its first frame,
      // whereas every finished block in the transcript is collapsed.
      if (key.startsWith(ACTIVITY_PREFIX) || key === RESEARCH_ROW) return 44;
      const item = useSession.getState().timeline.find((entry) => entry.id === key);
      if (item?.kind === "tool") return 112;
      if (item?.kind === "assistant") return 150;
      return 76;
    },
    overscan: 8,
  });

  useEffect(() => {
    setFollowing(true);
  }, [sessionId, setFollowing]);

  // Coming back to a conversation (mode switch, reopen) lands where you were,
  // unless you were following the latest output, which stays the default.
  const restoredFor = useRef<string | null>(null);
  useEffect(() => {
    if (!sessionId || !rowKeys.length || restoredFor.current === sessionId) return;
    restoredFor.current = sessionId;
    const memory = savedScroll(sessionId);
    if (!memory || memory.atBottom) return;
    setFollowing(false);
    const frame = window.requestAnimationFrame(() => {
      if (!scrollerRef.current) return;
      ownScrollRef.current = memory.top;
      scrollerRef.current.scrollTop = memory.top;
    });
    return () => window.cancelAnimationFrame(frame);
  }, [sessionId, rowKeys.length, setFollowing]);

  /**
   * Pin the view to the end, at most once per frame.
   *
   * This used to call the virtualizer's `scrollToIndex` on every token. That
   * re-anchors over several frames while it measures, and each call cancelled
   * the browser's smooth wheel scroll -- so a reader scrolling up mid-answer was
   * pulled straight back down. Setting the offset directly, after the reader's
   * input has had its say, cannot fight them.
   */
  const followTail = useCallback(() => {
    if (frameRef.current) return;
    frameRef.current = window.requestAnimationFrame(() => {
      frameRef.current = 0;
      const element = scrollerRef.current;
      if (!element || !followingRef.current) return;
      const end = Math.max(0, element.scrollHeight - element.clientHeight);
      if (Math.abs(element.scrollTop - end) < 1) return;
      ownScrollRef.current = end;
      element.scrollTop = end;
    });
  }, []);

  useEffect(() => () => window.cancelAnimationFrame(frameRef.current), []);

  // Rows are measured after they render, so the transcript keeps growing after
  // the update that added the text; follow every change of its height.
  useEffect(() => {
    const element = transcriptRef.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      if (followingRef.current) followTail();
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [followTail]);

  // The reader's intent to look back releases the tail at once, however close
  // to the end they still are: a wheel or trackpad flick moves only a few
  // pixels before the next token would otherwise pull the view down again.
  useEffect(() => {
    const element = scrollerRef.current;
    if (!element) return;
    let touchY: number | null = null;
    const release = () => {
      if (followingRef.current) setFollowing(false);
    };
    const onWheel = (event: WheelEvent) => {
      if (event.deltaY < 0) release();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "PageUp" || event.key === "ArrowUp" || event.key === "Home") release();
    };
    const onTouchStart = (event: TouchEvent) => {
      touchY = event.touches[0]?.clientY ?? null;
    };
    const onTouchMove = (event: TouchEvent) => {
      const y = event.touches[0]?.clientY;
      // The finger moving down drags the content down: back through the answer.
      if (touchY !== null && y !== undefined && y > touchY + 4) release();
    };
    const onPointerDown = (event: PointerEvent) => {
      // Past the content box is the scrollbar: its thumb or arrows.
      if (event.offsetX >= element.clientWidth) release();
    };
    element.addEventListener("wheel", onWheel, { passive: true });
    element.addEventListener("keydown", onKeyDown);
    element.addEventListener("touchstart", onTouchStart, { passive: true });
    element.addEventListener("touchmove", onTouchMove, { passive: true });
    element.addEventListener("pointerdown", onPointerDown);
    return () => {
      element.removeEventListener("wheel", onWheel);
      element.removeEventListener("keydown", onKeyDown);
      element.removeEventListener("touchstart", onTouchStart);
      element.removeEventListener("touchmove", onTouchMove);
      element.removeEventListener("pointerdown", onPointerDown);
    };
  }, [setFollowing]);

  function onScroll() {
    const element = scrollerRef.current;
    if (!element) return;
    const top = element.scrollTop;
    const distance = element.scrollHeight - top - element.clientHeight;
    const own = ownScrollRef.current !== null && Math.abs(top - ownScrollRef.current) < 2;
    if (own) {
      ownScrollRef.current = null;
    } else if (followingRef.current) {
      // Any other way of moving back (scrollbar arrows, autoscroll, find in
      // page) also lets go. A shrinking row clamps the offset upward too, but
      // leaves the view at the end, which is not a reason to stop following.
      if (top < lastTopRef.current - 2 && distance > RESUME_PX) setFollowing(false);
    } else if (distance <= RESUME_PX) {
      setFollowing(true);
    }
    lastTopRef.current = top;
    if (sessionId && restoredFor.current === sessionId) {
      rememberScroll(sessionId, { top, atBottom: distance <= RESUME_PX });
    }
  }

  function jumpToLatest() {
    setFollowing(true);
    const element = scrollerRef.current;
    if (!element) return;
    const end = Math.max(0, element.scrollHeight - element.clientHeight);
    ownScrollRef.current = end;
    element.scrollTo({ top: end, behavior: prefersReducedMotion() ? "auto" : "smooth" });
  }

  // A new task, not yet sent. The composer moves to the middle of the page,
  // with the greeting above it and ideas below -- the same composer element,
  // so typing and focus survive the first message. A saved task is never the
  // home, even for the moment its history is empty while it loads: the layout
  // would flash between the two.
  const home = rowKeys.length === 0 && !sessionId;
  const ready = connected || (transportEnabled && !sessionId);

  return (
    <div className={`conversation-shell ${home ? "conversation-home" : ""}`} ref={shellRef}>
      {!connected && sessionId && transportEnabled && (
        <div className="connection-banner" role="status">
          <WifiOff aria-hidden size={15} />
          <span>
            {connectionHalted
              ? `This ${ITEM_NOUN[appModeOf(mode)].one} could not start. Fix the problem shown below, then retry.`
              : reconnectAttempt
                ? `Connection lost · retry ${reconnectAttempt} is scheduled. Your draft remains local.`
                : "Connecting to the local agent…"}
          </span>
          <button onClick={reconnectNow}>
            <RefreshCw aria-hidden size={12} />
            Retry now
          </button>
        </div>
      )}
      {contextRatio >= 0.8 && (
        <div className={`context-warning ${contextRatio >= 0.95 ? "critical" : ""}`}>
          Context is {Math.round(contextRatio * 100)}% full. Flow will preserve the plan, recent
          turns, and referenced artifacts while compacting older completed rounds.
        </div>
      )}
      <TailObserver following={following} count={rowKeys.length + typed} followTail={followTail} />
      <div className="conversation-scroll" ref={scrollerRef} onScroll={onScroll}>
        <div
          ref={transcriptRef}
          className={`transcript ${rowKeys.length ? "virtual-transcript" : ""}`}
          style={
            rowKeys.length
              ? { height: rows.getTotalSize() + (waiting ? PENDING_ROW_PX : 0) }
              : undefined
          }
        >
          {rowKeys.length === 0 &&
            // Reopening a conversation resets the store to FRESH -- empty
            // timeline, not yet connected -- with the session id already set.
            // That used to fall through to the empty state, which announced
            // "Connect a model to begin" directly under a banner reading
            // "Connecting to the local agent". Restoring is its own state.
            (sessionId && !connected && !historyLoaded ? (
              <RestoringTranscript />
            ) : (
              <EmptyState ready={ready} onOpenSettings={onOpenSettings} />
            ))}
          {rows.getVirtualItems().map((virtualRow) => {
            const id = rowKeys[virtualRow.index];
            return (
              <div
                key={id}
                ref={rows.measureElement}
                data-index={virtualRow.index}
                className="virtual-transcript-row"
                style={{ transform: `translateY(${virtualRow.start}px)` }}
              >
                {id === RESEARCH_ROW ? (
                  <div className="transcript-item transcript-activity">
                    <ResearchActivity />
                  </div>
                ) : id.startsWith(ACTIVITY_PREFIX) ? (
                  <div className="transcript-item transcript-activity">
                    <ActivityBlock firstId={id.slice(ACTIVITY_PREFIX.length)} />
                  </div>
                ) : (
                  <ConversationItemById id={id} />
                )}
              </div>
            );
          })}
          {waiting && rowKeys.length > 0 && (
            // One more row after the last message, so the follow-tail scroll
            // reaches it like any other.
            <div
              className="virtual-transcript-row"
              style={{ transform: `translateY(${rows.getTotalSize()}px)` }}
            >
              <PendingReply />
            </div>
          )}
        </div>
        <WaitingMessages />
      </div>
      {!following && rowKeys.length > 0 && (
        // Anchored to the composer's top edge rather than offset from the
        // bottom of the view: the composer's height varies (hint row,
        // attachments, a grown prompt), and a fixed offset parked the button
        // on top of Send.
        <div className="jump-latest-anchor">
          <button
            className="jump-latest"
            onClick={jumpToLatest}
            aria-label="Jump to latest"
            title="Jump to latest"
          >
            <ArrowDown aria-hidden size={16} />
          </button>
        </div>
      )}
      {mode === "research" && <ResearchResume />}
      {aboveComposer}
      <Composer workspaceId={workspaceId} modelChip={modelChip} approval={approval} />
      {home && (
        <HomeSuggestions ready={ready} workingIn={workingIn} onOpenSettings={onOpenSettings} />
      )}
    </div>
  );
}

/** The waiting row's height, matching `.pending-reply` (2.75rem). */
const PENDING_ROW_PX = 44;

/**
 * True from sending a prompt until the reply's first sign of life -- thinking,
 * an answer or a tool call. On a local model that wait was a frozen screen
 * for up to a minute while Ollama started, loaded and read the prompt.
 */
function waitingForReply(state: ReturnType<typeof useSession.getState>): boolean {
  if (!state.busy) return false;
  for (let index = state.timeline.length - 1; index >= 0; index -= 1) {
    const kind = state.timeline[index].kind;
    if (kind === "user") return true;
    if (kind === "assistant" || kind === "thinking" || kind === "tool") return false;
  }
  return false;
}

/** What the wait is for: starting Ollama, loading the model, or reading. */
function PendingReply() {
  const status = useSession((state) => state.modelStatus);
  const mode = useSession((state) => state.mode);
  const loading = status?.state === "starting" || status?.state === "loading";
  // A research run shows its own progress in the dock below.
  if (mode === "research" && !loading) return null;
  return (
    <div className="pending-reply" role="status" aria-live="polite">
      <span className="pending-reply-dots" aria-hidden>
        <i />
        <i />
        <i />
      </span>
      <span>{loading ? status.message : "Thinking…"}</span>
    </div>
  );
}

/**
 * What was typed while Flow works and has not been read yet, below the answer
 * it is still writing. It moves into the transcript when Flow reads it.
 */
function WaitingMessages() {
  const messages = useSession((state) => state.waitingMessages);
  if (!messages.length) return null;
  return (
    <div className="waiting-messages">
      {messages.map((message) => (
        <div key={message.id} className="user-message">
          {message.text}
        </div>
      ))}
      <span className="waiting-messages-note" role="status">
        <Clock3 aria-hidden size={12} />
        Waiting: Flow answers this next
      </span>
    </div>
  );
}

/** Token updates affect this small observer and the live row, not the shell. */
function TailObserver({
  following,
  count,
  followTail,
}: {
  following: boolean;
  count: number;
  followTail: () => void;
}) {
  const tail = useSession((state) => state.timeline[state.timeline.length - 1]);
  const tailLength =
    tail && (tail.kind === "assistant" || tail.kind === "user") ? tail.text.length : 0;
  const announced = useRef(new Set<string>());
  const reply = tail?.kind === "assistant" ? tail : null;
  if (reply?.streaming) announced.current.add(reply.id);
  const announcement =
    reply && announced.current.has(reply.id)
      ? reply.streaming
        ? "Flow is responding…"
        : reply.text
      : "";
  useEffect(() => {
    if (following && count) followTail();
    // Per-row measureElement preserves the virtualizer's measurement cache.
  }, [following, count, tailLength, followTail]);
  return (
    <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
      {announcement}
    </div>
  );
}

const ConversationItemById = memo(function ConversationItemById({ id }: { id: string }) {
  const item = useSession((state) => state.timeline.find((entry) => entry.id === id));
  return item ? <ConversationItem item={item} /> : null;
});

/** Shown while a reopened conversation's transcript is still being restored. */
function RestoringTranscript() {
  return (
    <div className="transcript-restoring" role="status" aria-live="polite">
      <span className="transcript-restoring-bar" aria-hidden>
        <i />
      </span>
      Restoring the history...
    </div>
  );
}

/**
 * A new conversation started inside a project joins it (B-198); this is the
 * way to one that does not, in the same mode.
 */
function StartOutsideProject({ mode }: { mode: StartKind }) {
  const navigate = useNavigate();
  return (
    <button
      type="button"
      className="empty-in-project-leave"
      onClick={() => {
        useSession.getState().startConversation(mode);
        navigate(draftRoute(mode));
      }}
    >
      Start outside the project
    </button>
  );
}

function EmptyState({
  ready,
  onOpenSettings,
}: {
  ready: boolean;
  onOpenSettings?: (section?: string) => void;
}) {
  const mode = useSession((state) => state.mode);
  const sessionId = useSession((state) => state.sessionId);
  const inProject = useProjects((state) =>
    state.draftProjectId
      ? state.projects?.find((project) => project.id === state.draftProjectId)
      : undefined,
  );
  // A Work task must not inherit the coding copy: that promised a repository
  // plan and offered "Find and fix the failing tests" as a starter.
  const kind: StartKind = mode === "research" || mode === "work" ? mode : "coding";

  return (
    <div className="conversation-empty">
      <FlowLogo size={30} />
      <h1>
        {ready
          ? kind === "research"
            ? "What should we research?"
            : `${greeting()}. What should we work on?`
          : "Connect a model to begin"}
      </h1>
      {inProject && (
        <p className="empty-in-project">
          <FolderClosed aria-hidden size={13} />
          In the project {inProject.name}
          <StartOutsideProject mode={kind} />
        </p>
      )}
      {/* On a new task it is under the box (HomeSuggestions). */}
      {kind === "research" && sessionId && <ResearchNote onOpenSettings={onOpenSettings} />}
    </div>
  );
}

/** What Standard and Deep do, and what is missing to search the web. */
function ResearchNote({ onOpenSettings }: { onOpenSettings?: (section?: string) => void }) {
  const sessionId = useSession((state) => state.sessionId);
  const researchWebAvailable = useSession((state) => state.researchWebAvailable);
  const settings = useApp((state) => state.bootstrap?.settings);
  // A connected task hears from the server whether it can search the web. A new
  // one is not connected until its first message, and the store's "false" there
  // only means "not told yet": it showed "No web search is set up" with Tavily
  // configured. Before the first message the settings answer instead.
  const capability = !sessionId && settings ? researchCapability(settings) : null;
  const webSearch = capability ? capability.tone : researchWebAvailable ? "verified" : "";
  return (
    <div className="research-empty">
      <p>
        <FlaskConical aria-hidden size={13} />
        <strong>Standard</strong> searches the web and answers with citations; <strong>Deep</strong>{" "}
        plans the question, reads sources in full and writes a cited report.
      </p>
      {webSearch !== "verified" && (
        <p className="research-empty-setup">
          {webSearch === "fallback" && capability
            ? capability.detail
            : "No web search is set up, so research reads only key-free scholarly and reference sources."}
          {onOpenSettings && (
            <button type="button" onClick={() => onOpenSettings("research")}>
              Set up web search
            </button>
          )}
        </p>
      )}
    </div>
  );
}

/**
 * Under the composer of a new task: where it will work, or what research does,
 * then ideas to start from -- or, with no model ready, the one thing to do about
 * that. What changes with research is here, so that the box stays where it is.
 */
function HomeSuggestions({
  ready,
  workingIn,
  onOpenSettings,
}: {
  ready: boolean;
  workingIn?: React.ReactNode;
  onOpenSettings?: (section?: string) => void;
}) {
  const mode = useSession((state) => state.mode);
  const setResearch = useSession((state) => state.setResearch);
  const setDraft = useComposer((state) => state.setDraft);
  const kind: StartKind = mode === "research" || mode === "work" ? mode : "coding";

  if (!ready) {
    return (
      <div className="home-below">
        <ModelSetupCard onOpenSettings={onOpenSettings} />
      </div>
    );
  }

  return (
    <div className="home-below">
      {workingIn}
      {kind === "research" && <ResearchNote onOpenSettings={onOpenSettings} />}
      <div className="starter-chips" aria-label="Ideas to start from">
        {STARTERS[kind].map((item) => (
          <button
            key={item.title}
            title={item.prompt}
            onClick={() => {
              if (item.research) {
                // Ahead of anything typed: that may be the topic. The ideas
                // change with research, and would take the focus with them.
                addToDraft(useComposer.getState().context, item.prompt);
                void setResearch(true);
                window.dispatchEvent(new Event(FOCUS_COMPOSER_EVENT));
              } else {
                setDraft(item.prompt);
              }
            }}
          >
            {item.research && <FlaskConical aria-hidden size={13} />}
            {item.title}
          </button>
        ))}
      </div>
    </div>
  );
}

/** The research block's row, right after the question that run answers. */
function withResearchRow(keys: string[], question: string | undefined): string[] {
  const at = question === undefined ? -1 : keys.indexOf(question);
  if (at < 0) return keys;
  return [...keys.slice(0, at + 1), RESEARCH_ROW, ...keys.slice(at + 1)];
}

/**
 * Tool card plus the evidence it registered (streamed mid-run): research
 * sources for a web search, library documents for a chat retrieval.
 */
function ToolCardWithSources({ card }: { card: Extract<TimelineItem, { kind: "tool" }> }) {
  const sources = useSession((s) =>
    s.liveSources.some((source) => source.toolCallId === card.toolCallId)
      ? s.liveSources
      : EMPTY_SOURCES,
  );
  const documents = useSession((s) =>
    s.liveDocuments.some((item) => item.toolCallId === card.toolCallId)
      ? s.liveDocuments
      : EMPTY_SOURCES,
  );
  const own = sources.filter((source) => source.toolCallId === card.toolCallId);
  const ownDocuments = documents.filter((item) => item.toolCallId === card.toolCallId);
  return <ToolCallCard card={card} sources={own} documents={ownDocuments} />;
}

const EMPTY_SOURCES: never[] = [];

/** What Continue sends: a plain request, as the user would type it. */
export const CONTINUE_PROMPT =
  "Go on from where you stopped. First check what is already done, then finish the rest.";

/**
 * A turn the user stopped, with the way to carry on: on the last turn only,
 * where "go on" means this one. Not with research on: asked as a question, these
 * words would start a run about themselves. Nor for research that was stopped,
 * which only a research run can take up again.
 */
function StoppedNotice({ id, message }: { id: string; message: string }) {
  const sendPrompt = useSession((state) => state.sendPrompt);
  const run = useResearchRun((state) => state.run);
  const canContinue = useSession((state) => {
    if (state.busy || state.submitting || !state.connected || state.mode === "research")
      return false;
    if (run.mode && run.sessionId === state.sessionId && isResearchTurn(state.timeline, run))
      return false;
    const at = state.timeline.findIndex((entry) => entry.id === id);
    return at >= 0 && !state.timeline.slice(at + 1).some((entry) => entry.kind === "user");
  });
  return (
    <div className="conversation-notice">
      <span>{message}</span>
      {canContinue && (
        <button type="button" onClick={() => void sendPrompt(CONTINUE_PROMPT)}>
          Continue
        </button>
      )}
    </div>
  );
}

/** The provider did not answer: tried again now, or what became of it. */
function RetryNotice({ item }: { item: RetryItem }) {
  // Whatever came after it says that the wait is over, and so does the end.
  const trying = useSession((state) => state.busy && state.timeline.at(-1)?.id === item.id);
  if (trying) {
    return (
      <div className="retry-message" role="status">
        <span />
        <strong>
          The model provider did not answer; retrying ({item.attempt} of {item.maxAttempts})
        </strong>
        <code>{item.reason}</code>
      </div>
    );
  }
  return (
    <div className="conversation-notice">
      <span>
        The model provider did not answer; retried ({item.attempt} of {item.maxAttempts})
      </span>{" "}
      <code>{item.reason}</code>
    </div>
  );
}

const ConversationItem = memo(function ConversationItem({ item }: { item: TimelineItem }) {
  let content: React.ReactNode;
  if (item.kind === "user") {
    content = (
      <>
        <div className="user-message">
          {item.text}
          {item.attachments && <AttachmentList attachments={item.attachments} />}
        </div>
        <PromptControls item={item} />
      </>
    );
  } else if (item.kind === "assistant") {
    content = (
      <div className="assistant-message">
        <MarkdownMessage text={item.text} streaming={item.streaming} />
        {item.incomplete && <div className="conversation-notice">Incomplete answer</div>}
        {item.streaming ? (
          // Decorative: the live region above carries the streaming state.
          <span className="caret" aria-hidden />
        ) : (
          <>
            <ResearchReportCard answerId={item.id} />
            <AnswerControls item={item} />
          </>
        )}
      </div>
    );
  } else if (item.kind === "tool") {
    content = <ToolCardWithSources card={item} />;
  } else if (item.kind === "thinking") {
    // Thinking is always part of an activity row; this is the same view.
    content = <ActivityBlock firstId={item.id} />;
  } else if (item.kind === "verification") {
    content = <VerificationCard item={item} />;
  } else if (item.kind === "turn_report") {
    content = <TurnReportCard item={item} />;
  } else if (item.kind === "retry") {
    content = <RetryNotice item={item} />;
  } else if (item.code === "stopped") {
    content = <StoppedNotice id={item.id} message={item.message} />;
  } else if (isNotice(item)) {
    content = <div className="conversation-notice">{item.message}</div>;
  } else {
    const friendly = errorTitle(item.code);
    const hint = item.hint ?? errorHint(item.code);
    content = (
      <div className="conversation-error" role="alert">
        {friendly && <strong>{friendly}</strong>}
        <span>{item.message}</span>
        {hint && <p>{hint}</p>}
      </div>
    );
  }
  return <div className={`transcript-item transcript-${item.kind}`}>{content}</div>;
});

/** Whether the model or its provider is what failed, so that advice about it fits. */
function aboutProvider(code: string): boolean {
  return (
    /^(provider|ollama|model)_/.test(code) || code.includes("upstream") || code === "run_error"
  );
}

/** What happened, in words, for the error codes a run can end with. */
function errorTitle(code: string | undefined): string | null {
  if (!code) return null;
  // The run's own limits and safeguards, not the provider (B-206).
  if (code === "run_budget_reached") return "The run stopped at its limit";
  if (code === "run_stuck") return "The run stopped going round in circles";
  if (code === "run_tools_failed") return "The tool calls kept failing";
  if (code === "empty_response") return "The model returned an empty answer";
  if (code === "model_out_of_memory") return "The model ran out of memory";
  if (!aboutProvider(code)) return null;
  if (code.includes("rate_limit")) return "The model provider is rate-limiting requests";
  if (code.includes("overloaded")) return "The model provider is overloaded";
  if (code.includes("auth")) return "The model provider rejected the credentials";
  if (code.includes("context")) return "The history no longer fits the model's context";
  if (code.includes("network") || code.includes("timeout"))
    return "The model provider could not be reached";
  if (code.startsWith("provider") || code.includes("upstream") || code === "run_error")
    return "The model provider returned an error";
  return null;
}

/**
 * What to do next, when the server did not send a more specific hint. None for
 * what is not the provider's doing: testing it fixes no expired request.
 */
function errorHint(code: string | undefined): string | null {
  if (!code || !aboutProvider(code)) return null;
  if (code === "model_out_of_memory") {
    return "Close other apps, lower the context size in Settings, or choose a smaller model.";
  }
  if (code.includes("rate_limit") || code.includes("overloaded")) {
    return "Wait a moment, then send the message again.";
  }
  if (code.includes("auth")) {
    return "Check the provider's API key in Settings → Providers & models.";
  }
  if (code.includes("context")) {
    return "Start a new task or session, or let Flow summarize older messages and retry.";
  }
  return "Retry the message. If it keeps failing, test the provider in Settings → Providers & models.";
}
