import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import { authToken } from "../api/client";
import { useApp } from "../store/app";
import { noteShell, useShells } from "../store/shells";

/**
 * The user's own shell, one per workspace, kept while Flow is open.
 *
 * The terminal and its socket used to belong to the component that drew them, so
 * choosing another tab, closing the panel or opening a task in another folder
 * ended the shell, and whatever was running in it, without a word. Now the panel
 * only borrows the terminal's element. A shell ends when it exits, when the user
 * ends it, when its workspace is removed, or with the window (the socket closes,
 * and the server stops the process).
 */
interface ShellSession {
  terminal: Terminal;
  fit: FitAddon;
  /** xterm draws in here; it moves in and out of the page with the panel. */
  element: HTMLDivElement;
  socket: WebSocket | null;
  ended: boolean;
}

const sessions = new Map<string, ShellSession>();

function terminalUrl(workspaceId: string, cols: number, rows: number): string {
  const query = new URLSearchParams({
    workspace_id: workspaceId,
    cols: String(cols),
    rows: String(rows),
  });
  const configured = import.meta.env.VITE_WS_URL as string | undefined;
  if (configured) return `${configured.replace(/\/$/, "")}/api/v2/terminal?${query}`;
  const proto = location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${location.host}/api/v2/terminal?${query}`;
}

function cssColor(name: string, fallback: string): string {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

function theme() {
  return {
    background: cssColor("--terminal-ground", "#1f1e1d"),
    foreground: cssColor("--terminal-ink", "#faf9f5"),
    cursor: cssColor("--terminal-ink", "#faf9f5"),
  };
}

/**
 * Give the shell the keyboard, unless something else is being typed in. The
 * panel can open by itself while a message is written, and taking the keys then
 * sent the rest of that sentence, and its Enter, to the shell.
 */
function focusShell(session: ShellSession): void {
  const active = document.activeElement;
  const elsewhere =
    active instanceof HTMLElement &&
    !session.element.contains(active) &&
    active.matches("input, textarea, select, [contenteditable='true']");
  if (!elsewhere) session.terminal.focus();
}

function send(session: ShellSession, frame: Record<string, unknown>): void {
  if (session.socket?.readyState === WebSocket.OPEN) session.socket.send(JSON.stringify(frame));
}

function connect(workspaceId: string, session: ShellSession): void {
  const report = (state: "open" | "exited" | "error", message = "") => {
    if (session.ended) return;
    if (state !== "open") session.ended = true;
    noteShell(workspaceId, { state, message });
  };
  void authToken().then((token) => {
    // Ended while the token was on its way: open nothing.
    if (session.ended) return;
    const protocols = token ? ["flow.v2", `flow.auth.${token}`] : ["flow.v2"];
    const { cols, rows } = session.terminal;
    const socket = new WebSocket(terminalUrl(workspaceId, cols, rows), protocols);
    session.socket = socket;
    socket.onopen = () => {
      report("open");
      // The panel may have been resized while the socket was opening.
      send(session, { type: "resize", cols: session.terminal.cols, rows: session.terminal.rows });
      focusShell(session);
    };
    socket.onmessage = (event) => {
      let frame: unknown;
      try {
        frame = JSON.parse(String(event.data));
      } catch {
        return;
      }
      if (!frame || typeof frame !== "object") return;
      const { type, data, code, message } = frame as {
        type?: string;
        data?: string;
        code?: number | null;
        message?: string;
      };
      if (type === "output" && typeof data === "string") session.terminal.write(data);
      else if (type === "exit") {
        report("exited", `The shell exited${typeof code === "number" ? ` (code ${code})` : ""}.`);
      } else if (type === "error") {
        report("error", message ?? "The terminal failed.");
      }
    };
    // After an exit or an error this changes nothing. Before one, the backend
    // went away or refused the connection, and "Starting a shell…" must not stay.
    socket.onclose = () => report("error", "The connection to the shell was lost.");
  });
}

function start(workspaceId: string): ShellSession {
  const terminal = new Terminal({
    cursorBlink: true,
    fontFamily: cssColor("--flow-font-code", "Consolas, monospace"),
    fontSize: 13,
    scrollback: 5_000,
    theme: theme(),
  });
  const fit = new FitAddon();
  terminal.loadAddon(fit);
  const element = document.createElement("div");
  element.className = "terminal-screen";
  const session: ShellSession = { terminal, fit, element, socket: null, ended: false };
  sessions.set(workspaceId, session);
  terminal.onData((data) => send(session, { type: "input", data }));
  terminal.onResize(({ cols, rows }) => send(session, { type: "resize", cols, rows }));
  noteShell(workspaceId, { state: "connecting", message: "" });
  return session;
}

/** Stop a shell and forget its terminal. */
export function endShell(workspaceId: string): void {
  const session = sessions.get(workspaceId);
  sessions.delete(workspaceId);
  noteShell(workspaceId, null);
  if (!session) return;
  session.ended = true;
  session.socket?.close();
  session.element.remove();
  session.terminal.dispose();
}

/**
 * Show a workspace's shell inside `host`, starting one if there is none.
 * Returns the function that takes it out again and leaves it running.
 */
export function attachShell(workspaceId: string, host: HTMLElement): () => void {
  const existing = sessions.get(workspaceId);
  const session = existing ?? start(workspaceId);
  const { terminal, fit, element } = session;
  host.append(element);
  if (!existing) terminal.open(element);

  const resize = () => {
    // Not laid out (or hidden): fitting to nothing would leave a shell one
    // column wide.
    if (host.clientWidth > 0 && host.clientHeight > 0) fit.fit();
  };
  resize();
  if (!existing) connect(workspaceId, session);
  else if (!session.ended) focusShell(session);

  const observer = new ResizeObserver(resize);
  observer.observe(host);
  const repaint = new MutationObserver(() => {
    terminal.options.theme = theme();
  });
  terminal.options.theme = theme();
  repaint.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["class", "data-theme-family", "data-accent"],
  });
  return () => {
    observer.disconnect();
    repaint.disconnect();
    element.remove();
  };
}

// A shell in a workspace that was removed has no panel left to end it from.
useApp.subscribe((state, previous) => {
  if (state.bootstrap === previous.bootstrap || !state.bootstrap) return;
  const known = new Set(state.bootstrap.workspaces.map((item) => item.id));
  for (const id of Object.keys(useShells.getState().shells)) if (!known.has(id)) endShell(id);
});
