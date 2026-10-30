import { beforeEach, describe, expect, it } from "vitest";
import {
  applyResearchUpdate,
  effectiveChoice,
  useResearchRun,
  type ResearchRunView,
} from "./researchRun";

function fresh(): ResearchRunView {
  useResearchRun.getState().startRun("s1");
  return useResearchRun.getState().run;
}

describe("the research run store", () => {
  beforeEach(() => {
    window.localStorage.clear();
    useResearchRun.setState({ mode: null, format: null });
  });

  it("follows the engine's events: run, stages, sources, check and finish", () => {
    let run = fresh();
    run = applyResearchUpdate(run, "run", { mode: "standard", format: "chat", budget_s: 60 });
    run = applyResearchUpdate(run, "stage", {
      stage: "route",
      label: "Reading the question",
      status: "started",
      elapsed_s: 0,
    });
    run = applyResearchUpdate(run, "stage", { stage: "search", label: "Searching", elapsed_s: 4 });
    run = applyResearchUpdate(run, "route", { queries: ["kerr metric", "kerr 1963"] });
    run = applyResearchUpdate(run, "sources", {
      sources: [{ url: "https://nasa.gov/k", title: "NASA", host: "nasa.gov", tier: "T1" }],
    });
    run = applyResearchUpdate(run, "verification", { cited: 3, matched: 2, unmatched_numbers: 1 });
    run = applyResearchUpdate(run, "search_error", { error: "Tavily credits are used up." });
    run = applyResearchUpdate(run, "search_error", { error: "Tavily credits are used up." });
    run = applyResearchUpdate(run, "finished", {
      timings: [{ stage: "route", end_s: 2.1, outcome: "deadline" }],
      credits: 3,
      sources: 1,
      report: false,
    });

    expect(run.sessionId).toBe("s1");
    expect(run.mode).toBe("standard");
    expect(run.budgetS).toBe(60);
    expect(run.startedAt).not.toBeNull();
    expect(run.stages.map((item) => item.stage)).toEqual(["route", "search"]);
    expect(run.queries).toEqual(["kerr metric", "kerr 1963"]);
    expect(run.sources[0]).toMatchObject({ host: "nasa.gov", tier: "T1", origin: "web" });
    expect(run.verification).toEqual({ cited: 3, matched: 2, unmatchedNumbers: 1, unconfirmed: 0 });
    expect(run.searchErrors).toEqual(["Tavily credits are used up."]);
    expect(run.finished).toEqual({
      timings: [{ stage: "route", endS: 2.1, outcome: "deadline" }],
      credits: 3,
      sources: 1,
      report: false,
    });
  });

  it("keeps only well-formed user sources and three follow-ups", () => {
    let run = fresh();
    run = applyResearchUpdate(run, "user_sources", {
      sources: [
        { kind: "file", source: "attachment:f1", name: "notes.txt", status: "read", chars: 10 },
        { kind: "link", source: "x", status: "bogus" },
        "junk",
      ],
    });
    run = applyResearchUpdate(run, "follow_ups", { questions: ["a", "b", "c", "d"] });

    expect(run.userSources).toEqual([
      {
        kind: "file",
        source: "attachment:f1",
        name: "notes.txt",
        status: "read",
        detail: null,
        chars: 10,
      },
    ]);
    expect(run.followUps).toEqual(["a", "b", "c"]);
  });

  it("writes in the mode's own format unless another is picked", () => {
    expect(effectiveChoice({ mode: null, format: null }, "standard")).toEqual({
      mode: "standard",
      format: "chat",
    });
    expect(effectiveChoice({ mode: "deep", format: null }, "standard")).toEqual({
      mode: "deep",
      format: "detailed",
    });

    const store = useResearchRun.getState();
    store.setMode("deep");
    expect(useResearchRun.getState().options()).toEqual({ preset: "deep", style: "detailed" });
    store.setFormat("comparison");
    store.setMode("standard");
    expect(useResearchRun.getState().options()).toEqual({
      preset: "standard",
      style: "comparison",
    });
    // Picking the mode's own format again follows the mode from then on.
    store.setFormat("chat");
    expect(useResearchRun.getState().format).toBeNull();
    store.setMode("deep");
    expect(useResearchRun.getState().options().style).toBe("detailed");
    expect(JSON.parse(window.localStorage.getItem("flow.research.options") ?? "{}")).toEqual({
      mode: "deep",
      format: null,
    });
  });

  it("follows the default mode from Settings again when it changes", () => {
    useResearchRun.getState().setMode("deep");
    useResearchRun.getState().followDefaults();
    expect(useResearchRun.getState().mode).toBeNull();
    expect(useResearchRun.getState().options().preset).toBe("standard");
  });
});
