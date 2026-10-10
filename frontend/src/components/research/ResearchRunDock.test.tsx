import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { applyResearchUpdate, useResearchRun, type ResearchRunView } from "../../store/researchRun";
import { useSession } from "../../store/session";
import { ResearchOptions } from "./ResearchOptions";
import { ResearchRunDock } from "./ResearchRunDock";

vi.mock("../../api/client", () => ({
  backend: { favicon: vi.fn().mockResolvedValue(null) },
}));

function feed(updates: [string, Record<string, unknown>][]) {
  act(() => {
    for (const [kind, data] of updates) useResearchRun.getState().apply(kind, data);
  });
}

const plan = {
  brief: "Find the release date.",
  sub_questions: [
    {
      id: 1,
      text: "When was Rust 1.0 released?",
      status: "pending",
      notes: 0,
      round: 0,
      summary: "",
    },
    { id: 2, text: "Who announced it?", status: "pending", notes: 0, round: 0, summary: "" },
  ],
};

describe("research run store", () => {
  it("folds worker updates into the plan and tracks progress", () => {
    let run: ResearchRunView = useResearchRun.getState().run;
    run = applyResearchUpdate(run, "stage", { stage: "research", status: "started" });
    run = applyResearchUpdate(run, "plan", { ...plan, awaiting_confirmation: false });
    run = applyResearchUpdate(run, "worker", {
      ...plan.sub_questions[0],
      status: "done",
      notes: 3,
    });
    run = applyResearchUpdate(run, "progress", {
      sources: 4,
      notes: 3,
      cost_usd: 0.02,
      elapsed_s: 30,
      max_sources: 8,
      max_cost_usd: 0.1,
      max_minutes: 4,
    });
    expect(run.stage).toBe("research");
    expect(run.plan?.subQuestions[0]).toMatchObject({ status: "done", notes: 3 });
    expect(run.progress).toMatchObject({ sources: 4, costUsd: 0.02, maxSources: 8 });
    expect(applyResearchUpdate(run, "unknown-kind", {})).toBe(run);
  });

  it("sends the chosen preset and only the budgets that were set", () => {
    act(() => {
      useResearchRun.getState().setPreset("deep");
      useResearchRun.getState().setBudgets({ maxSources: 10 });
    });
    expect(useResearchRun.getState().options()).toEqual({ preset: "deep", max_sources: 10 });
  });
});

describe("ResearchRunDock", () => {
  beforeEach(() => {
    useResearchRun.getState().startRun();
    useResearchRun.getState().setResumable(null);
    useSession.setState({
      busy: true,
      liveSources: [],
      researchLimited: false,
      confirmResearchPlan: vi.fn().mockReturnValue(true),
      resumeResearch: vi.fn().mockReturnValue(true),
      sendPrompt: vi.fn().mockResolvedValue(true),
    });
  });

  it("shows nothing before a run starts", () => {
    const { container } = render(<ResearchRunDock />);
    expect(container).toBeEmptyDOMElement();
  });

  it("lets the plan be edited before it starts", () => {
    render(<ResearchRunDock />);
    feed([
      ["stage", { stage: "plan", status: "started" }],
      ["plan", { ...plan, awaiting_confirmation: true }],
    ]);

    expect(screen.getByText("Plan ready — review and start")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Sub-question 1"), {
      target: { value: "Rust 1.0 release date (official blog)" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Remove sub-question 2" }));
    fireEvent.click(screen.getByRole("button", { name: /Add a sub-question/ }));
    fireEvent.change(screen.getByLabelText("Sub-question 2"), {
      target: { value: "Release notes" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Start research/ }));

    expect(useSession.getState().confirmResearchPlan).toHaveBeenCalledWith(
      "Find the release date.",
      ["Rust 1.0 release date (official blog)", "Release notes"],
    );
  });

  it("shows workers, budget meters, sources, steering and verification", () => {
    useSession.setState({
      liveSources: [
        {
          sourceId: "s1",
          ordinal: 1,
          title: "Rust blog",
          url: "https://blog.rust-lang.org/x",
          toolCallId: null,
        },
      ],
      researchLimited: true,
    });
    render(<ResearchRunDock />);
    feed([
      ["stage", { stage: "research", status: "started" }],
      ["plan", { ...plan, awaiting_confirmation: false }],
      ["worker", { ...plan.sub_questions[0], status: "running" }],
      [
        "progress",
        {
          sources: 2,
          notes: 1,
          cost_usd: 0.01,
          elapsed_s: 60,
          max_sources: 8,
          max_cost_usd: 0.1,
          max_minutes: 4,
        },
      ],
      ["steer", { text: "prefer official sources" }],
      [
        "reflection",
        { saturated: true, gaps: [], contradictions: [{ summary: "Dates differ by a day" }] },
      ],
    ]);

    expect(screen.getByText("Researching")).toBeInTheDocument();
    expect(screen.getByText("Limited sources")).toBeInTheDocument();
    expect(screen.getByLabelText("running")).toBeInTheDocument();
    expect(screen.getByLabelText("Sources: 2 of 8")).toBeInTheDocument();
    expect(
      within(screen.getByRole("list", { name: "Sources read" })).getByText("Rust blog"),
    ).toBeInTheDocument();
    expect(screen.getByText("prefer official sources")).toBeInTheDocument();
    expect(screen.getByText("Dates differ by a day")).toBeInTheDocument();

    act(() => useSession.setState({ busy: false }));
    feed([["verification", { checked: 4, supported: 3, partial: 0, unsupported: 1 }]]);
    expect(screen.getByText("Report delivered")).toBeInTheDocument();
    expect(
      screen.getByText(/3 of 4 cited claims supported by their sources · 1 marked unverified/),
    ).toBeInTheDocument();
  });

  it("offers to resume an interrupted run", () => {
    useSession.setState({ busy: false });
    act(() =>
      useResearchRun.getState().setResumable({
        run_id: "run-9",
        stage: "research",
        question: "Rust history",
        updated_at: 1,
      }),
    );
    render(<ResearchRunDock />);

    expect(screen.getByText(/Research on “Rust history” was interrupted/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Resume/ }));
    expect(useSession.getState().resumeResearch).toHaveBeenCalledWith("run-9");
  });

  it("can skip clarifying questions", () => {
    useSession.setState({ busy: false });
    render(<ResearchRunDock />);
    feed([
      ["stage", { stage: "clarify", status: "started" }],
      ["clarify", { questions: ["Which region?"] }],
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Skip and start" }));
    expect(useSession.getState().sendPrompt).toHaveBeenCalledWith("skip");
  });
});

describe("ResearchOptions", () => {
  it("picks a depth and lowers budgets", () => {
    render(<ResearchOptions />);
    fireEvent.change(screen.getByLabelText("Depth"), { target: { value: "quick" } });
    fireEvent.change(screen.getByLabelText("Max cost (US$)"), { target: { value: "0.05" } });
    expect(useResearchRun.getState().preset).toBe("quick");
    expect(useResearchRun.getState().options()).toMatchObject({
      preset: "quick",
      max_cost_usd: 0.05,
    });
  });
});
