import { useEffect, useLayoutEffect, useRef, type ReactNode } from "react";
import { useProjects } from "../store/projects";
import { useSession } from "../store/session";
import { FlowLogo } from "./brand/FlowLogo";

/**
 * The window's title bar in the desktop app (ADR-056, the owner's review of
 * 2026-11-08). The shell hides the system bar on Windows and Linux, so there
 * is no second colour and no line between the bar and the app; the system
 * still draws its own minimise, maximise and close buttons over the strip's
 * right end, in the colours reported here. In a browser nothing changes.
 */

/** The strip's height the shell asked for, or 0 where the system bar stays. */
export function titleBarHeight(): number {
  const height = window.flowDesktop?.titleBarHeight;
  return typeof height === "number" && Number.isFinite(height) && height > 0 ? height : 0;
}

/** `rgb(23, 24, 27)` or `#17181b` as `#17181b`; null for anything else. */
export function toHex(color: string): string | null {
  const value = color.trim().toLowerCase();
  if (/^#[0-9a-f]{6}$/.test(value)) return value;
  const match =
    /^rgba?\(\s*(\d{1,3})[\s,]+(\d{1,3})[\s,]+(\d{1,3})(?:[\s,/]+([\d.]+%?))?\s*\)$/.exec(value);
  if (!match) return null;
  const alpha = match[4];
  // A see-through colour would show the window behind the buttons, not the strip.
  if (alpha !== undefined && alpha !== "1" && alpha !== "100%") return null;
  const channels = match.slice(1, 4).map(Number);
  if (channels.some((channel) => channel > 255)) return null;
  return `#${channels.map((channel) => channel.toString(16).padStart(2, "0")).join("")}`;
}

/** The app below the title strip, which is drawn only in the desktop app. */
export function WindowFrame({ children }: { children: ReactNode }) {
  const height = titleBarHeight();

  useLayoutEffect(() => {
    if (!height) return;
    const root = document.documentElement;
    // Fixed surfaces -- dialogs, drawers, the full-screen code map -- start
    // below the strip, so the window can still be moved and closed.
    root.style.setProperty("--window-top", `${height}px`);
    root.classList.add("has-title-bar");
    return () => {
      root.style.removeProperty("--window-top");
      root.classList.remove("has-title-bar");
    };
  }, [height]);

  if (!height) return <>{children}</>;
  return (
    <div className="window-frame">
      <TitleBar />
      <div className="window-body">{children}</div>
    </div>
  );
}

function TitleBar() {
  const sessionId = useSession((state) => state.sessionId);
  const sessionTitle = useSession((state) => state.sessionTitle);
  // Inside a project the strip reads "kaggle / Explain black holes" (B-198).
  const projectId = useSession((state) => state.projectId);
  const projects = useProjects((state) => state.projects);
  const projectName = projectId ? projects?.find((item) => item.id === projectId)?.name : undefined;
  const title =
    sessionId && sessionTitle
      ? projectName
        ? `${projectName} / ${sessionTitle}`
        : sessionTitle
      : null;
  const strip = useRef<HTMLDivElement>(null);

  // The taskbar and Alt+Tab show the window's title too.
  useEffect(() => {
    document.title = title ? `${title} – Flow` : "Flow";
  }, [title]);

  // The system's buttons take the strip's colours, in whatever theme is on.
  useEffect(() => {
    const element = strip.current;
    const report = window.flowDesktop?.setTitleBarColors;
    if (!element || !report) return;
    let last = "";
    const send = () => {
      const style = getComputedStyle(element);
      const color = toHex(style.backgroundColor);
      const symbol = toHex(style.color);
      if (!color || !symbol || `${color}${symbol}` === last) return;
      last = `${color}${symbol}`;
      report(color, symbol);
    };
    send();
    const observer = new MutationObserver(send);
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["class", "data-theme-family", "data-accent", "style"],
    });
    const media = window.matchMedia?.("(prefers-color-scheme: dark)");
    media?.addEventListener("change", send);
    return () => {
      observer.disconnect();
      media?.removeEventListener("change", send);
    };
  }, []);

  return (
    // Hidden from assistive technology: the window's own title carries the
    // same words, and the strip is only somewhere to grab the window.
    <div className="title-bar" ref={strip} aria-hidden="true">
      <span className="title-bar-brand">
        <FlowLogo size={14} />
        Flow
      </span>
      {title && <span className="title-bar-title">{title}</span>}
    </div>
  );
}
