import { beforeEach, describe, expect, it } from "vitest";
import { THEME_FAMILIES, useTheme } from "./theme";

describe("theme families", () => {
  beforeEach(() => {
    localStorage.clear();
    delete document.documentElement.dataset.themeFamily;
    useTheme.setState({ family: "friday" });
  });

  it("stamps the family on <html> and persists it", () => {
    useTheme.getState().setFamily("forest");

    expect(document.documentElement.dataset.themeFamily).toBe("forest");
    expect(localStorage.getItem("friday:theme-family")).toBe("forest");
    expect(useTheme.getState().family).toBe("forest");
  });

  it("carries no attribute for the base family, which styles.css already defines", () => {
    useTheme.getState().setFamily("aurora");
    useTheme.getState().setFamily("friday");

    expect(document.documentElement.dataset.themeFamily).toBeUndefined();
  });

  it("keeps light/dark independent of the family", () => {
    useTheme.getState().setFamily("sand");
    useTheme.getState().setTheme("dark");

    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.documentElement.dataset.themeFamily).toBe("sand");
  });

  it("offers exactly the families the stylesheet defines", () => {
    expect(THEME_FAMILIES.map((item) => item.id)).toEqual([
      "friday",
      "aurora",
      "forest",
      "sand",
      "mono",
    ]);
  });
});
