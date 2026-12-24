import { beforeEach, describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { THEME_ACCENTS, THEME_FAMILIES, useTheme } from "./theme";

describe("theme families", () => {
  beforeEach(() => {
    localStorage.clear();
    delete document.documentElement.dataset.themeFamily;
    delete document.documentElement.dataset.accent;
    useTheme.setState({ family: "flow", accent: "default" });
  });

  it("stamps the family on <html> and persists it", () => {
    useTheme.getState().setFamily("forest");

    expect(document.documentElement.dataset.themeFamily).toBe("forest");
    expect(localStorage.getItem("flow:theme-family")).toBe("forest");
    expect(useTheme.getState().family).toBe("forest");
  });

  it("carries no attribute for the base family, which styles.css already defines", () => {
    useTheme.getState().setFamily("aurora");
    useTheme.getState().setFamily("flow");

    expect(document.documentElement.dataset.themeFamily).toBeUndefined();
  });

  it("keeps light/dark independent of the family", () => {
    useTheme.getState().setFamily("sand");
    useTheme.getState().setTheme("dark");

    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.documentElement.dataset.themeFamily).toBe("sand");
  });

  it("offers exactly the families the stylesheet defines", () => {
    const families = THEME_FAMILIES.map((item) => item.id);
    expect(families).toEqual(["flow", "classic", "aurora", "forest", "sand", "mono"]);
    // Read from the stylesheet itself: a family offered without a block there
    // looks like the one before it, and one with a block but no entry is lost.
    const css = readFileSync(join(process.cwd(), "src", "styles", "themes.css"), "utf8");
    const declared = [...css.matchAll(/^\[data-theme-family="(\w+)"\] \{/gm)].map(
      (match) => match[1],
    );
    expect([...declared].sort()).toEqual([...families].sort());
  });
});

describe("accent", () => {
  beforeEach(() => {
    localStorage.clear();
    delete document.documentElement.dataset.accent;
    useTheme.setState({ accent: "default" });
  });

  it("stamps the accent on <html> and persists it", () => {
    useTheme.getState().setAccent("teal");

    expect(document.documentElement.dataset.accent).toBe("teal");
    expect(localStorage.getItem("flow:accent")).toBe("teal");
  });

  it("carries no attribute for the family default", () => {
    useTheme.getState().setAccent("rose");
    useTheme.getState().setAccent("default");

    expect(document.documentElement.dataset.accent).toBeUndefined();
  });

  it("stays independent of the family", () => {
    useTheme.getState().setFamily("forest");
    useTheme.getState().setAccent("violet");

    expect(document.documentElement.dataset.themeFamily).toBe("forest");
    expect(document.documentElement.dataset.accent).toBe("violet");
  });

  it("offers exactly the accents the stylesheet defines", () => {
    // themes.css carried these five blocks, and tokens.css a comment about
    // "the Appearance -> accent setting", long before anything could write
    // data-accent. This pins the picker to the rules that actually exist.
    const css = readFileSync(join(process.cwd(), "src", "styles", "themes.css"), "utf8");
    const declared = [...css.matchAll(/\[data-accent="(\w+)"\]/g)].map((match) => match[1]);

    expect([...new Set(declared)].sort()).toEqual(
      THEME_ACCENTS.filter((item) => item.id !== "default")
        .map((item) => item.id)
        .sort(),
    );
  });
});

describe("adopt", () => {
  it("applies every axis the backend persisted", () => {
    useTheme.getState().adopt({
      theme: "dark",
      theme_family: "sand",
      accent: "amber",
    });

    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.documentElement.dataset.themeFamily).toBe("sand");
    expect(document.documentElement.dataset.accent).toBe("amber");
    // The mirror has to move too: index.html reads it before first paint, so
    // a stale value is a visible flash on the next launch.
    expect(localStorage.getItem("flow:theme-family")).toBe("sand");
    expect(localStorage.getItem("flow:accent")).toBe("amber");
  });
});
