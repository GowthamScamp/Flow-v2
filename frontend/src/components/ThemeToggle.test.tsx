import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useApp } from "../store/app";
import { useTheme } from "../store/theme";
import { ThemeToggle } from "./ThemeToggle";

const original = useApp.getState().saveAppearance;
const saveAppearance = vi.fn(async () => undefined);

beforeEach(() => {
  saveAppearance.mockClear();
  useApp.setState({ saveAppearance });
  useTheme.getState().setTheme("light");
});

afterEach(() => {
  useApp.setState({ saveAppearance: original });
});

describe("ThemeToggle", () => {
  it("cycles the compact toggle through light, dark and back to system", () => {
    // B-027: the compact toggle flipped light and dark only, so a user who
    // touched it could never return to following the system theme.
    render(<ThemeToggle compact />);

    const button = () => screen.getByRole("button", { name: /^Theme:/ });
    expect(button()).toHaveAccessibleName("Theme: Light. Switch to dark");
    fireEvent.click(button());
    expect(button()).toHaveAccessibleName("Theme: Dark. Switch to system");
    fireEvent.click(button());
    expect(button()).toHaveAccessibleName("Theme: System. Switch to light");
    expect(useTheme.getState().theme).toBe("system");
    expect(saveAppearance.mock.calls).toEqual([[{ theme: "dark" }], [{ theme: "system" }]]);
  });

  it("offers all three choices in the full toggle", () => {
    render(<ThemeToggle />);

    fireEvent.click(screen.getByRole("button", { name: "System" }));

    expect(screen.getByRole("button", { name: "System" })).toHaveAttribute("aria-pressed", "true");
    expect(saveAppearance).toHaveBeenCalledWith({ theme: "system" });
  });
});
