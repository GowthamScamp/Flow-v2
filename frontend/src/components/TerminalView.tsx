import { useEffect, useRef, useState } from "react";
import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import { authToken } from "../api/client";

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

/**
 * Your own shell in the workspace folder, on a real terminal (5.10). Loaded
 * only when opened: xterm.js and the socket exist only while this is shown.
 */
export default function TerminalView({ workspaceId }: { workspaceId: string }) {
  const host = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<"connecting" | "open" | "exited" | "error">("connecting");
  const [message, setMessage] = useState("");
  const [generation, setGeneration] = useState(0);

  useEffect(() => {
    const element = host.current;
    if (!element) return;
    setState("connecting");
    setMessage("");
    const terminal = new Terminal({
      cursorBlink: true,
      fontFamily: cssColor("--friday-font-code", "Consolas, monospace"),
      fontSize: 13,
      scrollback: 5_000,
      theme: {
        background: cssColor("--code-ground", "#121419"),
        foreground: cssColor("--code-ink", "#e4e6eb"),
      },
    });
    const fit = new FitAddon();
    terminal.loadAddon(fit);
    terminal.open(element);
    fit.fit();
    let socket: WebSocket | null = null;
    let disposed = false;

    void authToken().then((token) => {
      if (disposed) return;
      const protocols = token ? ["friday.v2", `friday.auth.${token}`] : ["friday.v2"];
      socket = new WebSocket(terminalUrl(workspaceId, terminal.cols, terminal.rows), protocols);
      socket.onopen = () => {
        setState("open");
        terminal.focus();
      };
      socket.onmessage = (event) => {
        let frame: unknown;
        try {
          frame = JSON.parse(String(event.data));
        } catch {
          return;
        }
        if (!frame || typeof frame !== "object") return;
        const { type, data, code } = frame as { type?: string; data?: string; code?: number };
        if (type === "output" && typeof data === "string") terminal.write(data);
        else if (type === "exit") {
          setState("exited");
          setMessage(
            `The shell exited${code !== undefined && code !== null ? ` (code ${code})` : ""}.`,
          );
        } else if (type === "error") {
          setState("error");
          setMessage(String((frame as { message?: string }).message ?? "The terminal failed."));
        }
      };
      socket.onclose = () => {
        setState((current) => (current === "open" ? "exited" : current));
      };
    });

    const input = terminal.onData((data) => {
      if (socket?.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: "input", data }));
      }
    });
    const observer = new ResizeObserver(() => {
      fit.fit();
      if (socket?.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: "resize", cols: terminal.cols, rows: terminal.rows }));
      }
    });
    observer.observe(element);

    return () => {
      disposed = true;
      observer.disconnect();
      input.dispose();
      socket?.close();
      terminal.dispose();
    };
  }, [workspaceId, generation]);

  return (
    <div className="terminal-view">
      {(state === "exited" || state === "error") && (
        <div className="terminal-status" role="status">
          <span>{message || "The terminal closed."}</span>
          <button className="secondary-action" onClick={() => setGeneration((value) => value + 1)}>
            Start a new shell
          </button>
        </div>
      )}
      {state === "connecting" && (
        <p className="terminal-status" role="status">
          Starting a shell…
        </p>
      )}
      <div className="terminal-host" ref={host} aria-label="Terminal" />
    </div>
  );
}
