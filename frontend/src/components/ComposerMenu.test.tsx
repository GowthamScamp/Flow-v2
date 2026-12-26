import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { Bootstrap } from "../api/types";
import { useApp } from "../store/app";
import { useConversationModel } from "../store/conversationModel";
import { useResearchRun } from "../store/researchRun";
import { useSession } from "../store/session";
import { ComposerMenu } from "./ComposerMenu";

function withSettings(web_search: "off" | "ask" | "auto") {
  const settings = {
    research: { web_search, selected_search_profile_id: null, default_preset: "standard" },
  } as unknown as Bootstrap["settings"];
  useApp.setState({
    bootstrap: { settings } as Bootstrap,
    refresh: vi.fn().mockResolvedValue(undefined),
  });
  return settings;
}

function open() {
  fireEvent.click(screen.getByRole("button", { name: "Add files and options" }));
  return screen.getByRole("dialog", { name: "Add files and options" });
}

describe("the composer's ＋", () => {
  beforeEach(() => {
    useSession.setState({
      mode: "work",
      sessionId: null,
      timeline: [],
      busy: false,
      submitting: false,
    });
    useConversationModel.setState({ canThink: false, settings: null, pendingThinking: null });
    withSettings("ask");
  });

  afterEach(() => {
    useApp.setState({ bootstrap: null });
    vi.restoreAllMocks();
  });

  it("attaches files, and closes as the file picker opens", () => {
    const onAttach = vi.fn();
    render(<ComposerMenu onAttach={onAttach} />);
    fireEvent.click(within(open()).getByRole("button", { name: /Attach files/ }));

    expect(onAttach).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("shows each setting with its choices and what the current one does", () => {
    render(<ComposerMenu onAttach={vi.fn()} />);
    const panel = open();

    const research = within(panel).getByRole("group", { name: "Research" });
    expect(
      within(research)
        .getAllByRole("button")
        .map((button) => button.textContent),
    ).toEqual(["Off", "Standard", "Deep"]);
    expect(within(research).getByRole("button", { name: "Off" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    const web = within(panel).getByRole("group", { name: "Web search" });
    expect(within(web).getByRole("button", { name: "Ask" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(within(web).getByText("Asks before each search or page it reads.")).toBeVisible();
    // A model that cannot think gets no switch; Format belongs to research tasks.
    expect(within(panel).queryByRole("switch", { name: "Thinking" })).toBeNull();
    expect(within(panel).queryByRole("group", { name: "Format" })).toBeNull();
  });

  it("saves a web search choice for every task", async () => {
    const settings = withSettings("ask");
    vi.spyOn(backend, "settings").mockResolvedValue(settings);
    const save = vi.spyOn(backend, "saveSettings").mockResolvedValue(settings);
    render(<ComposerMenu onAttach={vi.fn()} />);
    const web = within(open()).getByRole("group", { name: "Web search" });
    fireEvent.click(within(web).getByRole("button", { name: "Off" }));

    await waitFor(() =>
      expect(save).toHaveBeenCalledWith(
        expect.objectContaining({ research: expect.objectContaining({ web_search: "off" }) }),
      ),
    );
  });

  it("turns research on where it is, closes, and gives ＋ the focus back", async () => {
    render(<ComposerMenu onAttach={vi.fn()} />);
    const research = within(open()).getByRole("group", { name: "Research" });
    fireEvent.click(within(research).getByRole("button", { name: "Deep" }));

    expect(useSession.getState().mode).toBe("research");
    expect(useResearchRun.getState().mode).toBe("deep");
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Add files and options" })).toHaveFocus(),
    );
  });

  it("says to stop the run first, and still offers how deep the next one goes", () => {
    useSession.setState({ sessionId: "s1", busy: true });
    render(<ComposerMenu onAttach={vi.fn()} />);
    const research = within(open()).getByRole("group", { name: "Research" });
    const choice = (name: string) => within(research).getByRole("button", { name });
    expect(choice("Off")).toBeEnabled();
    expect(choice("Standard")).toBeDisabled();
    expect(choice("Deep")).toBeDisabled();
    expect(research).toHaveAccessibleDescription("Stop the current run first to turn research on.");

    act(() => useSession.setState({ mode: "research" }));
    expect(choice("Off")).toBeDisabled();
    expect(choice("Standard")).toBeEnabled();
    expect(choice("Deep")).toBeEnabled();
    expect(research).toHaveAccessibleDescription(
      "Stop the current run first to turn research off.",
    );

    act(() => useSession.setState({ busy: false }));
    expect(choice("Off")).toBeEnabled();
    expect(research).not.toHaveAccessibleDescription();
  });

  it("offers the research format on a research task", () => {
    useSession.setState({ mode: "research" });
    render(<ComposerMenu onAttach={vi.fn()} />);
    const format = within(open()).getByRole("group", { name: "Format" });

    expect(
      within(format)
        .getAllByRole("button")
        .map((button) => button.textContent),
    ).toEqual(["Answer", "Report"]);
  });

  it("switches thinking for a model that can think, before the task exists", () => {
    useConversationModel.setState({ canThink: true, settings: null, pendingThinking: null });
    render(<ComposerMenu onAttach={vi.fn()} />);
    const toggle = within(open()).getByRole("switch", { name: "Thinking" });
    expect(toggle).toHaveAttribute("aria-checked", "false");

    fireEvent.click(toggle);

    expect(useConversationModel.getState().pendingThinking).toBe(true);
    expect(toggle).toHaveAttribute("aria-checked", "true");
  });
});
