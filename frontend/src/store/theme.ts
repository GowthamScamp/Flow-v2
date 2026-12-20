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
export type ThemeFamily = "flow" | "classic" | "aurora" | "forest" | "sand" | "mono";
export type ThemeAccent = "default" | "blue" | "violet" | "teal" | "amber" | "rose";

/**
 * The interactive hue, independent of both light/dark and the family.
 *
 * themes.css has carried these five `html[data-accent="..."]` blocks -- and
 * tokens.css a comment about "the Appearance -> accent setting" -- since before
 * there was any way to choose one. Nothing wrote the attribute, so the rules
 * were unreachable. "default" writes no attribute and lets the family's own
 * ramp stand, which is why it is not simply the first hue in the list.
 */
export const THEME_ACCENTS: { id: ThemeAccent; label: string }[] = [
  { id: "default", label: "Family default" },
  { id: "blue", label: "Blue" },
  { id: "violet", label: "Violet" },
  { id: "teal", label: "Teal" },
  { id: "amber", label: "Amber" },
  { id: "rose", label: "Rose" },
];

export const THEME_FAMILIES: { id: ThemeFamily; label: string; blurb: string }[] = [
  { id: "flow", label: "Flow", blurb: "The default: calm off-white, warm charcoal in dark." },
  { id: "classic", label: "Flow classic", blurb: "The 3.0 beta palette, cooler and crisper." },
  { id: "aurora", label: "Aurora", blurb: "Cool blue-violet with higher contrast." },
  { id: "forest", label: "Forest", blurb: "Muted greens, low glare for long sessions." },
  { id: "sand", label: "Sand", blurb: "Warm paper tones, easy on long reading." },
  { id: "mono", label: "Mono", blurb: "Neutral greyscale; accent used sparingly." },
];

const STORAGE_KEY = "flow:theme";
const FAMILY_KEY = "flow:theme-family";
const ACCENT_KEY = "flow:accent";
const media = () => window.matchMedia("(prefers-color-scheme: dark)");

function resolve(theme: Theme): boolean {
  return theme === "system" ? media().matches : theme === "dark";
}

function paint(theme: Theme): void {
  document.documentElement.classList.toggle("dark", resolve(theme));
}

function paintFamily(family: ThemeFamily): void {
  // "flow" is the base ramp declared in styles.css, so it carries no attribute.
  if (family === "flow") delete document.documentElement.dataset.themeFamily;
  else document.documentElement.dataset.themeFamily = family;
}

function paintAccent(accent: ThemeAccent): void {
  // No attribute means the family's own accent ramp applies.
  if (accent === "default") delete document.documentElement.dataset.accent;
  else document.documentElement.dataset.accent = accent;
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
    return THEME_FAMILIES.some((item) => item.id === v) ? (v as ThemeFamily) : "flow";
  } catch {
    return "flow";
  }
}

function storedAccent(): ThemeAccent {
  try {
    const v = localStorage.getItem(ACCENT_KEY);
    return THEME_ACCENTS.some((item) => item.id === v) ? (v as ThemeAccent) : "default";
  } catch {
    return "default";
  }
}

interface ThemeState {
  theme: Theme;
  family: ThemeFamily;
  accent: ThemeAccent;
  setTheme: (theme: Theme) => void;
  setFamily: (family: ThemeFamily) => void;
  setAccent: (accent: ThemeAccent) => void;
  /** Adopt what the backend has persisted, without writing back to it. */
  adopt: (next: { theme: Theme; theme_family: ThemeFamily; accent: ThemeAccent }) => void;
  /** Apply the saved theme/family/accent and follow the OS while on "system". */
  init: () => () => void;
}

export const useTheme = create<ThemeState>((set, get) => ({
  theme: stored(),
  family: storedFamily(),
  accent: storedAccent(),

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

  setAccent: (accent) => {
    try {
      localStorage.setItem(ACCENT_KEY, accent);
    } catch {
      // Best-effort, as above.
    }
    paintAccent(accent);
    set({ accent });
  },

  adopt: ({ theme, theme_family, accent }) => {
    // Called on bootstrap with what the backend holds. It goes through the
    // same setters so localStorage stays in step -- the pre-paint script in
    // index.html reads it before the backend is reachable, so a stale mirror
    // means a visible flash on the next launch.
    get().setTheme(theme);
    get().setFamily(theme_family);
    get().setAccent(accent);
  },

  init: () => {
    paint(get().theme);
    paintFamily(get().family);
    paintAccent(get().accent);
    // Only repaint on OS changes while the user is on "system".
    const onChange = () => {
      if (get().theme === "system") paint("system");
    };
    const mq = media();
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  },
}));
