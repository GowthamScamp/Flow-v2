import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  applyResearchUpdate,
  isPageUrl,
  NO_RULES,
  normalizeSite,
  useResearchRun,
  type ResearchRunView,
} from "../../store/researchRun";
import { useConversationModel } from "../../store/conversationModel";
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

  it("sends a style other than the default and only the rules that are set", () => {
    act(() => {
      useResearchRun.getState().setStyle("fact_check");
      useResearchRun.getState().setRules({ ...NO_RULES, exclude: ["x.com"], recency: "month" });
    });
    expect(useResearchRun.getState().options()).toMatchObject({
      style: "fact_check",
      recency: "month",
      exclude_domains: ["x.com"],
    });
    expect(useResearchRun.getState().options()).not.toHaveProperty("only_domains");
    act(() => {
      useResearchRun.getState().setStyle("detailed");
      useResearchRun.getState().setRules(NO_RULES);
    });
    expect(useResearchRun.getState().options()).not.toHaveProperty("style");
  });

  it("remembers the style and the rules for the next run", () => {
    act(() => {
      useResearchRun.getState().setStyle("brief");
      useResearchRun.getState().setRules({ ...NO_RULES, prefer: ["who.int"] });
    });
    const stored = JSON.parse(window.localStorage.getItem("flow.research.options") ?? "{}");
    expect(stored).toMatchObject({ style: "brief", rules: { prefer: ["who.int"] } });
    act(() => {
      useResearchRun.getState().setStyle("detailed");
      useResearchRun.getState().setRules(NO_RULES);
    });
  });

  it("reads the user's sources, the plan's pages and follow-ups", () => {
    let run: ResearchRunView = useResearchRun.getState().run;
    run = applyResearchUpdate(run, "plan", {
      ...plan,
      awaiting_confirmation: true,
      source_urls: ["https://example.org/a"],
      style: "brief",
      source_rules: "Use only these sites: who.int.",
    });
    run = applyResearchUpdate(run, "user_sources", {
      sources: [
        { kind: "file", source: "attachment:f1", name: "notes.txt", status: "read", chars: 90 },
        { kind: "link", source: "https://x.example", name: "x", status: "failed", detail: "404" },
        { kind: "file", source: "attachment:f2", status: "bogus" },
      ],
    });
    run = applyResearchUpdate(run, "follow_ups", { questions: ["a?", "b?", "c?", "d?"] });
    expect(run.plan).toMatchObject({
      sourceUrls: ["https://example.org/a"],
      style: "brief",
      rules: "Use only these sites: who.int.",
    });
    expect(run.userSources).toEqual([
      {
        kind: "file",
        source: "attachment:f1",
        name: "notes.txt",
        status: "read",
        detail: null,
        chars: 90,
      },
      {
        kind: "link",
        source: "https://x.example",
        name: "x",
        status: "failed",
        detail: "404",
        chars: null,
      },
    ]);
    expect(run.followUps).toEqual(["a?", "b?", "c?"]);
  });

  it.each([
    ["https://www.Example.com/docs?x=1", "example.com"],
    ["*.gov.uk", "gov.uk"],
    ["docs.python.org/3/", "docs.python.org"],
    ["intranet", null],
    ["exa mple.com", null],
    ["-bad.com", null],
  ])("normalises the site %s as the server does", (value, expected) => {
    expect(normalizeSite(value)).toBe(expected);
  });

  it("accepts only web addresses as pages to read", () => {
    expect(isPageUrl("https://example.org/report.pdf")).toBe(true);
    expect(isPageUrl("ftp://example.org/file")).toBe(false);
    expect(isPageUrl("example.org")).toBe(false);
    expect(isPageUrl("https://")).toBe(false);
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
      [],
    );
  });

  it("lets the plan review change the pages to read first", () => {
    render(<ResearchRunDock />);
    feed([
      ["stage", { stage: "plan", status: "started" }],
      [
        "user_sources",
        {
          sources: [{ kind: "file", source: "attachment:f1", name: "notes.txt", status: "read" }],
        },
      ],
      [
        "plan",
        {
          ...plan,
          awaiting_confirmation: true,
          source_urls: ["https://example.org/a"],
          source_rules: "Never use: x.com.",
        },
      ],
    ]);

    const files = screen.getByRole("list", { name: "Your files" });
    expect(within(files).getByText("notes.txt")).toBeInTheDocument();
    expect(screen.getByText("Never use: x.com.")).toBeInTheDocument();
    const field = screen.getByLabelText("Add a page to read first");
    fireEvent.change(field, { target: { value: "not a url" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/starts with http/);
    fireEvent.change(field, { target: { value: "https://example.org/b" } });
    fireEvent.keyDown(field, { key: "Enter" });
    fireEvent.click(screen.getByRole("button", { name: "Remove page 1" }));
    fireEvent.click(screen.getByRole("button", { name: /Start research/ }));

    expect(useSession.getState().confirmResearchPlan).toHaveBeenCalledWith(
      "Find the release date.",
      ["When was Rust 1.0 released?", "Who announced it?"],
      ["https://example.org/b"],
    );
  });

  it("says which of the user's sources could not be read", () => {
    render(<ResearchRunDock />);
    feed([
      ["stage", { stage: "research", status: "started" }],
      ["plan", { ...plan, awaiting_confirmation: false }],
      [
        "user_sources",
        {
          sources: [
            { kind: "file", source: "attachment:f1", name: "notes.txt", status: "read" },
            {
              kind: "file",
              source: "attachment:f2",
              name: "scan.pdf",
              status: "skipped",
              detail: "a PDF with no extractable text (it may be scanned)",
            },
          ],
        },
      ],
    ]);

    const list = screen.getByRole("list", { name: "Your sources" });
    expect(within(list).getByText("notes.txt")).toBeInTheDocument();
    expect(within(list).getByText(/not read — a PDF with no extractable text/)).toBeInTheDocument();
  });

  it("shows a user's file among the sources read without a site icon", () => {
    useSession.setState({
      liveSources: [
        { sourceId: "s1", ordinal: 1, title: "notes.txt", url: "attachment:f1", toolCallId: null },
      ],
    });
    render(<ResearchRunDock />);
    feed([["stage", { stage: "research", status: "started" }]]);
    const item = within(screen.getByRole("list", { name: "Sources read" })).getByText("notes.txt");
    expect(item.closest("li")).toHaveAttribute("title", "Your file");
  });

  it("offers follow-up research once the report is in", () => {
    render(<ResearchRunDock />);
    feed([
      ["stage", { stage: "deliver", status: "started" }],
      ["follow_ups", { questions: ["Which companies adopted Rust first?"] }],
    ]);
    // Not while the run is still going.
    expect(screen.queryByRole("list", { name: "Suggested follow-up research" })).toBeNull();

    act(() => useSession.setState({ busy: false }));
    fireEvent.click(screen.getByRole("button", { name: "Which companies adopted Rust first?" }));
    expect(useSession.getState().sendPrompt).toHaveBeenCalledWith(
      "Which companies adopted Rust first?",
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

  it("offers the options as pills, each describing what it means", () => {
    // In the composer's toolbar: what a choice means is its description, so a
    // pill stays one pill wide at every window size.
    useResearchRun.getState().setPreset("standard");
    useResearchRun.getState().setStyle("detailed");
    render(<ResearchOptions />);
    const group = screen.getByRole("group", { name: "Research options" });

    expect(group).toContainElement(screen.getByLabelText("Depth"));
    expect(group).toContainElement(screen.getByLabelText("Report"));
    expect(group).toContainElement(screen.getByText("Sources"));
    expect(group).toContainElement(screen.getByText("Budgets"));
    expect(screen.getByLabelText("Depth")).toHaveAccessibleDescription(
      "plan to review, one reflect round",
    );
    expect(screen.getByLabelText("Report")).toHaveAccessibleDescription(
      "findings, an evidence table, limits",
    );
  });

  it("closes an open panel on a click elsewhere or Escape", () => {
    render(<ResearchOptions />);
    const sources = screen.getByText("Sources").closest("details")!;

    sources.open = true;
    fireEvent(sources, new Event("toggle"));
    fireEvent.pointerDown(document.body);
    expect(sources.open).toBe(false);

    sources.open = true;
    fireEvent(sources, new Event("toggle"));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(sources.open).toBe(false);
  });

  it("asks no spending cap of a local model", () => {
    useConversationModel.setState({ local: true });
    render(<ResearchOptions />);

    expect(screen.queryByLabelText("Max cost (US$)")).toBeNull();
    expect(screen.getByLabelText("Max minutes")).toBeInTheDocument();
    useConversationModel.setState({ local: false });
  });

  it("chooses a report style, with a hint for each", () => {
    render(<ResearchOptions />);
    fireEvent.change(screen.getByLabelText("Report"), { target: { value: "comparison" } });
    expect(useResearchRun.getState().style).toBe("comparison");
    expect(screen.getByText("options side by side, per criterion")).toBeInTheDocument();
    act(() => useResearchRun.getState().setStyle("detailed"));
  });

  it("adds sites as chips, refuses what is not a site, and keeps the lists apart", () => {
    render(<ResearchOptions />);
    const only = screen.getByLabelText("Add a site to Only these sites");
    fireEvent.change(only, { target: { value: "https://www.WHO.int/news, nature.com" } });
    fireEvent.keyDown(only, { key: "Enter" });
    expect(useResearchRun.getState().rules.only).toEqual(["who.int", "nature.com"]);
    expect(screen.getByText("2 sites")).toBeInTheDocument();

    fireEvent.change(only, { target: { value: "intranet" } });
    fireEvent.keyDown(only, { key: "Enter" });
    expect(screen.getByRole("alert")).toHaveTextContent("“intranet” is not a site name");
    expect(only).toHaveAttribute("aria-invalid", "true");

    // A site never to be used leaves the other lists.
    const never = screen.getByLabelText("Add a site to Never use");
    fireEvent.change(never, { target: { value: "nature.com" } });
    fireEvent.keyDown(never, { key: "Enter" });
    expect(useResearchRun.getState().rules).toMatchObject({
      only: ["who.int"],
      exclude: ["nature.com"],
    });
    fireEvent.change(only, { target: { value: "nature.com" } });
    fireEvent.keyDown(only, { key: "Enter" });
    expect(screen.getByRole("alert")).toHaveTextContent("nature.com is under Never use");

    fireEvent.click(screen.getByRole("button", { name: "Remove who.int from Only these sites" }));
    expect(useResearchRun.getState().rules.only).toEqual([]);
    fireEvent.change(screen.getByLabelText("Published"), { target: { value: "year" } });
    expect(useResearchRun.getState().rules.recency).toBe("year");

    fireEvent.click(screen.getByRole("button", { name: "Clear source rules" }));
    expect(useResearchRun.getState().rules).toEqual(NO_RULES);
  });
});
