import type { SVGProps } from "react";

interface FridayLogoProps extends Omit<SVGProps<SVGSVGElement>, "width" | "height"> {
  size?: number;
}

/**
 * The open Friday mark: an "F" inside a rounded frame that is deliberately left
 * open at the top-right, with a spark sitting in the gap — "open" made literal.
 *
 * Drawn in a single colour (`currentColor`) so it inherits the active theme
 * family and accent. The packaged application icon repeats this geometry in
 * brand colours; both come from `desktop/scripts/generate_icons.py`.
 */
export function FridayLogo({ size = 32, className = "", ...props }: FridayLogoProps) {
  return (
    <svg
      aria-hidden="true"
      className={`friday-logo ${className}`.trim()}
      fill="none"
      height={size}
      viewBox="0 0 32 32"
      width={size}
      {...props}
    >
      {/* Open frame: full rounded square minus its top-right corner. */}
      <path
        d="M18.8 6.5H10.6A4.1 4.1 0 0 0 6.5 10.6v10.8a4.1 4.1 0 0 0 4.1 4.1h10.8a4.1 4.1 0 0 0 4.1-4.1v-9.1"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.7"
      />
      {/* The F. */}
      <path
        d="M12.9 21.6V12.3h6"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2.3"
      />
      <path
        d="M12.9 16.7h4.2"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="2.3"
      />
      {/* Spark in the gap. */}
      <circle cx="25.1" cy="7.6" fill="currentColor" r="2.4" />
    </svg>
  );
}
