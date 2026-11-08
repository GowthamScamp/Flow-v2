import { LICENSE_TEXT } from "../lib/legal";

/**
 * The End User License Agreement in full, in a box the keyboard can scroll.
 * Shown in Settings -> About and at the end of first-run setup (ADR-055).
 */
export function LicenseText() {
  return (
    <section
      className="legal-text"
      aria-label="License agreement"
      // A long text the keyboard must be able to scroll.
      // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
    >
      <pre>{LICENSE_TEXT}</pre>
    </section>
  );
}
