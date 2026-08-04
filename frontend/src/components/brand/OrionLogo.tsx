import type { SVGProps } from "react";

interface OrionLogoProps extends Omit<SVGProps<SVGSVGElement>, "width" | "height"> {
  size?: number;
}

/**
 * Orion's original vector mark: an orbit/compass ring crossed by the three
 * aligned stars of Orion's Belt. It intentionally remains legible in one color.
 */
export function OrionLogo({ size = 32, className = "", ...props }: OrionLogoProps) {
  return (
    <svg
      aria-hidden="true"
      className={`orion-logo ${className}`.trim()}
      fill="none"
      height={size}
      viewBox="0 0 32 32"
      width={size}
      {...props}
    >
      <path
        d="M25.7 10.25A11.2 11.2 0 1 1 20.9 5.9"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="2.2"
      />
      <path
        d="m20.3 4.15 6.25 1.25-3.9 5.05-2.35-6.3Z"
        fill="currentColor"
      />
      <path
        d="m8.2 18.65 6.5-3.45 4.15 1.95 5.15-3.4"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.55"
      />
      <circle cx="9.15" cy="18.15" fill="currentColor" r="1.85" />
      <circle cx="14.75" cy="15.2" fill="currentColor" r="1.85" />
      <circle cx="19.05" cy="17.05" fill="currentColor" r="1.85" />
      <circle cx="24.05" cy="13.7" fill="currentColor" r="1.25" />
    </svg>
  );
}
