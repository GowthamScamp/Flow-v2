import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useActivityToggle } from "../store/activity";
import { useSession, type TimelineItem } from "../store/session";
import { ActivityBlock } from "./ActivityBlock";

vi.mock("../api/client", () => ({
  backend: { favicon: vi.fn(async () => null) },
}));

const SEARCH_OUTPUT =
  "1. Schwarzschild metric - Wikipedia\n   https://en.wikipedia.org/wiki/Schwarzschild_metric\n   [reference] …";

function liveTimeline(): TimelineItem[] {
  return [
    { kind: "user", id: "u1", text: "Explain black holes" },
    {
      kind: "thinking",
      id: "t1",
      text: "I should look up the metrics.",
      streaming: false,
      tokens: null,
      startedAt: 1_000,
      endedAt: 4_000,
    },
    {
      kind: "tool",
      id: "s1",
      toolCallId: "c1",
      name: "web_search",
      args: { query: "black hole equations" },
      status: "running",
    },
  ];
}

function finish(timeline: TimelineItem[]): TimelineItem[] {
  return [
    ...timeline.map((item) =>
      item.kind === "tool" ? { ...item, status: "ok" as const, result: SEARCH_OUTPUT } : item,
    ),
    { kind: "assistant", id: "a1", text: "A black hole…", streaming: true },
  ];
}

describe("ActivityBlock", () => {
  beforeEach(() => {
    useActivityToggle.setState({ generation: 0, open: true });
    useSession.setState({
      timeline: liveTimeline(),
      busy: true,
      liveSources: [],
      liveDocuments: [],
    });
  });

  it("is one open block while the reply searches, saying what it is doing", () => {
    render(<ActivityBlock firstId="t1" />);

    const head = screen.getByRole("button", { name: /searching “black hole equations”/i });
    expect(head).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("I should look up the metrics.")).toBeInTheDocument();
  });

  it("collapses to a one-line summary when the answer starts", () => {
    render(<ActivityBlock firstId="t1" />);

    act(() => useSession.setState({ timeline: finish(liveTimeline()) }));

    const head = screen.getByRole("button", { name: /thought for 3s · 1 search/i });
    expect(head).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("I should look up the metrics.")).toBeNull();
  });

  it("opens again on a click, listing the results found as links", () => {
    useSession.setState({ timeline: finish(liveTimeline()), busy: false });
    render(<ActivityBlock firstId="t1" />);

    fireEvent.click(screen.getByRole("button", { name: /thought for 3s/i }));

    const link = screen.getByRole("link", { name: /schwarzschild metric - wikipedia/i });
    expect(link).toHaveAttribute("href", "https://en.wikipedia.org/wiki/Schwarzschild_metric");
    expect(screen.getByText("1 result")).toBeInTheDocument();
  });

  it("follows the shortcut that collapses or expands every block", () => {
    render(<ActivityBlock firstId="t1" />);
    const head = screen.getByRole("button", { name: /searching/i });
    expect(head).toHaveAttribute("aria-expanded", "true");

    act(() => useActivityToggle.getState().toggleAll());
    expect(head).toHaveAttribute("aria-expanded", "false");

    act(() => useActivityToggle.getState().toggleAll());
    expect(head).toHaveAttribute("aria-expanded", "true");
  });

  it("never turns an address a model made up into a script link", () => {
    useSession.setState({
      busy: false,
      timeline: [
        {
          kind: "tool",
          id: "f1",
          toolCallId: "c2",
          name: "fetch_page",
          args: { url: "javascript:alert(1)" },
          status: "error",
          result: "ERROR: only http and https pages can be read",
        },
      ],
    });
    render(<ActivityBlock firstId="f1" />);
    fireEvent.click(screen.getByRole("button", { name: /failed/i }));

    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText("only http and https pages can be read")).toBeInTheDocument();
  });
});
