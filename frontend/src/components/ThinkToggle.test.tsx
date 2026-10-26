import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { AppSettings, ProviderProfile } from "../api/types";
import {
  canSwitchThinking,
  settingsForNewConversation,
  useConversationModel,
} from "../store/conversationModel";
import { useSession } from "../store/session";
import { toast } from "../store/toasts";
import { LocalModelSection } from "./settings/LocalModelSection";
import { ThinkToggle } from "./ThinkToggle";

vi.mock("../api/client", () => ({
  backend: { updateSession: vi.fn(async () => ({})) },
}));
vi.mock("../store/toasts", () => ({ toast: vi.fn() }));

function profile(capabilities: Partial<ProviderProfile["capabilities"]>, kind = "ollama") {
  return {
    id: "p",
    kind,
    model: "m",
    capabilities: { raw: [], ...capabilities },
  } as unknown as ProviderProfile;
}

describe("the Think toggle", () => {
  const resumeSession = vi.fn();

  beforeEach(() => {
    vi.mocked(backend.updateSession).mockClear();
    vi.mocked(toast).mockClear();
    resumeSession.mockReset();
    useConversationModel.setState({
      canThink: true,
      settings: null,
      thinkByDefault: false,
      pendingThinking: null,
    });
    useSession.setState({ sessionId: null, busy: false, resumeSession });
  });

  it("is offered only for a local model that can think and stop thinking", () => {
    expect(canSwitchThinking(profile({ reasoning: true }))).toBe(true);
    expect(canSwitchThinking(profile({ reasoning: false }))).toBe(false);
    expect(canSwitchThinking(profile({ reasoning: true, reasoning_mandatory: true }))).toBe(false);
    expect(
      canSwitchThinking(profile({ reasoning: true, reasoning_efforts: ["low", "high"] })),
    ).toBe(false);
    expect(canSwitchThinking(profile({ reasoning: true }, "openrouter"))).toBe(false);

    useConversationModel.setState({ canThink: false });
    render(<ThinkToggle />);
    expect(screen.queryByRole("button", { name: "Think" })).toBeNull();
  });

  it("starts off, and a new conversation is created with the choice", () => {
    render(<ThinkToggle />);
    const toggle = screen.getByRole("button", { name: "Think" });
    expect(toggle).toHaveAttribute("aria-pressed", "false");

    fireEvent.click(toggle);

    expect(toggle).toHaveAttribute("aria-pressed", "true");
    expect(settingsForNewConversation()).toEqual({ thinking: true });
    expect(backend.updateSession).not.toHaveBeenCalled();
  });

  it("saves an open conversation's choice whole, without reconnecting it (B-121)", async () => {
    useSession.setState({ sessionId: "s1" });
    useConversationModel.setState({ settings: { model: "m", system_prompt: "Be brief." } });
    render(<ThinkToggle />);

    fireEvent.click(screen.getByRole("button", { name: "Think" }));

    // Pressed at once: the next prompt carries it whatever the save does.
    expect(screen.getByRole("button", { name: "Think" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() =>
      expect(backend.updateSession).toHaveBeenCalledWith("s1", {
        settings: { model: "m", system_prompt: "Be brief.", thinking: true },
      }),
    );
    // Reconnecting cleared and replayed the transcript on every click.
    expect(resumeSession).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Think" })).not.toBeDisabled();
  });

  it("puts the choice back when it cannot be saved", async () => {
    vi.mocked(backend.updateSession).mockRejectedValueOnce(new Error("offline"));
    useSession.setState({ sessionId: "s1" });
    useConversationModel.setState({ settings: { thinking: false } });
    render(<ThinkToggle />);

    fireEvent.click(screen.getByRole("button", { name: "Think" }));

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Think" })).toHaveAttribute(
        "aria-pressed",
        "false",
      ),
    );
    expect(useConversationModel.getState().settings).toEqual({ thinking: false });
    expect(toast).toHaveBeenCalledWith(
      expect.objectContaining({ title: "Could not change Think" }),
    );
  });

  it("saves two quick clicks in the order they were made", async () => {
    let finishFirst = () => {};
    vi.mocked(backend.updateSession).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finishFirst = () => resolve({} as Awaited<ReturnType<typeof backend.updateSession>>);
        }),
    );
    useSession.setState({ sessionId: "s1" });
    useConversationModel.setState({ settings: { thinking: false } });
    render(<ThinkToggle />);
    const toggle = screen.getByRole("button", { name: "Think" });

    fireEvent.click(toggle);
    fireEvent.click(toggle);

    // Both saves at once could land the other way round, leaving the opposite
    // of the button for the next time the conversation opens.
    expect(toggle).toHaveAttribute("aria-pressed", "false");
    await waitFor(() => expect(backend.updateSession).toHaveBeenCalledTimes(1));
    finishFirst();
    await waitFor(() => expect(backend.updateSession).toHaveBeenCalledTimes(2));
    expect(vi.mocked(backend.updateSession).mock.calls.map(([, patch]) => patch)).toEqual([
      { settings: { thinking: true } },
      { settings: { thinking: false } },
    ]);
  });

  it("keeps a later choice when an earlier save fails", async () => {
    let failFirst = () => {};
    vi.mocked(backend.updateSession).mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          failFirst = () => reject(new Error("offline"));
        }),
    );
    useSession.setState({ sessionId: "s1" });
    useConversationModel.setState({ settings: { thinking: false } });
    render(<ThinkToggle />);
    const toggle = screen.getByRole("button", { name: "Think" });

    fireEvent.click(toggle);
    fireEvent.click(toggle);
    fireEvent.click(toggle);
    await waitFor(() => expect(backend.updateSession).toHaveBeenCalledTimes(1));
    failFirst();

    await waitFor(() => expect(backend.updateSession).toHaveBeenCalledTimes(3));
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    expect(useConversationModel.getState().settings).toEqual({ thinking: true });
    // The later saves succeeded: nothing is left to report.
    expect(toast).not.toHaveBeenCalled();
  });

  it("follows the user's default when the conversation has no preference", () => {
    useConversationModel.setState({ thinkByDefault: true });
    render(<ThinkToggle />);

    expect(screen.getByRole("button", { name: "Think" })).toHaveAttribute("aria-pressed", "true");
  });

  it("can change while a reply is being written, for the next message", () => {
    // It applies to the next prompt, so nothing is gained by dimming it.
    useSession.setState({ sessionId: "s1", busy: true });
    render(<ThinkToggle />);

    const toggle = screen.getByRole("button", { name: "Think" });
    expect(toggle).not.toBeDisabled();
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-pressed", "true");
  });
});

describe("the local model settings", () => {
  it("edit the draft, one setting at a time", () => {
    const setDraft = vi.fn();
    const draft = {
      local_models: {
        start_ollama: true,
        use_integrated_gpu: true,
        load_on_start: true,
        keep_loaded: "until_close",
        prepare_conversations: true,
        think_by_default: false,
      },
    } as unknown as AppSettings;
    render(<LocalModelSection draft={draft} setDraft={setDraft} />);

    fireEvent.change(screen.getByLabelText("Keep the model loaded"), {
      target: { value: "30m" },
    });
    expect(setDraft).toHaveBeenLastCalledWith(
      expect.objectContaining({
        local_models: expect.objectContaining({ keep_loaded: "30m", start_ollama: true }),
      }),
    );

    fireEvent.click(screen.getByLabelText("Use the integrated GPU when Flow starts Ollama"));
    expect(setDraft).toHaveBeenLastCalledWith(
      expect.objectContaining({
        local_models: expect.objectContaining({ use_integrated_gpu: false }),
      }),
    );
  });
});
