import type { KeyboardEvent } from "react";

/**
 * Implement the automatic-activation keyboard pattern for a horizontal tablist.
 * The individual tab's click handler remains the single source of selection
 * state; keyboard navigation only chooses and activates the adjacent DOM tab.
 */
export function handleTabKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;

  const tablist = event.currentTarget.closest<HTMLElement>('[role="tablist"]');
  if (!tablist) return;
  const tabs = Array.from(
    tablist.querySelectorAll<HTMLButtonElement>('[role="tab"]:not(:disabled)'),
  );
  const current = tabs.indexOf(event.currentTarget);
  if (current < 0 || tabs.length === 0) return;

  event.preventDefault();
  let next = current;
  if (event.key === "ArrowRight") next = (current + 1) % tabs.length;
  if (event.key === "ArrowLeft") next = (current - 1 + tabs.length) % tabs.length;
  if (event.key === "Home") next = 0;
  if (event.key === "End") next = tabs.length - 1;

  tabs[next].focus();
  tabs[next].click();
}
