import { useLayoutEffect, type RefObject } from "react";

/**
 * Publish the width of one scrollbar gutter of `scroller` as `--scroll-gutter`
 * on `host`.
 *
 * The transcript reserves a gutter on both sides (`scrollbar-gutter: stable
 * both-edges`) so it never jumps when its scrollbar comes and goes; the chat
 * box below has no scrollbar, and adds this to its own side padding so the
 * answer column and the chat box share both edges at every width (the owner's
 * review, 2026-11-08). Overlay scrollbars measure 0, which is also right.
 */
export function useScrollGutter(
  scroller: RefObject<HTMLElement | null>,
  host: RefObject<HTMLElement | null>,
): void {
  useLayoutEffect(() => {
    const element = scroller.current;
    const target = host.current;
    if (!element || !target) return;
    const publish = () => {
      // Both gutters are outside clientWidth; the scroller has no border.
      const gutter = Math.max(0, (element.offsetWidth - element.clientWidth) / 2);
      target.style.setProperty("--scroll-gutter", `${gutter}px`);
    };
    publish();
    if (typeof ResizeObserver === "undefined") return;
    // A zoom or display change resizes the scrollbar, and resizes the box too.
    const observer = new ResizeObserver(publish);
    observer.observe(element);
    return () => observer.disconnect();
  }, [scroller, host]);
}
