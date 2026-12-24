import { describe, expect, it } from "vitest";
import type { ThinkingCard, ToolCard } from "../store/session";
import {
  activitySummary,
  liveLabel,
  pageTitle,
  searchHits,
  siteHosts,
  stepTitle,
} from "./activitySummary";

function thought(startedAt: number, endedAt: number): ThinkingCard {
  return {
    kind: "thinking",
    id: `t${startedAt}`,
    text: "x",
    streaming: false,
    tokens: null,
    startedAt,
    endedAt,
  };
}

function call(name: string, args: Record<string, unknown>, result?: string): ToolCard {
  return {
    kind: "tool",
    id: `${name}-${JSON.stringify(args)}`,
    toolCallId: `c-${name}`,
    name,
    args,
    status: result?.startsWith("ERROR:") ? "error" : result === undefined ? "running" : "ok",
    result,
  };
}

// The shape tools/research/scholarly.py ranked_search_lines writes.
const SEARCH_OUTPUT = [
  "1. Schwarzschild metric - Wikipedia\n   https://en.wikipedia.org/wiki/Schwarzschild_metric\n   [reference] The metric…",
  "2. Charged Black Holes: The Reissner-Nordström Geometry\n   https://jila.colorado.edu/~ajsh/bh/rn.html\n   [academic] For a charged…",
].join("\n");

const PAGE_OUTPUT =
  "# Charged Black Holes\nSource: https://jila.colorado.edu/~ajsh/bh/rn.html\n[BEGIN EXTERNAL SOURCE]";

describe("activity wording", () => {
  it("reads search results and page titles from the tools' own output", () => {
    expect(searchHits(SEARCH_OUTPUT)).toEqual([
      {
        title: "Schwarzschild metric - Wikipedia",
        url: "https://en.wikipedia.org/wiki/Schwarzschild_metric",
      },
      {
        title: "Charged Black Holes: The Reissner-Nordström Geometry",
        url: "https://jila.colorado.edu/~ajsh/bh/rn.html",
      },
    ]);
    expect(searchHits("ERROR: search failed: 429")).toEqual([]);
    expect(pageTitle(PAGE_OUTPUT)).toBe("Charged Black Holes");
  });

  it("says what the reply is doing while it works", () => {
    expect(liveLabel(call("web_search", { query: "black hole equations" }))).toBe(
      "Searching “black hole equations”…",
    );
    expect(liveLabel(call("fetch_page", { url: "https://www.jila.colorado.edu/x" }))).toBe(
      "Reading jila.colorado.edu…",
    );
    expect(liveLabel(undefined)).toBe("Thinking…");
  });

  it("sums a finished reply up in one line", () => {
    const steps = [
      thought(1_000, 4_000),
      call("web_search", { query: "black hole equations" }, SEARCH_OUTPUT),
      thought(5_000, 8_400),
      call("fetch_page", { url: "https://jila.colorado.edu/~ajsh/bh/rn.html" }, PAGE_OUTPUT),
      call("fetch_page", { url: "https://www.youtube.com/watch?v=1" }, "Skipped youtube.com: …"),
      call("fetch_page", { url: "https://slow.example/a" }, "ERROR: could not fetch page"),
    ];

    expect(activitySummary(steps)).toBe("Thought for 6s · 1 search · read 1 page · 1 failed");
    expect(siteHosts(steps)).toEqual(["jila.colorado.edu"]);
    expect(stepTitle(steps[3] as ToolCard)).toBe("Charged Black Holes");
  });

  it("names the file that was read, by the argument the tool uses", () => {
    const read = call("read_file", { file_path: "docs/plan.md" }, "text");
    expect(stepTitle(read)).toBe("Read docs/plan.md");
    expect(liveLabel(call("read_file", { file_path: "docs/plan.md" }))).toBe(
      "Reading docs/plan.md…",
    );
    // 2.x transcripts still hold the older argument.
    expect(stepTitle(call("read_file", { path: "a.ts" }, "text"))).toBe("Read a.ts");
  });

  it("calls a search of the files what it is in Work and in Code", () => {
    const steps = [call("grep", { pattern: "invoice" }, "found"), call("list_dir", {}, "a")];
    expect(stepTitle(steps[0])).toBe("Searched files for “invoice”");
    expect(activitySummary(steps)).toBe("2 code searches");
    expect(activitySummary(steps, false)).toBe("2 file searches");
  });

  it("says what the code graph was asked", () => {
    expect(stepTitle(call("graph_query", { action: "callers", name: "parse" }, "x"))).toBe(
      "Checked the code graph: callers “parse”",
    );
    expect(liveLabel(call("graph_query", { action: "overview" }))).toBe(
      "Checking the code graph: overview…",
    );
  });

  it("does not claim a duration it does not know", () => {
    // A reopened conversation keeps the thinking, not its timing.
    expect(activitySummary([thought(0, 0)])).toBe("Thought");
  });

  it("shows the sites a search found when nothing was read yet", () => {
    const steps = [call("web_search", { query: "q" }, SEARCH_OUTPUT)];

    expect(siteHosts(steps)).toEqual(["en.wikipedia.org", "jila.colorado.edu"]);
  });
});
