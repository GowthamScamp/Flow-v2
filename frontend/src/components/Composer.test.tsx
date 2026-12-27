import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import { composeDraft, useComposer } from "../store/composer";
import { useFollowups } from "../store/followups";
import { useSession } from "../store/session";
import { onNewItemRequest } from "../lib/modeMemory";
import { Composer } from "./Composer";

vi.mock("../api/client", () => ({
  backend: {
    workspaceTree: vi.fn(),
    workspaceCommands: vi.fn(async () => ({ commands: [] })),
    codeGraphSearch: vi.fn(),
    addDocument: vi.fn(),
    uploadAttachment: vi.fn(),
    deleteAttachment: vi.fn(),
  },
  authToken: vi.fn(async () => null),
}));

describe("Composer", () => {
  const sendPrompt = vi.fn();

  beforeEach(() => {
    sendPrompt.mockReset();
    sendPrompt.mockReturnValue(true);
    useSession.setState({
      connected: true,
      busy: false,
      stopping: false,
      sendPrompt,
    });
  });

  describe("while a coding run works", () => {
    const steerAgent = vi.fn();

    beforeEach(() => {
      steerAgent.mockReset().mockReturnValue(true);
      useSession.setState({ busy: true, mode: "coding", steerAgent });
    });

    it("sends what is typed to the agent, and keeps Stop in reach", () => {
      render(<Composer />);
      fireEvent.change(screen.getByRole("textbox"), { target: { value: "use the other file" } });

      fireEvent.click(screen.getByRole("button", { name: "Send to the agent" }));

      expect(steerAgent).toHaveBeenCalledWith("use the other file");
      expect(sendPrompt).not.toHaveBeenCalled();
      expect(screen.getByRole("textbox")).toHaveValue("");
      expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
    });

    it("keeps the text when it came too late", () => {
      steerAgent.mockReturnValue(false);
      render(<Composer />);
      fireEvent.change(screen.getByRole("textbox"), { target: { value: "hold on" } });

      fireEvent.click(screen.getByRole("button", { name: "Send to the agent" }));

      expect(screen.getByRole("textbox")).toHaveValue("hold on");
    });
  });

  describe("while a Work task runs (3.0)", () => {
    const steerAgent = vi.fn();

    beforeEach(() => {
      localStorage.clear();
      useFollowups.setState({ queues: {}, paused: {} });
      steerAgent.mockReset().mockReturnValue(true);
      useSession.setState({ busy: true, mode: "work", sessionId: "chat-1", steerAgent });
    });

    it("sends Enter to the agent at its next step", () => {
      render(<Composer />);
      const input = screen.getByRole("textbox", { name: "Message" });
      fireEvent.change(input, { target: { value: "use metric units" } });

      fireEvent.keyDown(input, { key: "Enter" });

      expect(steerAgent).toHaveBeenCalledWith("use metric units");
      expect(sendPrompt).not.toHaveBeenCalled();
      expect(input).toHaveValue("");
    });

    it("queues Alt+Enter to run next, and shows the queue", () => {
      render(<Composer />);
      const input = screen.getByRole("textbox", { name: "Message" });
      fireEvent.change(input, { target: { value: "then email it to Sam" } });

      fireEvent.keyDown(input, { key: "Enter", altKey: true });

      expect(steerAgent).not.toHaveBeenCalled();
      expect(input).toHaveValue("");
      const queue = screen.getByRole("region", { name: "Queued messages" });
      expect(queue).toHaveTextContent("then email it to Sam");
      expect(queue).toHaveTextContent(/runs after this task/);
    });

    it("moves a queued message back into the box to edit it", () => {
      useFollowups.getState().enqueue("chat-1", "then email it");
      render(<Composer />);

      fireEvent.click(screen.getByRole("button", { name: "Edit queued message: then email it" }));

      expect(screen.getByRole("textbox", { name: "Message" })).toHaveValue("then email it");
      expect(screen.queryByRole("region", { name: "Queued messages" })).not.toBeInTheDocument();
    });

    it("offers Send next once a stopped run paused the queue", () => {
      const sendNextQueued = vi.fn(async () => true);
      useSession.setState({ busy: false, sendNextQueued });
      useFollowups.getState().enqueue("chat-1", "then email it");
      useFollowups.getState().setPaused("chat-1", true);
      render(<Composer />);

      const queue = screen.getByRole("region", { name: "Queued messages" });
      expect(queue).toHaveTextContent("Queued: waiting for you");
      // A reload pauses it too, after a run that finished perfectly well.
      expect(queue).not.toHaveTextContent("did not finish");
      fireEvent.click(screen.getByRole("button", { name: "Send next" }));

      expect(sendNextQueued).toHaveBeenCalled();
    });

    it("offers Send next when nothing is left to start the queue", () => {
      // Reloaded, or the run ended while another task was open: the messages
      // read "Queued" for good, with no way to send them.
      useSession.setState({ busy: false });
      useFollowups.getState().enqueue("chat-1", "then email it");
      render(<Composer />);

      const queue = screen.getByRole("region", { name: "Queued messages" });
      expect(queue).toHaveTextContent("Queued: waiting for you");
      expect(screen.getByRole("button", { name: "Send next" })).toBeEnabled();
    });

    it("says what Alt+Enter does while the agent works", () => {
      render(<Composer />);
      expect(screen.getByRole("textbox", { name: "Message" })).toHaveAccessibleDescription(
        /finishes what it is writing.*Alt\+Enter queues it to run after the whole task/,
      );
    });
  });

  describe("slash commands in a coding conversation", () => {
    const compactNext = vi.fn();

    beforeEach(() => {
      compactNext.mockReset().mockReturnValue(true);
      useSession.setState({ busy: false, mode: "coding", compactNext });
      vi.mocked(backend.workspaceCommands).mockResolvedValue({
        commands: [
          { name: "ship", description: "Prepare a release", body: "Release $ARGUMENTS now." },
          { name: "tidy", description: "Tidy up", body: "Tidy the code." },
          { name: "fix", description: "Would shadow a built-in", body: "Not this one." },
        ],
      });
    });

    function typeAndSend(value: string) {
      fireEvent.change(screen.getByLabelText("Message"), { target: { value } });
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
    }

    it("puts what was typed where a project's command asks", async () => {
      render(<Composer workspaceId="w1" />);
      await waitFor(() => expect(backend.workspaceCommands).toHaveBeenCalledWith("w1"));
      await act(async () => {
        await Promise.resolve();
      });

      typeAndSend("/ship v2");

      await waitFor(() => expect(sendPrompt).toHaveBeenCalledWith("Release v2 now."));
    });

    it("puts it there as it was typed, dollar signs too (B-328)", async () => {
      render(<Composer workspaceId="w1" />);
      await act(async () => {
        await Promise.resolve();
      });

      typeAndSend("/ship $$ and $& and $1");

      await waitFor(() => expect(sendPrompt).toHaveBeenCalledWith("Release $$ and $& and $1 now."));
    });

    it("adds what was typed to a project's command that does not ask for it", async () => {
      render(<Composer workspaceId="w1" />);
      await act(async () => {
        await Promise.resolve();
      });

      typeAndSend("/tidy the imports");

      await waitFor(() => expect(sendPrompt).toHaveBeenCalledWith("Tidy the code.\n\nthe imports"));
    });

    it("never lets a project replace a built-in command", async () => {
      render(<Composer workspaceId="w1" />);
      await act(async () => {
        await Promise.resolve();
      });

      typeAndSend("/fix");

      await waitFor(() =>
        expect(sendPrompt).toHaveBeenCalledWith(
          expect.stringContaining("Run the project's checks"),
        ),
      );
    });

    it("/init asks for the project's rules file", async () => {
      render(<Composer />);
      typeAndSend("/init");

      await waitFor(() =>
        expect(sendPrompt).toHaveBeenCalledWith(expect.stringContaining("write CODE_CHAT.md")),
      );
    });

    it("/compact goes to the server and sends no prompt", () => {
      render(<Composer />);
      typeAndSend("/compact");

      expect(compactNext).toHaveBeenCalled();
      expect(sendPrompt).not.toHaveBeenCalled();
      expect(screen.getByLabelText("Message")).toHaveValue("");
    });

    it("/clear starts a new conversation and sends no prompt", () => {
      const started = vi.fn();
      window.addEventListener("flow:new-conversation", started);
      render(<Composer />);
      typeAndSend("/clear");
      window.removeEventListener("flow:new-conversation", started);

      expect(started).toHaveBeenCalled();
      expect(sendPrompt).not.toHaveBeenCalled();
    });
  });

  it("shows the conversation's model beside Send, as Claude's composer does", () => {
    render(<Composer modelChip={<button type="button">qwen3.5:2b</button>} />);

    const model = screen.getByRole("button", { name: "qwen3.5:2b" });
    const send = screen.getByRole("button", { name: "Send" });
    // One toolbar group on the right: the model, then Send.
    expect(model.closest(".composer-submit")).toBe(send.closest(".composer-submit"));
    expect(model.compareDocumentPosition(send) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  /**
   * The prompt box grew from `rows={1}` and never again: a two-line prompt was
   * read through a one-line slot with its own scrollbar, so you could not see
   * the sentence you were writing. jsdom reports `scrollHeight` as 0, so the
   * measurement the component depends on is stubbed here — one line per newline,
   * which is what a real layout would report for hard-wrapped text.
   */
  function stubMeasuredHeight(lineHeight = 24, padding = 20, cssFloor = 0) {
    const descriptor = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "scrollHeight");
    Object.defineProperty(HTMLTextAreaElement.prototype, "scrollHeight", {
      configurable: true,
      get(this: HTMLTextAreaElement) {
        // Faithful to the browser: `scrollHeight` is the content height *or* the
        // current box height, whichever is larger. Modelling only the content
        // would make this stub agree with a component that forgot to reset
        // `height` to `auto` first — and that omission is exactly what stops the
        // box shrinking again.
        const content = this.value.split("\n").length * lineHeight + padding;
        const current = Number.parseFloat(this.style.height);
        const box = Number.isNaN(current) ? 0 : current;
        // `cssFloor` stands in for a `min-height`/`rows` floor: it applies only
        // while the element has no explicit height of its own, which is why
        // measuring from an explicit `0px` escapes it and `auto` does not.
        const floor = this.style.height === "0px" ? 0 : cssFloor;
        return Math.max(content, box, floor);
      },
    });
    return () => {
      Reflect.deleteProperty(HTMLTextAreaElement.prototype, "scrollHeight");
      if (descriptor) {
        Object.defineProperty(HTMLElement.prototype, "scrollHeight", descriptor);
      }
    };
  }

  it("grows to fit a multi-line prompt and shrinks back", () => {
    const restore = stubMeasuredHeight();
    try {
      render(<Composer />);
      const input = screen.getByLabelText("Message") as HTMLTextAreaElement;

      expect(input.style.height).toBe("44px");

      fireEvent.change(input, { target: { value: "one\ntwo\nthree\nfour" } });
      expect(input.style.height).toBe("116px");

      fireEvent.change(input, { target: { value: "one" } });
      expect(input.style.height).toBe("44px");
    } finally {
      restore();
    }
  });

  it("rests at one line when empty, whatever the CSS floor would allow", () => {
    // The regression this exists for: an *empty* composer rendered as a slab
    // several hundred pixels tall. `scrollHeight` never reports less than the
    // element's own padding box, so a CSS floor holding that box open makes an
    // empty field measure its way straight to the ceiling. The stub reproduces
    // exactly that — a floor far taller than one line — and the component must
    // still come out at one line.
    const restore = stubMeasuredHeight(24, 20, 320);
    try {
      render(<Composer />);
      const input = screen.getByLabelText("Message") as HTMLTextAreaElement;

      expect(input.style.height).toBe("44px");
    } finally {
      restore();
    }
  });

  it("re-measures after the frame settles, so a bad first reading does not stick", async () => {
    // The shipped failure: at mount the composer is measured before the
    // resizable panels have taken their sizes, the reading is far too large, it
    // clamps to the ceiling, and nothing ever re-measures because an untouched
    // prompt never changes its text. Here the first reading is deliberately
    // wrong and only later readings are honest.
    let firstReadingTaken = false;
    const descriptor = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "scrollHeight");
    Object.defineProperty(HTMLTextAreaElement.prototype, "scrollHeight", {
      configurable: true,
      get(this: HTMLTextAreaElement) {
        if (!firstReadingTaken) {
          firstReadingTaken = true;
          return 9_999;
        }
        return this.value.split("\n").length * 24 + 20;
      },
    });

    try {
      render(<Composer />);
      const input = screen.getByLabelText("Message") as HTMLTextAreaElement;

      expect(input.style.height).toBe("216px");
      await waitFor(() => expect(input.style.height).toBe("44px"));
    } finally {
      Reflect.deleteProperty(HTMLTextAreaElement.prototype, "scrollHeight");
      if (descriptor) {
        Object.defineProperty(HTMLElement.prototype, "scrollHeight", descriptor);
      }
    }
  });

  it("stops growing at the ceiling and only then scrolls", () => {
    const restore = stubMeasuredHeight();
    try {
      render(<Composer />);
      const input = screen.getByLabelText("Message") as HTMLTextAreaElement;

      expect(input.style.overflowY).toBe("hidden");

      fireEvent.change(input, {
        target: { value: Array.from({ length: 40 }, (_, i) => `line ${i}`).join("\n") },
      });

      expect(input.style.height).toBe("216px");
      expect(input.style.overflowY).toBe("auto");
    } finally {
      restore();
    }
  });

  it("does not submit an unfinished IME composition", () => {
    render(<Composer />);
    const input = screen.getByLabelText("Message");
    fireEvent.change(input, { target: { value: "編集中" } });
    fireEvent.keyDown(input, { key: "Enter", isComposing: true });
    expect(sendPrompt).not.toHaveBeenCalled();

    fireEvent.keyDown(input, { key: "Enter", isComposing: false });
    expect(sendPrompt).toHaveBeenCalledWith("編集中");
  });

  it("expands supported slash commands before sending", () => {
    render(<Composer />);
    const input = screen.getByLabelText("Message");
    fireEvent.change(input, { target: { value: "/test provider adapters" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(sendPrompt).toHaveBeenCalledWith(
      "Run the appropriate repository tests for provider adapters, diagnose failures, and report the exact results.",
    );
  });

  it("keeps the lines and the indentation of code after a command (B-326)", () => {
    render(<Composer />);
    const input = screen.getByLabelText("Message");
    const send = (text: string) => {
      fireEvent.change(input, { target: { value: text } });
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      return String(sendPrompt.mock.calls.at(-1)?.[0]);
    };
    const code = "def f(x):\n    if x:\n        return 1";
    expect(send(`/explain ${code}`)).toContain(`Explain ${code}: what it does`);
    expect(send(`/fix\n\n    ${code}\n`)).toContain(`checks for     ${code}, find`);
  });

  it("turns the coding shortcuts into instructions the agent can follow", () => {
    render(<Composer />);
    const input = screen.getByLabelText("Message");
    const send = (text: string) => {
      fireEvent.change(input, { target: { value: text } });
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      return String(sendPrompt.mock.calls.at(-1)?.[0]);
    };

    expect(send("/review error handling")).toMatch(
      /^Review the uncommitted changes in this workspace, focusing on error handling\..*Do not edit files\.$/,
    );
    expect(send("/explain backend/app/ws.py")).toMatch(
      /^Explain backend\/app\/ws\.py: what it does.*graph_query/,
    );
    expect(send("/explain")).toMatch(/^Explain how this project is structured/);
    expect(send("/tour")).toMatch(
      /^Give me a guided tour of this codebase\. Start with graph_query overview/,
    );
    expect(send("/fix")).toMatch(/^Run the project's checks, find what fails, fix the causes/);
  });

  it("lists every coding shortcut while a slash is being typed", () => {
    render(<Composer />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "/" } });
    const menu = screen.getByRole("listbox", { name: "Slash commands" });
    for (const command of ["/plan", "/test", "/fix", "/review", "/explain", "/tour"]) {
      expect(menu).toHaveTextContent(command);
    }
  });

  describe("the slash menu from the keyboard", () => {
    function type(value: string) {
      const input = screen.getByLabelText("Message");
      fireEvent.change(input, { target: { value } });
      return input;
    }
    const highlighted = () =>
      screen.getByRole("option", { selected: true }).querySelector("code")?.textContent;

    beforeEach(() => useSession.setState({ mode: "coding", busy: false }));

    it("sends a project's own command typed in full, though a built-in one starts with it", async () => {
      vi.mocked(backend.workspaceCommands).mockResolvedValue({
        commands: [{ name: "te", description: "Tell", body: "Tell me." }],
      });
      render(<Composer workspaceId="w1" />);
      await act(async () => {
        await Promise.resolve();
      });
      const input = type("/te");
      expect(highlighted()).toBe("/te");
      fireEvent.keyDown(input, { key: "Enter" });
      await waitFor(() => expect(sendPrompt).toHaveBeenCalledWith("Tell me."));
    });

    it("narrows to what is typed, and says which command is highlighted", () => {
      render(<Composer />);
      const input = type("/te");

      const options = screen.getAllByRole("option");
      expect(options).toHaveLength(1);
      expect(options[0]).toHaveTextContent("/test");
      expect(input).toHaveAttribute("aria-activedescendant", options[0].id);

      type("/nothing-like-this");
      expect(screen.queryByRole("listbox", { name: "Slash commands" })).not.toBeInTheDocument();
    });

    it("moves with the arrows, completes on Enter, and sends once complete", async () => {
      render(<Composer />);
      const input = type("/");
      fireEvent.keyDown(input, { key: "ArrowDown" });
      expect(highlighted()).toBe("/test");
      fireEvent.keyDown(input, { key: "ArrowUp" });
      fireEvent.keyDown(input, { key: "ArrowUp" });
      expect(highlighted()).toBe("/clear");

      type("/te");
      fireEvent.keyDown(input, { key: "Enter" });
      expect(input).toHaveValue("/test ");
      expect(sendPrompt).not.toHaveBeenCalled();

      type("/test");
      fireEvent.keyDown(input, { key: "Enter" });
      await waitFor(() =>
        expect(sendPrompt).toHaveBeenCalledWith(expect.stringMatching(/^Run the appropriate/)),
      );
    });

    it("completes on Tab, and closes on Escape without stopping anything", () => {
      const onEscape = vi.fn();
      const listen = (event: KeyboardEvent) => {
        if (event.key === "Escape" && !event.defaultPrevented) onEscape();
      };
      window.addEventListener("keydown", listen);
      render(<Composer />);
      const input = type("/rev");
      fireEvent.keyDown(input, { key: "Escape" });
      expect(screen.queryByRole("listbox", { name: "Slash commands" })).not.toBeInTheDocument();
      expect(input).toHaveValue("/rev");
      // The workbench stops the run on an Escape nobody took.
      expect(onEscape).not.toHaveBeenCalled();
      window.removeEventListener("keydown", listen);

      type("/revi");
      fireEvent.keyDown(input, { key: "Tab" });
      expect(input).toHaveValue("/review ");
    });
  });

  describe("commands typed while a run works", () => {
    const steerAgent = vi.fn();

    beforeEach(() => {
      localStorage.clear();
      useFollowups.setState({ queues: {}, paused: {} });
      steerAgent.mockReset().mockReturnValue(true);
      useSession.setState({ busy: true, mode: "coding", sessionId: "code-1", steerAgent });
    });

    function type(value: string, alt = false) {
      const input = screen.getByLabelText("Message");
      fireEvent.change(input, { target: { value } });
      fireEvent.keyDown(input, { key: "Enter", altKey: alt });
    }

    it("means the same as it does between runs, sent now or queued", () => {
      render(<Composer />);
      type("/test the parser");
      expect(steerAgent).toHaveBeenCalledWith(
        expect.stringMatching(/^Run the appropriate repository tests for the parser/),
      );

      type("/review", true);
      expect(useFollowups.getState().queues["code-1"][0].text).toMatch(
        /^Review the uncommitted changes/,
      );
    });

    it("never tells the agent /clear or /compact", () => {
      const started = vi.fn();
      const stop = onNewItemRequest(started);
      render(<Composer />);
      type("/compact");
      expect(screen.getByText("Compacting has to wait until this run ends.")).toBeInTheDocument();
      type("/clear");
      expect(started).toHaveBeenCalled();
      expect(steerAgent).not.toHaveBeenCalled();
      stop();
    });
  });

  it("keeps a direction that is too long for research under way, and says so", () => {
    const steerResearch = vi.fn(() => true);
    useSession.setState({ busy: true, mode: "research", sessionId: "r-1", steerResearch });
    render(<Composer />);
    const input = screen.getByLabelText("Message");
    const long = "x".repeat(1_001);
    fireEvent.change(input, { target: { value: long } });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(steerResearch).not.toHaveBeenCalled();
    expect(input).toHaveValue(long);
    expect(screen.getByText(/1,001 characters.*takes 1,000 at a time/)).toBeInTheDocument();

    fireEvent.change(input, { target: { value: "x".repeat(1_000) } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(steerResearch).toHaveBeenCalledTimes(1);
    expect(input).toHaveValue("");
    useSession.setState({ busy: false, mode: "coding" });
  });

  it("offers no coding shortcuts in a Work task and sends a slash verbatim", () => {
    // One command list for every mode offered `/test` in a chat that has no
    // workspace, and expanded it into instructions the model could not follow.
    useSession.setState({ mode: "work" });
    render(<Composer />);
    const input = screen.getByLabelText("Message");
    fireEvent.change(input, { target: { value: "/test" } });
    expect(screen.queryByRole("listbox", { name: "Slash commands" })).not.toBeInTheDocument();

    fireEvent.change(input, { target: { value: "/test my idea" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(sendPrompt).toHaveBeenCalledWith("/test my idea");
    useSession.setState({ mode: "coding" });
  });

  it("preserves the draft when the socket rejects the send", async () => {
    sendPrompt.mockReturnValue(false);
    render(<Composer />);
    const input = screen.getByLabelText("Message");
    fireEvent.change(input, { target: { value: "keep this draft" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    expect(input).toHaveValue("keep this draft");
    await waitFor(() => expect(screen.getByText(/draft is preserved/i)).toBeInTheDocument());
  });

  it("keeps a message that is too long, and says what to do with it", () => {
    render(<Composer />);
    const input = screen.getByLabelText("Message");
    const long = "x".repeat(64 * 1024 + 1);
    fireEvent.change(input, { target: { value: long } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    expect(sendPrompt).not.toHaveBeenCalled();
    expect(input).toHaveValue(long);
    expect(screen.getByText(/too long to send: 65 KB.*hold 64 KB.*attach it/)).toBeInTheDocument();
  });

  it("counts a message as the server does, where a letter takes three bytes", () => {
    // 30,000 letters of Tamil: under the limit by the letter, over it for the
    // server, which refused them after the box had been emptied.
    const steerAgent = vi.fn(() => true);
    useSession.setState({ busy: true, mode: "work", sessionId: "w-1", steerAgent });
    render(<Composer />);
    const input = screen.getByLabelText("Message");
    const long = "அ".repeat(30_000);
    fireEvent.change(input, { target: { value: long } });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(steerAgent).not.toHaveBeenCalled();
    expect(input).toHaveValue(long);
    expect(screen.getByText(/too long to send: 88 KB/)).toBeInTheDocument();

    const fits = "அ".repeat(21_845);
    fireEvent.change(input, { target: { value: fits } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(steerAgent).toHaveBeenCalledWith(fits);
    useSession.setState({ busy: false, mode: "coding", sessionId: null });
  });

  it("takes a question another surface prepared, focused and unsent", async () => {
    render(<Composer />);
    composeDraft("Explain app/core.py");
    const input = screen.getByRole("textbox");
    await waitFor(() => expect(input).toHaveFocus());
    expect(input).toHaveValue("Explain app/core.py");
    expect((input as HTMLTextAreaElement).selectionStart).toBe("Explain app/core.py".length);
    expect(sendPrompt).not.toHaveBeenCalled();
  });

  it("states what Enter does, rather than leaving it to be discovered", () => {
    // Enter sends. That is a surprising thing to learn by accident with a half
    // written prompt on screen: the box describes it to assistive technology,
    // and the send button's tooltip says it to everyone.
    render(<Composer />);
    const input = screen.getByRole("textbox", { name: "Message" });

    expect(input).toHaveAccessibleDescription(/Enter sends/i);
    expect(input).toHaveAccessibleDescription(/Shift\+Enter starts a new line/i);
    expect(screen.getByRole("button", { name: "Send" })).toHaveAttribute(
      "title",
      expect.stringMatching(/Enter.*Shift\+Enter/),
    );
  });

  it("keeps the tools and the send control inside the one box", () => {
    const { container } = render(<Composer />);
    const box = container.querySelector(".composer-row");

    expect(box).toContainElement(screen.getByRole("textbox", { name: "Message" }));
    expect(box).toContainElement(screen.getByRole("button", { name: "Add files and options" }));
    expect(box).toContainElement(screen.getByRole("button", { name: "Send" }));
  });
});

/**
 * The composer's placeholder has advertised "@file" since long before anything
 * handled it — only "/" was ever implemented. These drive the real thing.
 */
describe("Composer @ mentions", () => {
  const sendPrompt = vi.fn();

  beforeEach(() => {
    sendPrompt.mockReset().mockReturnValue(true);
    useSession.setState({ connected: true, busy: false, stopping: false, sendPrompt });
    vi.mocked(backend.workspaceTree)
      .mockReset()
      .mockResolvedValue({
        root: "C:/repo",
        entries: [
          {
            path: "src",
            kind: "directory",
            children: [
              { path: "src/api/client.ts", kind: "file" },
              { path: "src/main.tsx", kind: "file" },
            ],
          },
          { path: "README.md", kind: "file" },
        ],
      } as never);
    vi.mocked(backend.codeGraphSearch).mockReset().mockResolvedValue([]);
    useComposer.setState({ draft: "" });
  });

  function type(input: HTMLElement, value: string) {
    fireEvent.change(input, {
      target: { value, selectionStart: value.length, selectionEnd: value.length },
    });
  }

  it("offers workspace files once an @ is typed", async () => {
    render(<Composer workspaceId="ws-1" />);
    type(screen.getByLabelText("Message"), "look at @cli");

    expect(await screen.findByRole("option", { name: /src\/api\/client\.ts/ })).toBeInTheDocument();
  });

  it("stays quiet with no workspace, where there is nothing to complete", async () => {
    render(<Composer />);
    type(screen.getByLabelText("Message"), "look at @cli");

    // Neither call, not just the tree one: without a workspace id both would go
    // out carrying `undefined` as the workspace, which the backend answers with
    // a 404 per keystroke.
    await waitFor(() =>
      expect(screen.queryByRole("listbox", { name: /Insert a file/ })).not.toBeInTheDocument(),
    );
    expect(backend.workspaceTree).not.toHaveBeenCalled();
    expect(backend.codeGraphSearch).not.toHaveBeenCalled();
  });

  it("does not promise @file in the placeholder when there is no workspace", () => {
    render(<Composer />);

    expect(screen.getByLabelText("Message")).toHaveAttribute(
      "placeholder",
      "Ask, or use /commands…",
    );
  });

  it("inserts the chosen path in place of what was typed", async () => {
    render(<Composer workspaceId="ws-1" />);
    const input = screen.getByLabelText("Message") as HTMLTextAreaElement;
    type(input, "look at @cli");

    fireEvent.click(await screen.findByRole("option", { name: /client\.ts/ }));

    await waitFor(() => expect(input.value).toBe("look at @src/api/client.ts "));
  });

  it("completes on Enter instead of sending a half-typed path", async () => {
    // The failure this exists to prevent: Enter while the menu is open sends
    // the prompt with "@cli" in it and the menu vanishes unused.
    render(<Composer workspaceId="ws-1" />);
    const input = screen.getByLabelText("Message") as HTMLTextAreaElement;
    type(input, "look at @cli");
    await screen.findByRole("option", { name: /client\.ts/ });

    fireEvent.keyDown(input, { key: "Enter" });

    await waitFor(() => expect(input.value).toBe("look at @src/api/client.ts "));
    expect(sendPrompt).not.toHaveBeenCalled();
  });

  it("still sends on Enter when no menu is open", async () => {
    render(<Composer workspaceId="ws-1" />);
    const input = screen.getByLabelText("Message");
    type(input, "just a question");

    fireEvent.keyDown(input, { key: "Enter" });

    await waitFor(() => expect(sendPrompt).toHaveBeenCalled());
  });

  it("moves the highlight with the arrow keys", async () => {
    render(<Composer workspaceId="ws-1" />);
    const input = screen.getByLabelText("Message") as HTMLTextAreaElement;
    type(input, "@s");
    await screen.findByRole("option", { name: /src\/api\/client\.ts/ });

    // Both paths match "s" only as a path prefix, so the shorter one leads.
    const options = screen.getAllByRole("option");
    expect(options[0]).toHaveTextContent("src/main.tsx");
    expect(options[0]).toHaveAttribute("aria-selected", "true");

    fireEvent.keyDown(input, { key: "ArrowDown" });
    expect(screen.getAllByRole("option")[1]).toHaveAttribute("aria-selected", "true");

    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(input.value).toBe("@src/api/client.ts "));
  });

  it("closes on Escape without changing the prompt", async () => {
    render(<Composer workspaceId="ws-1" />);
    const input = screen.getByLabelText("Message") as HTMLTextAreaElement;
    type(input, "look at @cli");
    await screen.findByRole("option", { name: /client\.ts/ });

    fireEvent.keyDown(input, { key: "Escape" });

    await waitFor(() =>
      expect(screen.queryByRole("listbox", { name: /Insert a file/ })).not.toBeInTheDocument(),
    );
    expect(input.value).toBe("look at @cli");
  });

  it("offers graph symbols alongside files once enough is typed", async () => {
    vi.mocked(backend.codeGraphSearch).mockResolvedValue([
      {
        id: "sym:app/agent/factory.py#build_loop",
        label: "build_loop",
        qualname: "build_loop",
        kind: "function",
        path: "app/agent/factory.py",
        line: 48,
      },
    ]);
    render(<Composer workspaceId="ws-1" />);
    type(screen.getByLabelText("Message"), "@build");

    const option = await screen.findByRole("option", { name: /build_loop/ });
    fireEvent.click(option);

    await waitFor(() =>
      expect((screen.getByLabelText("Message") as HTMLTextAreaElement).value).toBe(
        "@app/agent/factory.py:48 ",
      ),
    );
  });

  it("does not repeat a file as its own graph node", async () => {
    // A file is also a graph node; it must not appear twice in the menu.
    vi.mocked(backend.codeGraphSearch).mockResolvedValue([
      {
        id: "file:src/api/client.ts",
        label: "client.ts",
        qualname: null,
        kind: "file",
        path: "src/api/client.ts",
        line: null,
      },
    ]);
    render(<Composer workspaceId="ws-1" />);
    type(screen.getByLabelText("Message"), "@client");

    await screen.findByRole("option", { name: /client\.ts/ });
    await waitFor(() => expect(backend.codeGraphSearch).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.getAllByRole("option")).toHaveLength(1);
  });

  it("does not ask the graph for a one-character query", async () => {
    // One character matches nearly everything; the query would be wasted on
    // every keystroke of a path being typed.
    render(<Composer workspaceId="ws-1" />);
    type(screen.getByLabelText("Message"), "@s");

    await screen.findByRole("listbox", { name: /Insert a file/ });
    expect(backend.codeGraphSearch).not.toHaveBeenCalled();
  });

  it("still offers files when the workspace has no graph", async () => {
    vi.mocked(backend.codeGraphSearch).mockRejectedValue(
      new Error("The code graph is still being built."),
    );
    render(<Composer workspaceId="ws-1" />);
    type(screen.getByLabelText("Message"), "@client");

    expect(await screen.findByRole("option", { name: /client\.ts/ })).toBeInTheDocument();
  });

  it("offers nothing for an email address", async () => {
    render(<Composer workspaceId="ws-1" />);
    type(screen.getByLabelText("Message"), "mail gowtham@example");

    await waitFor(() =>
      expect(screen.queryByRole("listbox", { name: /Insert a file/ })).not.toBeInTheDocument(),
    );
  });
});

/**
 * Files go to the conversation's attachment store (4.4): the server checks each
 * one by its content and size. A file it refuses can still go to the library.
 */
describe("Composer attachments", () => {
  const sendPrompt = vi.fn().mockResolvedValue(true);

  beforeEach(() => {
    sendPrompt.mockClear();
    useSession.setState({
      connected: true,
      busy: false,
      stopping: false,
      sessionId: "s1",
      editing: null,
      sendPrompt,
      ensureSession: vi.fn().mockResolvedValue("s1"),
    });
    useComposer.setState({ draft: "", files: {}, setAside: null });
    vi.mocked(backend.addDocument)
      .mockReset()
      .mockResolvedValue({} as never);
    vi.mocked(backend.deleteAttachment).mockReset().mockResolvedValue(null);
    vi.mocked(backend.uploadAttachment)
      .mockReset()
      .mockImplementation(async (value) => ({
        id: `att-${value.filename}`,
        filename: value.filename,
        media_type: "text/plain",
        kind: "text",
        byte_size: 4,
      }));
  });

  function file(name: string, content: string) {
    const value = new File([content], name, { type: "text/plain" });
    Object.defineProperty(value, "arrayBuffer", {
      value: async () => new TextEncoder().encode(content).buffer,
    });
    return value;
  }

  function choose(container: HTMLElement, ...files: File[]) {
    fireEvent.change(container.querySelector('input[type="file"]')!, { target: { files } });
  }

  it("uploads a chosen file to this conversation and sends its id", async () => {
    const { container } = render(<Composer />);
    choose(container, file("notes.md", "text"));

    expect(await screen.findByText("notes.md")).toBeInTheDocument();
    expect(backend.uploadAttachment).toHaveBeenCalledWith(
      expect.objectContaining({
        filename: "notes.md",
        content_base64: btoa("text"),
        session_id: "s1",
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: /Send/ }));
    await waitFor(() =>
      expect(sendPrompt).toHaveBeenCalledWith(
        "Review the attached files and help with their contents.",
        { attachments: [expect.objectContaining({ id: "att-notes.md" })] },
      ),
    );
  });

  it("says why a file was refused and offers the library instead", async () => {
    vi.mocked(backend.uploadAttachment).mockRejectedValue(
      new Error("This file type can't be attached."),
    );
    const { container } = render(<Composer />);
    choose(container, file("archive.zip", "PK"));

    expect(await screen.findByText(/can't be attached/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Add to library/ }));
    await waitFor(() =>
      expect(backend.addDocument).toHaveBeenCalledWith(
        expect.objectContaining({ filename: "archive.zip", content_base64: btoa("PK") }),
      ),
    );
    expect(await screen.findByText(/added to the library/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Add to library/ })).not.toBeInTheDocument();
  });

  it("offers again only the file that did not reach the library", async () => {
    vi.mocked(backend.uploadAttachment).mockRejectedValue(new Error("Not this type."));
    vi.mocked(backend.addDocument)
      .mockReset()
      .mockResolvedValueOnce({} as never)
      .mockRejectedValueOnce(new Error("disk full"))
      .mockResolvedValueOnce({} as never);
    const { container } = render(<Composer />);
    choose(container, file("a.zip", "A"), file("b.zip", "B"));
    fireEvent.click(await screen.findByRole("button", { name: /Add to library/ }));
    expect(await screen.findByText(/disk full/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Add to library/ }));
    await screen.findByText(/b\.zip added to the library/);
    expect(vi.mocked(backend.addDocument).mock.calls.map(([value]) => value.filename)).toEqual([
      "a.zip",
      "b.zip",
      "b.zip",
    ]);
  });

  it("says when more files were chosen than a message can carry", async () => {
    const { container } = render(<Composer />);
    choose(container, ...Array.from({ length: 11 }, (_, index) => file(`f${index}.md`, "text")));

    expect(await screen.findByText(/at most 10 files/)).toBeInTheDocument();
    await waitFor(() => expect(backend.uploadAttachment).toHaveBeenCalledTimes(10));
  });

  it("removes an attachment before it is sent", async () => {
    const { container } = render(<Composer />);
    choose(container, file("notes.md", "text"));
    fireEvent.click(await screen.findByRole("button", { name: "Remove notes.md" }));

    expect(screen.queryByText("notes.md")).not.toBeInTheDocument();
    expect(backend.deleteAttachment).toHaveBeenCalledWith("att-notes.md");
  });

  function slowUpload() {
    let finish!: () => void;
    const gate = new Promise<void>((resolve) => {
      finish = resolve;
    });
    vi.mocked(backend.uploadAttachment).mockImplementation(async (value) => {
      await gate;
      return {
        id: `att-${value.filename}`,
        filename: value.filename,
        media_type: "text/plain",
        kind: "text",
        byte_size: 4,
      };
    });
    return finish;
  }

  it("sends a message asked for while its file uploads, once the file is in", async () => {
    // Enter during an upload did nothing, silently: the question sat unsent.
    const finish = slowUpload();
    const { container } = render(<Composer />);
    choose(container, file("notes.md", "text"));
    const box = screen.getByRole("textbox", { name: "Message" });
    fireEvent.change(box, { target: { value: "What do the notes say?" } });
    fireEvent.keyDown(box, { key: "Enter" });

    expect(await screen.findByText("Sends when the files finish uploading…")).toBeInTheDocument();
    expect(sendPrompt).not.toHaveBeenCalled();
    await act(async () => finish());
    await waitFor(() =>
      expect(sendPrompt).toHaveBeenCalledWith("What do the notes say?", {
        attachments: [expect.objectContaining({ id: "att-notes.md" })],
      }),
    );
  });

  it("keeps the question in the box while a first file creates the conversation", async () => {
    // The box moved to the new conversation empty and took what was typed a
    // frame later: an Enter in between sent nothing and said nothing (B-118).
    const finish = slowUpload();
    let create!: () => void;
    const created = new Promise<void>((resolve) => {
      create = resolve;
    });
    useSession.setState({
      sessionId: null,
      ensureSession: vi.fn(async () => {
        await created;
        useSession.setState({ sessionId: "s-new", createdSessionId: "s-new" });
        return "s-new";
      }),
    });
    const { container } = render(<Composer />);
    const box = screen.getByRole("textbox", { name: "Message" });
    fireEvent.change(box, { target: { value: "What do the notes say?" } });
    choose(container, file("notes.md", "text"));
    await act(async () => create());

    expect(box).toHaveValue("What do the notes say?");
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByText("Sends when the files finish uploading…")).toBeInTheDocument();
    await act(async () => finish());
    await waitFor(() =>
      expect(sendPrompt).toHaveBeenCalledWith("What do the notes say?", {
        attachments: [expect.objectContaining({ id: "att-notes.md" })],
      }),
    );
  });

  describe("with more than one task", () => {
    const open = (sessionId: string) => act(() => useSession.setState({ sessionId }));

    it("keeps files with the task they were attached in", async () => {
      const { container } = render(<Composer />);
      choose(container, file("notes.md", "text"));
      await screen.findByText("notes.md");

      open("s2");
      expect(screen.queryByText("notes.md")).not.toBeInTheDocument();
      open("s1");
      expect(screen.getByText("notes.md")).toBeInTheDocument();
    });

    it("never puts a finished upload, or the message waiting for it, in another task", async () => {
      const finish = slowUpload();
      const { container } = render(<Composer />);
      choose(container, file("notes.md", "text"));
      const box = screen.getByRole("textbox", { name: "Message" });
      fireEvent.change(box, { target: { value: "What do the notes say?" } });
      fireEvent.keyDown(box, { key: "Enter" });

      open("s2");
      fireEvent.change(box, { target: { value: "Half a thought" } });
      await act(async () => finish());
      expect(sendPrompt).not.toHaveBeenCalled();
      expect(screen.queryByText("notes.md")).not.toBeInTheDocument();

      open("s1");
      expect(box).toHaveValue("What do the notes say?");
      expect(screen.getByText("notes.md")).toBeInTheDocument();
    });

    /** Another task, with a draft of its own, opened from a new one. */
    function newTaskWith(text: string) {
      localStorage.clear();
      useSession.setState({ sessionId: null, mode: "coding", createdSessionId: null });
      localStorage.setItem("flow:prompt-draft:session%3As2", "Half a thought");
      render(<Composer />);
      const box = screen.getByRole("textbox", { name: "Message" });
      fireEvent.change(box, { target: { value: text } });
      return box;
    }

    it("leaves a first message in the new task when another is opened while it is sent", async () => {
      let settle: (sent: boolean) => void = () => undefined;
      sendPrompt.mockImplementationOnce(() => new Promise((resolve) => (settle = resolve)));
      const box = newTaskWith("My first question");
      fireEvent.keyDown(box, { key: "Enter" });

      open("s2");
      // Opening it gave up the connection the question was waiting for.
      await act(async () => settle(false));

      expect(box).toHaveValue("Half a thought");
      open("");
      act(() => useSession.setState({ sessionId: null }));
      expect(box).toHaveValue("My first question");
    });

    it("leaves the text in the new task when another is opened while its first file goes up", async () => {
      let created: (id: string) => void = () => undefined;
      const ensureSession = vi.fn(() => new Promise<string>((resolve) => (created = resolve)));
      useSession.setState({ ensureSession });
      const box = newTaskWith("About this file");
      fireEvent.change(document.querySelector('input[type="file"]')!, {
        target: { files: [file("notes.md", "text")] },
      });

      open("s2");
      expect(box).toHaveValue("Half a thought");
      await act(async () => created("s3"));

      expect(box).toHaveValue("Half a thought");
      expect(screen.queryByText("notes.md")).not.toBeInTheDocument();
      act(() => useSession.setState({ sessionId: null }));
      expect(box).toHaveValue("About this file");
    });

    it("keeps text and files as research is turned on and off, here and on a new task", async () => {
      const { container } = render(<Composer />);
      act(() => useSession.setState({ mode: "work" }));
      const box = screen.getByRole("textbox", { name: "Message" });
      choose(container, file("notes.md", "text"));
      await screen.findByText("notes.md");
      fireEvent.change(box, { target: { value: "How do tides work?" } });
      const setMode = (mode: "work" | "research") => act(() => useSession.setState({ mode }));

      for (const mode of ["research", "work", "research"] as const) {
        setMode(mode);
        expect(box).toHaveValue("How do tides work?");
        expect(screen.getByText("notes.md")).toBeInTheDocument();
      }

      act(() => useSession.setState({ sessionId: null, mode: "work" }));
      fireEvent.change(box, { target: { value: "A new question" } });
      setMode("research");
      expect(box).toHaveValue("A new question");
      setMode("work");
      expect(box).toHaveValue("A new question");
    });
  });

  it("puts back what was in the box, files too, once an edit is sent", async () => {
    const { container } = render(<Composer />);
    choose(container, file("notes.md", "text"));
    await screen.findByText("notes.md");
    const box = screen.getByRole("textbox", { name: "Message" });
    fireEvent.change(box, { target: { value: "My next question" } });

    act(() => useSession.setState({ editing: { seq: 3, text: "Old prompt", attachments: [] } }));
    expect(box).toHaveValue("Old prompt");
    expect(screen.queryByText("notes.md")).not.toBeInTheDocument();
    sendPrompt.mockImplementationOnce(async () => {
      useSession.setState({ editing: null });
      return true;
    });
    fireEvent.click(screen.getByRole("button", { name: "Send edit" }));

    await waitFor(() => expect(box).toHaveValue("My next question"));
    expect(sendPrompt).toHaveBeenCalledWith("Old prompt", { attachments: [], branchFrom: 3 });
    expect(screen.getByText("notes.md")).toBeInTheDocument();
  });

  it("shows a refused edit again as the edit it was, over what was in the box", async () => {
    render(<Composer />);
    const box = screen.getByRole("textbox", { name: "Message" });
    fireEvent.change(box, { target: { value: "My next question" } });
    act(() => useSession.setState({ editing: { seq: 3, text: "Old prompt", attachments: [] } }));
    fireEvent.change(box, { target: { value: "Old prompt, improved" } });
    sendPrompt.mockImplementationOnce(async () => {
      useSession.setState({ editing: null });
      return true;
    });
    fireEvent.click(screen.getByRole("button", { name: "Send edit" }));
    await waitFor(() => expect(box).toHaveValue("My next question"));

    // The server refused it (store/session.ts, "error").
    act(() =>
      useSession.setState({
        editing: { seq: 3, text: "Old prompt, improved", attachments: [] },
      }),
    );

    expect(box).toHaveValue("Old prompt, improved");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(box).toHaveValue("My next question");
  });

  it("puts back what was in the box when an edit is cancelled or left", () => {
    render(<Composer />);
    const box = screen.getByRole("textbox", { name: "Message" });
    fireEvent.change(box, { target: { value: "My next question" } });
    const edit = () =>
      act(() => useSession.setState({ editing: { seq: 3, text: "Old prompt", attachments: [] } }));
    edit();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(box).toHaveValue("My next question");

    edit();
    act(() => useSession.setState({ editing: null, sessionId: "s2" }));
    act(() => useSession.setState({ sessionId: "s1" }));
    expect(box).toHaveValue("My next question");
  });

  it("carries on with an edit after a project's page was open over it", () => {
    act(() => useSession.setState({ editing: { seq: 3, text: "Old prompt", attachments: [] } }));
    const first = render(<Composer />);
    fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
      target: { value: "Old prompt, improved" },
    });
    first.unmount();
    render(<Composer />);
    expect(screen.getByRole("textbox", { name: "Message" })).toHaveValue("Old prompt, improved");
  });

  it("says that files wait when only the words can reach a running task", async () => {
    const steerAgent = vi.fn(() => true);
    useSession.setState({ busy: true, mode: "work", steerAgent });
    const { container } = render(<Composer />);
    choose(container, file("notes.md", "text"));
    await screen.findByText("notes.md");
    const box = screen.getByRole("textbox", { name: "Message" });
    fireEvent.change(box, { target: { value: "use the notes" } });
    fireEvent.keyDown(box, { key: "Enter" });

    expect(steerAgent).toHaveBeenCalledWith("use the notes");
    expect(screen.getByText(/The files stay here/)).toBeInTheDocument();
    expect(screen.getByText("notes.md")).toBeInTheDocument();
  });

  it("pastes copied cells as text, and a screenshot as a file", async () => {
    // Excel, Word and PowerPoint put a picture beside the text they copy.
    render(<Composer />);
    const box = screen.getByRole("textbox", { name: "Message" });
    const picture = file("image.png", "png");
    const asText = fireEvent.paste(box, {
      clipboardData: { files: [picture], getData: () => "Region\tSales" },
    });
    expect(asText).toBe(true);
    expect(backend.uploadAttachment).not.toHaveBeenCalled();

    fireEvent.paste(box, { clipboardData: { files: [picture], getData: () => "" } });
    expect(await screen.findByText("image.png")).toBeInTheDocument();
  });

  it("holds a waiting message when its file is refused, and says so", async () => {
    let refuse!: () => void;
    vi.mocked(backend.uploadAttachment).mockImplementation(
      () =>
        new Promise((_resolve, reject) => {
          refuse = () => reject(new Error("This file type can't be attached."));
        }),
    );
    const { container } = render(<Composer />);
    choose(container, file("archive.zip", "PK"));
    const box = screen.getByRole("textbox", { name: "Message" });
    fireEvent.change(box, { target: { value: "Summarise the archive" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(backend.uploadAttachment).toHaveBeenCalled());
    await act(async () => refuse());

    expect(await screen.findByText(/Your message was not sent\./)).toBeInTheDocument();
    expect(sendPrompt).not.toHaveBeenCalled();
    expect(box).toHaveValue("Summarise the archive");
  });
});

describe("carrying a draft into a new conversation", () => {
  it("keeps everything typed, up to the last keystroke", () => {
    act(() => {
      useComposer.getState().setContext("draft:work");
      useComposer.getState().setDraft("What did the pilot");
    });
    // The conversation is created: the composer moves to its context, where
    // typing went on before the carry-over ran.
    act(() => {
      useComposer.getState().setContext("session:new");
      useComposer.getState().setDraft(" change?");
      useComposer.getState().carryDraft("draft:work");
    });
    expect(useComposer.getState().draft).toBe("What did the pilot change?");

    act(() => useComposer.getState().setContext("draft:work"));
    expect(useComposer.getState().draft).toBe("");
  });
});
