import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { Tip } from "../Tip";

type Variant = "primary" | "secondary" | "ghost" | "danger";

const VARIANT_CLASS: Record<Variant, string> = {
  primary: "primary-action",
  secondary: "secondary-action",
  ghost: "quiet-action",
  danger: "confirm-danger",
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  /** Leading icon, rendered decoratively. */
  icon?: ReactNode;
  busy?: boolean;
}

/** The one button: variants map onto the existing, themed action classes. */
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "secondary", icon, busy = false, className, children, disabled, type, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type ?? "button"}
      className={[VARIANT_CLASS[variant], "ui-button", className].filter(Boolean).join(" ")}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      {...rest}
    >
      {icon && (
        <span className="ui-button-icon" aria-hidden>
          {icon}
        </span>
      )}
      {children}
    </button>
  );
});

export interface IconButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> {
  /** Required: an icon-only control must say what it does. */
  label: string;
  icon: ReactNode;
  /** Show the label as a tooltip (default true). */
  tooltip?: boolean;
  pressed?: boolean;
}

/** Icon-only button with a mandatory accessible name and an optional tooltip. */
export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { label, icon, tooltip = true, pressed, className, type, ...rest },
  ref,
) {
  const button = (
    <button
      ref={ref}
      type={type ?? "button"}
      className={["icon-button", pressed ? "active" : "", className].filter(Boolean).join(" ")}
      aria-label={label}
      aria-pressed={pressed}
      {...rest}
    >
      {icon}
    </button>
  );
  return tooltip ? <Tip label={label}>{button}</Tip> : button;
});
