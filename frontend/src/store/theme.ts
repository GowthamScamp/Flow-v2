// Theme: light / dark / system, persisted across reloads.
//
// Tailwind is configured with darkMode: "class", so the whole app keys off a
// single `dark` class on <html>. "system" follows the OS and keeps following it
// live — a user who changes their OS theme mid-session sees the app follow.

import { create } from "zustand";

export type Theme = "light" | "dark" | "system";

const STORAGE_KEY = "orion:theme";
const media = () => window.matchMedia("(prefers-color-scheme: dark)");

function resolve(theme: Theme): boolean {
  return theme === "system" ? media().matches : theme === "dark";
}

function paint(theme: Theme): void {
  document.documentElement.classList.toggle("dark", resolve(theme));
}

function stored(): Theme {
  try {
    const v = localStorage.getItem(STORAGE_KEY);
    return v === "light" || v === "dark" || v === "system" ? v : "system";
  } catch {
    return "system";
  }
}

interface ThemeState {
  theme: Theme;
  setTheme: (theme: Theme) => void;
  /** Apply the saved theme and start following the OS while on "system". */
  init: () => () => void;
}

export const useTheme = create<ThemeState>((set, get) => ({
  theme: stored(),

  setTheme: (theme) => {
    try {
      localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      // Theme persistence is best-effort; painting the current window is not.
    }
    paint(theme);
    set({ theme });
  },

  init: () => {
    paint(get().theme);
    // Only repaint on OS changes while the user is on "system".
    const onChange = () => {
      if (get().theme === "system") paint("system");
    };
    const mq = media();
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  },
}));
