import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useActivityToggle } from "../../store/activity";
import { useResearchRun, type ResearchRunView } from "../../store/researchRun";
import { useSession, type TimelineItem } from "../../store/session";

// jsdom does no layout: render every transcript row.
vi.mock("@tanstack/react-virtual", () => ({
  useVirtualizer: (options: { count: number }) => ({
    getTotalSize: () => options.count * 120,
    getVirtualItems: () =>
      Array.from({ length: options.count }, (_, index) => ({
        index,
        key: index,
        start: index * 120,
        size: 120,
      })),
    measureElement: () => undefined,
    measure: () => undefined,
    scrollToIndex: () => undefined,
  }),
}));

import { Conversation } from "../Conversation";
import { ResearchActivity, ResearchResume, researchSummary } from "./ResearchActivity";

const QUESTION: TimelineItem = { kind: "user", id: "u1", text: "When was the Kerr metric found?" };
const ANSWER: TimelineItem = {
  kind: "assistant",
  id: "a1",
  text: "Roy Kerr found it in 1963 [1].",
  streaming: false,
};

function update(kind: string, data: Record<string, unknown>): void {
  act(() => useResearchRun.getState().apply(kind, data));
}

/** What the server says the run on screen rests on. */
function restOn(rests: Partial<ResearchRunView>): void {
  act(() => useResearchRun.setState(({ run }) => ({ run: { ...run, ...rests } })));
}

const OFFER = {
  run_id: "r1",
  stage: "research",
  question: "Kerr?",
  updated_at: 0,
  sessionId: "s1",
};

function startStandard(): void {
  act(() => useResearchRun.getState().startRun("s1"));
  update("run", { mode: "standard", format: "chat", budget_s: 60, question: "q" });
  update("stage", { stage: "route", label: "Reading the question", elapsed_s: 0 });
  update("route", { queries: ["kerr metric discovery", "kerr 1963"] });
  update("stage", { stage: "search", label: "Searching the web", elapsed_s: 3.2 });
}

describe("the research block", () => {
  const stop = vi.fn();
  const writeNow = vi.fn(() => true);
  const askResearch = vi.fn(async () => true);

  beforeEach(() => {
    stop.mockReset();
    askResearch.mockClear();
    act(() => useResearchRun.setState({ resumable: null }));
    act(() => useResearchRun.getState().startRun(null));
    act(() =>
      useSession.setState({
        busy: true,
        stop,
        writeNowResearch: writeNow,
        askResearch,
        sessionId: "s1",
        mode: "research",
        connected: true,
        transportEnabled: true,
        timeline: [QUESTION],
      }),
    );
  });

  describe("a run that had limited sources (B-183)", () => {
    function finishRun(rests: Partial<ResearchRunView>): void {
      startStandard();
      update("finished", { timings: [], credits: 0, sources: 2, report: false });
      restOn(rests);
      act(() => useSession.setState({ busy: false }));
      render(<ResearchActivity />);
      fireEvent.click(screen.getByRole("button", { name: /Research complete/ }));
    }

    it("never says Web-verified when no web search was set up", () => {
      finishRun({ basis: "externally_verified", limited: true });

      expect(screen.queryByText("Web-verified")).not.toBeInTheDocument();
      expect(screen.getByText("Limited sources")).toHaveClass("limited");
      expect(screen.getByText(/No web search is set up/)).toBeInTheDocument();
    });

    it("does not call a partly checked answer Partly verified either", () => {
      finishRun({ basis: "mixed", limited: true });

      expect(screen.queryByText("Partly verified")).not.toBeInTheDocument();
      expect(screen.getByText("Limited sources")).toBeInTheDocument();
    });

    it("keeps saying Model knowledge, which is the stronger warning", () => {
      finishRun({ basis: "model_knowledge", limited: true });

      expect(screen.getByText("Model knowledge")).toBeInTheDocument();
      expect(screen.queryByText("Limited sources")).not.toBeInTheDocument();
    });

    it("gives the server's reason when a fallback search did run", () => {
      const reason = "No search profile is selected; using the built-in DuckDuckGo fallback.";
      finishRun({
        basis: "externally_verified",
        limited: true,
        warning: reason,
      });

      expect(screen.getByText("Limited sources")).toHaveAttribute("title", reason);
      expect(screen.getByText(reason)).toBeInTheDocument();
      expect(screen.queryByText(/No web search is set up/)).not.toBeInTheDocument();
    });

    it("still says Web-verified when a search profile was used", () => {
      finishRun({ basis: "externally_verified", limited: false });

      expect(screen.getByText("Web-verified")).toBeInTheDocument();
      expect(screen.queryByText("Limited sources")).not.toBeInTheDocument();
    });
  });

  it("shows the run live with its stage and a Stop, and no clock", () => {
    startStandard();
    render(<ResearchActivity />);

    const head = screen.getByRole("button", { name: /Researching · Standard/ });
    expect(head).toHaveAttribute("aria-expanded", "true");
    expect(head).toHaveTextContent("Searching the web");
    expect(head).not.toHaveTextContent(/\d:\d\d/);
    expect(screen.getByText("kerr metric discovery")).toBeInTheDocument();
    const stages = within(screen.getByRole("list", { name: "Stages" })).getAllByRole("listitem");
    expect(stages.map((item) => item.textContent)).toEqual([
      "Reading the question",
      "Searching the web",
    ]);

    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(stop).toHaveBeenCalledOnce();
  });

  it("offers Write now while it searches, once, and not while it writes", () => {
    startStandard();
    render(<ResearchActivity />);
    fireEvent.click(screen.getByRole("button", { name: "Write now" }));
    expect(writeNow).toHaveBeenCalledOnce();
    expect(screen.getByRole("button", { name: "Writing…" })).toBeDisabled();
    update("stage", { stage: "write", label: "Writing the answer", elapsed_s: 20 });
    expect(screen.queryByRole("button", { name: /Write now|Writing…/ })).toBeNull();
    expect(screen.getByRole("button", { name: "Stop" })).toBeVisible();
  });

  it("closes when the answer starts, and Mod+Shift+E's toggle opens it again", () => {
    startStandard();
    render(<ResearchActivity />);
    update("stage", { stage: "write", label: "Writing the answer", elapsed_s: 20 });

    expect(screen.getByRole("button", { name: /Researching/ })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    act(() => useActivityToggle.setState({ generation: 1, open: true }));
    expect(screen.getByRole("button", { name: /Researching/ })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });

  it("sums up a finished run, its sources by tier, its basis and what to research next", () => {
    startStandard();
    update("sources", {
      sources: [
        { url: "https://nasa.gov/k", title: "NASA on Kerr", host: "nasa.gov", tier: "T1" },
        { url: "https://example.com/b", title: "A blog", host: "example.com", tier: "T3" },
        { url: "attachment:f1", title: "notes.txt", host: "", tier: "T1", origin: "user" },
      ],
    });
    update("verification", { cited: 2, matched: 2 });
    update("follow_ups", { questions: ["Is the Kerr metric tested by observations?"] });
    update("finished", {
      timings: [
        { stage: "route", end_s: 2 },
        { stage: "search", end_s: 12, outcome: "deadline" },
        { stage: "deliver", end_s: 47.6 },
      ],
      credits: 3,
      sources: 3,
      report: false,
    });
    restOn({ basis: "externally_verified" });
    act(() => useSession.setState({ busy: false }));
    render(<ResearchActivity />);

    const head = screen.getByRole("button", { name: /Research complete · 3 sources · 2 sites/ });
    fireEvent.click(head);
    expect(screen.getByText("Web-verified")).toBeInTheDocument();
    const kept = within(screen.getByRole("list", { name: "Sources kept" }));
    expect(kept.getByRole("link", { name: /NASA on Kerr.*Primary/ })).toHaveAttribute(
      "href",
      "https://nasa.gov/k",
    );
    expect(kept.getByText("your file")).toBeInTheDocument();
    expect(screen.getByText("stopped early")).toBeInTheDocument();
    expect(screen.getByText(/2 of 2 cited statements match their evidence/)).toBeInTheDocument();
    expect(screen.getByText("3 search credits used")).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: "Is the Kerr metric tested by observations?" }),
    );
    expect(askResearch).toHaveBeenCalledWith("Is the Kerr metric tested by observations?");
  });

  it("lists the user's own sources, and says which could not be read", () => {
    startStandard();
    update("user_sources", {
      sources: [
        { kind: "file", source: "attachment:f1", name: "notes.txt", status: "read", chars: 9 },
        {
          kind: "link",
          source: "https://gone.example",
          name: "https://gone.example",
          status: "failed",
          detail: "the page did not load",
        },
      ],
    });
    render(<ResearchActivity />);

    const mine = within(screen.getByRole("list", { name: "Your sources" }));
    expect(mine.getByText("notes.txt").closest("li")).toHaveTextContent("read");
    expect(mine.getByText("https://gone.example").closest("li")).toHaveTextContent(
      "could not be read — the page did not load",
    );
  });

  it("sits under the question it answers, before the answer", () => {
    startStandard();
    act(() => useSession.setState({ timeline: [QUESTION, ANSWER] }));
    const { container } = render(<Conversation />);

    const rows = [...container.querySelectorAll(".virtual-transcript-row")];
    const texts = rows.map((row) => row.textContent ?? "");
    const question = texts.findIndex((text) => text.includes("When was the Kerr metric found?"));
    const block = texts.findIndex((text) => text.includes("Researching · Standard"));
    const answer = texts.findIndex((text) => text.includes("Roy Kerr found it in 1963"));
    expect(question).toBeGreaterThanOrEqual(0);
    expect(block).toBe(question + 1);
    expect(answer).toBe(block + 1);
  });

  it("stays under its question when research is off and a normal turn follows", () => {
    act(() => useResearchRun.getState().startRun("s1", QUESTION.id));
    update("run", { mode: "standard" });
    update("stage", { stage: "search", label: "Searching the web", elapsed_s: 3 });
    act(() =>
      useSession.setState({
        mode: "work",
        // Stopped, then a normal question, which is being answered now.
        busy: true,
        timeline: [QUESTION, { kind: "user", id: "u2", text: "Now draft the letter" }],
      }),
    );
    const { container } = render(<Conversation />);
    const texts = () =>
      [...container.querySelectorAll(".virtual-transcript-row")].map((row) => row.textContent);

    expect(texts()[1]).toContain("Research stopped · Standard");
    expect(texts()[2]).toContain("Now draft the letter");
    expect(texts().filter((text) => text?.includes("Standard"))).toHaveLength(1);
    // It is not at work: the run that is belongs to the question below.
    expect(screen.queryByRole("button", { name: "Write now" })).toBeNull();

    act(() => useSession.setState({ busy: false }));
    expect(texts()[1]).toContain("Research stopped · Standard");
    // Asked in another version, that question is not the one it answered.
    act(() => useSession.setState({ timeline: [{ kind: "user", id: "u3", text: "Else" }] }));
    expect(screen.queryByText(/Research stopped/)).toBeNull();
  });

  it("stays out of another conversation", () => {
    startStandard();
    act(() => useSession.setState({ sessionId: "s2" }));
    render(<Conversation />);

    expect(screen.queryByText(/Researching · Standard/)).toBeNull();
  });

  it("offers an interrupted run again above the composer", () => {
    act(() => {
      useSession.setState({ busy: false, resumeResearch: vi.fn(() => true) });
      useResearchRun.setState({ resumable: OFFER });
    });
    render(<ResearchResume />);

    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    expect(useSession.getState().resumeResearch).toHaveBeenCalledWith("r1");
  });

  it("makes that offer only while research is on, which it needs", () => {
    act(() => {
      useSession.setState({ busy: false, timeline: [QUESTION] });
      useResearchRun.setState({ resumable: OFFER });
    });
    render(<Conversation />);
    const offer = () => screen.queryByRole("region", { name: "Interrupted research" });
    expect(offer()).toBeInTheDocument();

    act(() => useSession.setState({ mode: "work" }));
    expect(offer()).toBeNull();
    act(() => useSession.setState({ mode: "research" }));
    expect(offer()).toBeInTheDocument();
  });

  it("makes it in its own task alone: nothing else can go on with it", () => {
    act(() => {
      useSession.setState({ busy: false, timeline: [QUESTION] });
      useResearchRun.setState({ resumable: OFFER });
    });
    render(<Conversation />);
    const offer = () => screen.queryByRole("region", { name: "Interrupted research" });
    expect(offer()).toBeInTheDocument();

    // A new task with research on, which hears nothing from the server yet.
    act(() => useSession.setState({ sessionId: null, timeline: [], connected: false }));
    expect(offer()).toBeNull();
    act(() => useSession.setState({ sessionId: "s2", connected: true }));
    expect(offer()).toBeNull();
    act(() => useSession.setState({ sessionId: "s1" }));
    expect(offer()).toBeInTheDocument();
  });

  it("sums up a finished run by what it read, never by its clock", () => {
    expect(
      researchSummary({
        ...useResearchRun.getState().run,
        finished: { timings: [], credits: 0, sources: 0, report: false },
      }),
    ).toBe("Research complete · no sources");
  });
});

describe("the research empty state", () => {
  it("offers to set up web search when there is none", () => {
    const onOpenSettings = vi.fn();
    act(() => {
      useResearchRun.getState().startRun(null);
      useSession.setState({
        timeline: [],
        mode: "research",
        connected: true,
        sessionId: "s1",
        researchWebAvailable: false,
      });
    });
    render(<Conversation onOpenSettings={onOpenSettings} />);

    expect(screen.getByText(/searches the web and answers with citations/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Set up web search" }));
    expect(onOpenSettings).toHaveBeenCalledWith("research");
  });
});
