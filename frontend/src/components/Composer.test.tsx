import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import { useComposer } from "../store/composer";
import { useSession } from "../store/session";
import { Composer } from "./Composer";

vi.mock("../api/client", () => ({
  backend: { workspaceTree: vi.fn(), graphSymbols: vi.fn(), addDocument: vi.fn() },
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
      const input = screen.getByRole("textbox") as HTMLTextAreaElement;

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
      const input = screen.getByRole("textbox") as HTMLTextAreaElement;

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
      const input = screen.getByRole("textbox") as HTMLTextAreaElement;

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
      const input = screen.getByRole("textbox") as HTMLTextAreaElement;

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
    const input = screen.getByRole("textbox");
    fireEvent.change(input, { target: { value: "編集中" } });
    fireEvent.keyDown(input, { key: "Enter", isComposing: true });
    expect(sendPrompt).not.toHaveBeenCalled();

    fireEvent.keyDown(input, { key: "Enter", isComposing: false });
    expect(sendPrompt).toHaveBeenCalledWith("編集中");
  });

  it("expands supported slash commands before sending", () => {
    render(<Composer />);
    const input = screen.getByRole("textbox");
    fireEvent.change(input, { target: { value: "/test provider adapters" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(sendPrompt).toHaveBeenCalledWith(
      "Run the appropriate repository tests for provider adapters, diagnose failures, and report the exact results.",
    );
  });

  it("offers no coding shortcuts in a chat and sends a slash verbatim", () => {
    // One command list for every mode offered `/test` in a chat that has no
    // workspace, and expanded it into instructions the model could not follow.
    useSession.setState({ mode: "chat" });
    render(<Composer />);
    const input = screen.getByRole("textbox");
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
    const input = screen.getByRole("textbox");
    fireEvent.change(input, { target: { value: "keep this draft" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    expect(input).toHaveValue("keep this draft");
    await waitFor(() => expect(screen.getByText(/draft is preserved/i)).toBeInTheDocument());
  });

  it("states what Enter does, rather than leaving it to be discovered", () => {
    // Enter sends. That is a surprising thing to learn by accident with a half
    // written prompt on screen, and `.composer-hint` was styled but never
    // rendered — so nothing said so anywhere in the interface.
    const { container } = render(<Composer />);
    const hint = container.querySelector(".composer-hint");

    expect(hint).not.toBeNull();
    expect(hint).toHaveTextContent(/Enter.*send/i);
    expect(hint).toHaveTextContent(/Shift.*new line/i);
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
    vi.mocked(backend.graphSymbols).mockReset().mockResolvedValue([]);
    useComposer.setState({ draft: "" });
  });

  function type(input: HTMLElement, value: string) {
    fireEvent.change(input, {
      target: { value, selectionStart: value.length, selectionEnd: value.length },
    });
  }

  it("offers workspace files once an @ is typed", async () => {
    render(<Composer workspaceId="ws-1" />);
    type(screen.getByRole("textbox"), "look at @cli");

    expect(await screen.findByRole("option", { name: /src\/api\/client\.ts/ })).toBeInTheDocument();
  });

  it("stays quiet with no workspace, where there is nothing to complete", async () => {
    render(<Composer />);
    type(screen.getByRole("textbox"), "look at @cli");

    // Neither call, not just the tree one: without a workspace id both would go
    // out carrying `undefined` as the workspace, which the backend answers with
    // a 404 per keystroke.
    await waitFor(() =>
      expect(screen.queryByRole("listbox", { name: /Insert a file/ })).not.toBeInTheDocument(),
    );
    expect(backend.workspaceTree).not.toHaveBeenCalled();
    expect(backend.graphSymbols).not.toHaveBeenCalled();
  });

  it("does not promise @file in the placeholder when there is no workspace", () => {
    render(<Composer />);

    expect(screen.getByRole("textbox")).toHaveAttribute("placeholder", "Ask, or use /commands…");
  });

  it("inserts the chosen path in place of what was typed", async () => {
    render(<Composer workspaceId="ws-1" />);
    const input = screen.getByRole("textbox") as HTMLTextAreaElement;
    type(input, "look at @cli");

    fireEvent.click(await screen.findByRole("option", { name: /client\.ts/ }));

    await waitFor(() => expect(input.value).toBe("look at @src/api/client.ts "));
  });

  it("completes on Enter instead of sending a half-typed path", async () => {
    // The failure this exists to prevent: Enter while the menu is open sends
    // the prompt with "@cli" in it and the menu vanishes unused.
    render(<Composer workspaceId="ws-1" />);
    const input = screen.getByRole("textbox") as HTMLTextAreaElement;
    type(input, "look at @cli");
    await screen.findByRole("option", { name: /client\.ts/ });

    fireEvent.keyDown(input, { key: "Enter" });

    await waitFor(() => expect(input.value).toBe("look at @src/api/client.ts "));
    expect(sendPrompt).not.toHaveBeenCalled();
  });

  it("still sends on Enter when no menu is open", async () => {
    render(<Composer workspaceId="ws-1" />);
    const input = screen.getByRole("textbox");
    type(input, "just a question");

    fireEvent.keyDown(input, { key: "Enter" });

    await waitFor(() => expect(sendPrompt).toHaveBeenCalled());
  });

  it("moves the highlight with the arrow keys", async () => {
    render(<Composer workspaceId="ws-1" />);
    const input = screen.getByRole("textbox") as HTMLTextAreaElement;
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
    const input = screen.getByRole("textbox") as HTMLTextAreaElement;
    type(input, "look at @cli");
    await screen.findByRole("option", { name: /client\.ts/ });

    fireEvent.keyDown(input, { key: "Escape" });

    await waitFor(() =>
      expect(screen.queryByRole("listbox", { name: /Insert a file/ })).not.toBeInTheDocument(),
    );
    expect(input.value).toBe("look at @cli");
  });

  it("offers graph symbols alongside files once enough is typed", async () => {
    vi.mocked(backend.graphSymbols).mockResolvedValue([
      {
        id: "n1",
        label: "build_loop",
        kind: "code",
        file: "app/agent/factory.py",
        line: 48,
        degree: 9,
      },
    ]);
    render(<Composer workspaceId="ws-1" />);
    type(screen.getByRole("textbox"), "@build");

    const option = await screen.findByRole("option", { name: /build_loop/ });
    fireEvent.click(option);

    await waitFor(() =>
      expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe(
        "@app/agent/factory.py:48 ",
      ),
    );
  });

  it("does not repeat a file as its own graph node", async () => {
    // graphify labels a file's module node with the file name, so the file
    // appeared twice in the menu, indistinguishably.
    vi.mocked(backend.graphSymbols).mockResolvedValue([
      { id: "m", label: "client.ts", kind: "code", file: "src/api/client.ts", line: 1, degree: 3 },
    ]);
    render(<Composer workspaceId="ws-1" />);
    type(screen.getByRole("textbox"), "@client");

    await screen.findByRole("option", { name: /client\.ts/ });
    await waitFor(() => expect(backend.graphSymbols).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.getAllByRole("option")).toHaveLength(1);
  });

  it("does not ask the graph for a one-character query", async () => {
    // A graph query is a subprocess. Firing one on "@s" would run graphify on
    // every keystroke of a path being typed.
    render(<Composer workspaceId="ws-1" />);
    type(screen.getByRole("textbox"), "@s");

    await screen.findByRole("listbox", { name: /Insert a file/ });
    expect(backend.graphSymbols).not.toHaveBeenCalled();
  });

  it("still offers files when the workspace has no graph", async () => {
    vi.mocked(backend.graphSymbols).mockRejectedValue(new Error("no code graph is built"));
    render(<Composer workspaceId="ws-1" />);
    type(screen.getByRole("textbox"), "@client");

    expect(await screen.findByRole("option", { name: /client\.ts/ })).toBeInTheDocument();
  });

  it("offers nothing for an email address", async () => {
    render(<Composer workspaceId="ws-1" />);
    type(screen.getByRole("textbox"), "mail gowtham@example");

    await waitFor(() =>
      expect(screen.queryByRole("listbox", { name: /Insert a file/ })).not.toBeInTheDocument(),
    );
  });
});

/**
 * A file the prompt cannot carry used to be dropped with a note. The library
 * can hold the whole thing, so the refusal offers it instead of ending there.
 */
describe("Composer attachments that do not fit a prompt", () => {
  beforeEach(() => {
    useSession.setState({
      connected: true,
      busy: false,
      stopping: false,
      sendPrompt: vi.fn().mockReturnValue(true),
    });
    useComposer.setState({ draft: "" });
    vi.mocked(backend.addDocument)
      .mockReset()
      .mockResolvedValue({} as never);
  });

  /**
   * A File whose bytes are readable in jsdom, which has no real file reader.
   *
   * `readable` is what the inline path's bounded `slice().text()` returns, and
   * defaults to the whole content. Passing something shorter models the real
   * case the library offer exists for: the prompt can only ever see a prefix.
   */
  function file(name: string, content: string, size?: number, readable = content) {
    const value = new File([content], name, { type: "text/plain" });
    if (size !== undefined) Object.defineProperty(value, "size", { value: size });
    Object.defineProperty(value, "slice", { value: () => ({ text: async () => readable }) });
    Object.defineProperty(value, "arrayBuffer", {
      value: async () => new TextEncoder().encode(content).buffer,
    });
    return value;
  }

  function choose(container: HTMLElement, ...files: File[]) {
    fireEvent.change(container.querySelector('input[type="file"]')!, { target: { files } });
  }

  it("offers the library for a file that cannot be read as prompt text", async () => {
    const { container } = render(<Composer />);
    choose(container, file("logo.png", "\0\0PNG binary"));

    expect(await screen.findByRole("button", { name: /Add to library/ })).toBeInTheDocument();
  });

  it("offers the library for a file too large to fit in a prompt", async () => {
    const { container } = render(<Composer />);
    // Under the inline cap in bytes read, but the file itself is far bigger,
    // so what reaches the model is a fragment of it.
    choose(container, file("handbook.md", "a sentence", 4 * 1024 * 1024));

    expect(await screen.findByRole("button", { name: /Add to library/ })).toBeInTheDocument();
  });

  it("does not offer the library for a file the prompt carried whole", async () => {
    const { container } = render(<Composer />);
    choose(container, file("notes.md", "short enough"));

    await screen.findByText(/1 local text attachment/);
    expect(screen.queryByRole("button", { name: /Add to library/ })).not.toBeInTheDocument();
  });

  it("uploads the whole file, base64 encoded, not the truncated prompt copy", async () => {
    // The inline path reads a bounded prefix and nothing more — that bound is
    // the whole reason the file is being offered here. Handing the library the
    // same fragment would store a document missing most of itself, so the two
    // reads deliberately return different things and only one is correct.
    const whole = "\0PNG" + "payload".repeat(40);
    const { container } = render(<Composer />);
    choose(container, file("logo.png", whole, undefined, whole.slice(0, 8)));
    fireEvent.click(await screen.findByRole("button", { name: /Add to library/ }));

    await waitFor(() =>
      expect(backend.addDocument).toHaveBeenCalledWith(
        expect.objectContaining({ filename: "logo.png", content_base64: btoa(whole) }),
      ),
    );
  });

  it("reports an upload failure instead of appearing to succeed", async () => {
    vi.mocked(backend.addDocument).mockRejectedValue(
      new Error("The document library needs semantic memory"),
    );
    const { container } = render(<Composer />);
    choose(container, file("logo.png", "\0PNG"));
    fireEvent.click(await screen.findByRole("button", { name: /Add to library/ }));

    expect(await screen.findByText(/needs semantic memory/)).toBeInTheDocument();
    // The offer stays: the file has not been stored anywhere yet.
    expect(screen.getByRole("button", { name: /Add to library/ })).toBeInTheDocument();
  });

  it("says when more files were chosen than a prompt can hold", async () => {
    // The old test for this compared the already-capped array against the cap
    // itself, so it could never be true and the message was never shown: five
    // files went in, four came out, and nothing said the fifth was dropped.
    const { container } = render(<Composer />);
    choose(container, ...["a", "b", "c", "d", "e"].map((name) => file(`${name}.md`, "text")));

    expect(await screen.findByText(/Only the first 4 of 5 files/)).toBeInTheDocument();
  });

  it("withdraws the offer once the file is in the library", async () => {
    const { container } = render(<Composer />);
    choose(container, file("logo.png", "\0PNG"));
    fireEvent.click(await screen.findByRole("button", { name: /Add to library/ }));

    // Settle on the outcome before asserting the offer is gone. Polling for
    // the button's absence alone also passes *during* the upload, when it
    // reads "Adding…" and is missing by name for an unrelated reason — which
    // is how a version that never cleared the offer went unnoticed.
    expect(await screen.findByText(/added to the library/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Add to library/ })).not.toBeInTheDocument();
  });
});
