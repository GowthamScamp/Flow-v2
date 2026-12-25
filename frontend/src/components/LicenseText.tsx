import { LICENSE_TEXT } from "../lib/legal";

/**
 * Flow's MIT License in full, in a box the keyboard can scroll. Shown in
 * Settings -> About and at the end of first-run setup.
 */
export function LicenseText() {
  return (
    <section
      className="legal-text"
      aria-label="License text"
      // A long text the keyboard must be able to scroll.
      // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
    >
      <pre>{LICENSE_TEXT}</pre>
    </section>
  );
}
