import { act, fireEvent, render as renderBare, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Bootstrap } from "../api/types";
import { useApp } from "../store/app";
import { useSession } from "../store/session";
import { useShells } from "../store/shells";
import { ConfirmProvider } from "./ConfirmDialog";
import { RuntimePanel } from "./RuntimePanel";
import { endShell } from "./shellSessions";

const shellFocus = vi.hoisted(() => vi.fn());
vi.mock("../api/client", () => ({ authToken: vi.fn(async () => "t0"), backend: {} }));
vi.mock("@xterm/addon-fit", () => ({
  FitAddon: class {
    fit = vi.fn();
  },
}));
vi.mock("@xterm/xterm", () => ({
  /** Enough of xterm to see what was written and to type into it. */
  Terminal: class {
    cols = 80;
    rows = 24;
    options = {};
    private element: HTMLElement | null = null;
    private type: ((data: string) => void) | null = null;
    loadAddon() {}
    focus = shellFocus;
    dispose() {}
    onResize() {}
    onData(listener: (data: string) => void) {
      this.type = listener;
    }
    open(parent: HTMLElement) {
      this.element = document.createElement("pre");
      this.element.addEventListener("click", () => this.type?.("ls\r"));
      parent.append(this.element);
    }
    write(data: string) {
      if (this.element) this.element.textContent += data;
    }
  },
}));

class FakeSocket {
  static readonly OPEN = 1;
  static all: FakeSocket[] = [];
  readyState = 0;
  sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  close = vi.fn(() => {
    this.readyState = 3;
    this.onclose?.();
  });
  constructor(readonly url: string) {
    FakeSocket.all.push(this);
  }
  send(value: string) {
    this.sent.push(value);
  }
  frame(value: unknown) {
    act(() => this.onmessage?.({ data: JSON.stringify(value) }));
  }
  async open() {
    this.readyState = 1;
    await act(async () => this.onopen?.());
  }
}

const render = (ui: Parameters<typeof renderBare>[0]) =>
  renderBare(ui, { wrapper: ConfirmProvider });

describe("RuntimePanel", () => {
  beforeEach(() => useSession.setState({ timeline: [] }));

  it("uses a single tab stop and activates tabs from the keyboard", () => {
    render(<RuntimePanel onClose={vi.fn()} />);
    const terminal = screen.getByRole("tab", { name: "Commands" });
    const problems = screen.getByRole("tab", { name: "Problems" });

    expect(terminal).toHaveAttribute("tabindex", "0");
    expect(problems).toHaveAttribute("tabindex", "-1");
    expect(terminal).toHaveAttribute("aria-controls", "runtime-panel-body");
    expect(problems).toHaveAttribute("aria-controls", "runtime-panel-body");
    terminal.focus();
    fireEvent.keyDown(terminal, { key: "ArrowRight" });

    expect(problems).toHaveFocus();
    expect(problems).toHaveAttribute("aria-selected", "true");
    expect(terminal).toHaveAttribute("tabindex", "-1");
    expect(screen.getByRole("tabpanel")).toHaveAttribute("aria-labelledby", "runtime-tab-problems");
  });

  it("names each command by what was run and says how it ended in a word", () => {
    useSession.setState({
      timeline: [
        {
          kind: "tool",
          id: "t1",
          toolCallId: "c1",
          name: "run_command",
          args: { command: "npm test" },
          status: "ok",
          result: "42 passed",
        },
      ],
    });
    render(<RuntimePanel onClose={vi.fn()} />);
    expect(screen.getByText("npm test")).toBeInTheDocument();
    expect(screen.getByText("Done")).toBeInTheDocument();
    expect(screen.queryByText("ok")).toBeNull();
  });
});

/**
 * The terminal and its socket belonged to the component, so changing the tab or
 * closing the panel ended the user's shell and whatever it was running.
 */
describe("the user's own shell", () => {
  beforeEach(() => {
    FakeSocket.all = [];
    vi.stubGlobal("WebSocket", FakeSocket);
    useSession.setState({ timeline: [] });
  });
  afterEach(() => {
    for (const id of Object.keys(useShells.getState().shells)) act(() => endShell(id));
    vi.unstubAllGlobals();
  });

  const panel = (workspaceId = "w1") => (
    <RuntimePanel onClose={vi.fn()} workspaceId={workspaceId} />
  );

  async function startShell(): Promise<FakeSocket> {
    fireEvent.click(screen.getByRole("tab", { name: /Shell/ }));
    fireEvent.click(screen.getByRole("button", { name: "Open a shell" }));
    await waitFor(() => expect(FakeSocket.all).toHaveLength(1));
    await FakeSocket.all[0].open();
    return FakeSocket.all[0];
  }

  it("shows the agent's command, and leaves the keyboard alone, when it opens by itself", async () => {
    // The panel opens when the agent runs a command. With a shell running it
    // opened on the shell and took the keys of whoever was writing a message.
    const first = render(panel());
    fireEvent.click(screen.getByRole("tab", { name: /Shell/ }));
    fireEvent.click(screen.getByRole("button", { name: "Open a shell" }));
    await waitFor(() => expect(FakeSocket.all).toHaveLength(1));
    await FakeSocket.all[0].open();
    first.unmount();
    shellFocus.mockClear();

    const box = document.body.appendChild(document.createElement("textarea"));
    box.focus();
    act(() =>
      useSession.setState({
        timeline: [
          {
            kind: "tool",
            id: "t1",
            toolCallId: "c1",
            name: "run_command",
            args: { command: "npm test" },
            status: "running",
          },
        ],
      }),
    );
    render(panel());

    expect(screen.getByText("npm test")).toBeInTheDocument();
    // Even on the shell's own tab, keys being typed elsewhere stay there.
    fireEvent.click(screen.getByRole("tab", { name: /Shell/ }));
    await waitFor(() => expect(document.querySelector(".terminal-screen")).not.toBeNull());
    expect(shellFocus).not.toHaveBeenCalled();
    box.remove();
  });

  it("survives another tab and a closed panel, with its output", async () => {
    const first = render(panel());
    const socket = await startShell();
    socket.frame({ type: "output", data: "C:\\repo> " });
    fireEvent.click(screen.getByRole("tab", { name: "Problems" }));
    socket.frame({ type: "output", data: "while away" });
    first.unmount();
    expect(socket.close).not.toHaveBeenCalled();

    // Opened again, the panel comes back on the shell that is still running.
    render(panel());
    expect(await screen.findByText("C:\\repo> while away")).toBeInTheDocument();
    expect(FakeSocket.all).toHaveLength(1);
    fireEvent.click(screen.getByText("C:\\repo> while away"));
    expect(JSON.parse(socket.sent.at(-1)!)).toEqual({ type: "input", data: "ls\r" });
  });

  it("gives each workspace its own shell and starts none unasked", async () => {
    const view = render(panel("w1"));
    const socket = await startShell();
    view.rerender(panel("w2"));
    expect(await screen.findByRole("button", { name: "Open a shell" })).toBeInTheDocument();
    expect(socket.close).not.toHaveBeenCalled();
    expect(FakeSocket.all).toHaveLength(1);
  });

  it("ends only when asked, after a question", async () => {
    render(panel());
    const socket = await startShell();
    fireEvent.click(screen.getByRole("button", { name: "End shell" }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(socket.close).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "End shell" }));
    fireEvent.click(await screen.findByRole("button", { name: "End the shell" }));
    await waitFor(() => expect(socket.close).toHaveBeenCalled());
    expect(await screen.findByRole("button", { name: "Open a shell" })).toBeInTheDocument();
  });

  it("keeps the output of a shell that exited and offers a new one", async () => {
    render(panel());
    const socket = await startShell();
    socket.frame({ type: "output", data: "bye" });
    socket.frame({ type: "exit", code: 0 });
    act(() => socket.close());
    expect(screen.getByRole("status")).toHaveTextContent("The shell exited (code 0).");
    expect(screen.getByText("bye")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Start a new shell" }));
    await waitFor(() => expect(FakeSocket.all).toHaveLength(2));
    expect(screen.queryByText("bye")).toBeNull();
  });

  it("says so when the shell could not be reached, rather than starting for ever", async () => {
    render(panel());
    fireEvent.click(screen.getByRole("tab", { name: /Shell/ }));
    fireEvent.click(screen.getByRole("button", { name: "Open a shell" }));
    await waitFor(() => expect(FakeSocket.all).toHaveLength(1));
    act(() => FakeSocket.all[0].close());
    expect(screen.getByRole("status")).toHaveTextContent("The connection to the shell was lost.");
  });

  it("ends the shell of a workspace that was removed", async () => {
    render(panel());
    const socket = await startShell();
    const bootstrap = { workspaces: [], settings: {} } as unknown as Bootstrap;
    act(() => useApp.setState({ bootstrap }));
    expect(socket.close).toHaveBeenCalled();
    expect(useShells.getState().shells).toEqual({});
    useApp.setState({ bootstrap: null });
  });
});
