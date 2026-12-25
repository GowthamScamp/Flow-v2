import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Room that has to grow with the text is measured in rem.
 *
 * Settings offers text up to 200%. The sidebar's width was a share of the
 * window only, so at 125% New task ran past its edge and at 150% a task's name
 * read "Tas…"; in a 900px window the fields of Settings were a scroll to the
 * side. A media query cannot help: it does not see the text size.
 */
const sheet = (name: string) =>
  readFileSync(join(process.cwd(), "src", "styles", name), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

describe("large text", () => {
  it("keeps the sidebar wide enough for what is in it", () => {
    expect(sheet("shell.css")).toMatch(
      /\.app-panels > \[data-panel\]:has\(> \.app-sidebar\) \{\s*min-width: [\d.]+rem;/,
    );
  });

  it("stacks a setting's label and field once they no longer fit side by side", () => {
    const settings = sheet("settings.css");
    const stacked = /@container settings \(max-width: [\d.]+rem\) \{([\s\S]*?)\n\}/.exec(settings);

    expect(settings).toMatch(/\.settings-content \{\s*container: settings \/ inline-size;/);
    expect(stacked?.[1]).toMatch(/\.setting-row,[^{]*\{\s*grid-template-columns: minmax\(0, 1fr\)/);
  });
});
