// Theme: light / dark / system plus a theme family, persisted across reloads.
//
// Tailwind is configured with darkMode: "class", so light/dark keys off a
// single `dark` class on <html>. "system" follows the OS and keeps following it
// live — a user who changes their OS theme mid-session sees the app follow.
//
// The family is orthogonal: it stamps `data-theme-family` on <html>, which
// styles/themes.css maps to a full surface/text ramp for both light and dark.

import { create } from "zustand";

export type Theme = "light" | "dark" | "system";
export type ThemeFamily = "friday" | "aurora" | "forest" | "sand" | "mono";

export const THEME_FAMILIES: { id: ThemeFamily; label: string; blurb: string }[] = [
  { id: "friday", label: "open Friday", blurb: "The default neutral workbench palette." },
  { id: "aurora", label: "Aurora", blurb: "Cool blue-violet with higher contrast." },
  { id: "forest", label: "Forest", blurb: "Muted greens, low glare for long sessions." },
  { id: "sand", label: "Sand", blurb: "Warm paper tones, easy on long reading." },
  { id: "mono", label: "Mono", blurb: "Neutral greyscale; accent used sparingly." },
];

const STORAGE_KEY = "friday:theme";
const FAMILY_KEY = "friday:theme-family";
const media = () => window.matchMedia("(prefers-color-scheme: dark)");

function resolve(theme: Theme): boolean {
  return theme === "system" ? media().matches : theme === "dark";
}

function paint(theme: Theme): void {
  document.documentElement.classList.toggle("dark", resolve(theme));
}

function paintFamily(family: ThemeFamily): void {
  // "friday" is the base ramp declared in styles.css, so it carries no attribute.
  if (family === "friday") delete document.documentElement.dataset.themeFamily;
  else document.documentElement.dataset.themeFamily = family;
}

function stored(): Theme {
  try {
    const v = localStorage.getItem(STORAGE_KEY);
    return v === "light" || v === "dark" || v === "system" ? v : "system";
  } catch {
    return "system";
  }
}

function storedFamily(): ThemeFamily {
  try {
    const v = localStorage.getItem(FAMILY_KEY);
    return THEME_FAMILIES.some((item) => item.id === v) ? (v as ThemeFamily) : "friday";
  } catch {
    return "friday";
  }
}

interface ThemeState {
  theme: Theme;
  family: ThemeFamily;
  setTheme: (theme: Theme) => void;
  setFamily: (family: ThemeFamily) => void;
  /** Apply the saved theme/family and start following the OS while on "system". */
  init: () => () => void;
}

export const useTheme = create<ThemeState>((set, get) => ({
  theme: stored(),
  family: storedFamily(),

  setTheme: (theme) => {
    try {
      localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      // Theme persistence is best-effort; painting the current window is not.
    }
    paint(theme);
    set({ theme });
  },

  setFamily: (family) => {
    try {
      localStorage.setItem(FAMILY_KEY, family);
    } catch {
      // Best-effort, as above.
    }
    paintFamily(family);
    set({ family });
  },

  init: () => {
    paint(get().theme);
    paintFamily(get().family);
    // Only repaint on OS changes while the user is on "system".
    const onChange = () => {
      if (get().theme === "system") paint("system");
    };
    const mq = media();
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  },
}));
