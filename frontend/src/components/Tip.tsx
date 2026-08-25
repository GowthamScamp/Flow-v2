import * as Tooltip from "@radix-ui/react-tooltip";
import type { ReactElement } from "react";

/**
 * A themed tooltip for chrome that is otherwise unlabelled on screen.
 *
 * `AppProviders` has mounted `Tooltip.Provider` with tuned delays since the
 * shell was built and nothing ever consumed it -- icon controls fell back to
 * the native `title` attribute, which is drawn by the OS, waits about a
 * second, and ignores the theme entirely.
 *
 * The child keeps its own `aria-label`: this replaces `title`, not the
 * accessible name. Radix marks the tooltip content `aria-hidden`, so a
 * screen reader still reads the label rather than hearing it twice.
 *
 * Carries its own `Tooltip.Provider` rather than relying on an ancestor.
 * Radix throws outright when one is missing, so an app-level provider makes
 * every component containing a tip unrenderable without it -- which is a trap
 * for tests and for reuse, and exactly the kind of hidden coupling that only
 * shows up at runtime. The cost is `skipDelayDuration`: moving between two
 * adjacent tips waits out the delay again instead of showing the second
 * instantly.
 */
export function Tip({
  label,
  side = "bottom",
  children,
}: {
  label: string;
  side?: "top" | "right" | "bottom" | "left";
  /** A single focusable control. Radix clones props onto it via asChild. */
  children: ReactElement;
}) {
  return (
    <Tooltip.Provider delayDuration={450}>
      <Tooltip.Root>
        <Tooltip.Trigger asChild>{children}</Tooltip.Trigger>
        <Tooltip.Portal>
          <Tooltip.Content className="tip" side={side} sideOffset={6}>
            {label}
            <Tooltip.Arrow className="tip-arrow" />
          </Tooltip.Content>
        </Tooltip.Portal>
      </Tooltip.Root>
    </Tooltip.Provider>
  );
}
