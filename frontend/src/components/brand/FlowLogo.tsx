import type { SVGProps } from "react";

interface FlowLogoProps extends Omit<SVGProps<SVGSVGElement>, "width" | "height"> {
  size?: number;
}

/** One wave: a full period about the centre line `y`, as in the app icon. */
const wave = (y: number) =>
  `M7.5 ${y}C10.65 ${y - 3} 12.86 ${y - 3} 16 ${y}S21.36 ${y + 3} 24.5 ${y}`;

/**
 * The Flow mark: three waves running left to right -- work that flows.
 *
 * Drawn in a single colour (`currentColor`) so it inherits the active theme
 * family and accent; the outer waves are softer, like the icon's. The packaged
 * application icon repeats this geometry in brand colours; both come from
 * `desktop/scripts/generate-icons.py`.
 */
export function FlowLogo({ size = 32, className = "", ...props }: FlowLogoProps) {
  return (
    <svg
      aria-hidden="true"
      className={`flow-logo ${className}`.trim()}
      fill="none"
      height={size}
      viewBox="0 0 32 32"
      width={size}
      {...props}
    >
      <path
        d={wave(11.5)}
        opacity="0.55"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="2.2"
      />
      <path d={wave(16)} stroke="currentColor" strokeLinecap="round" strokeWidth="2.2" />
      <path
        d={wave(20.5)}
        opacity="0.7"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="2.2"
      />
    </svg>
  );
}
