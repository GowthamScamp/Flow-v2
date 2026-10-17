import { describe, expect, it } from "vitest";
import type { CodeGraphViewNode } from "../../api/types";
import {
  computeLayout,
  hashUnit,
  hierarchyLayout,
  radialLayout,
  seedPositions,
  type LayoutRequest,
} from "./codeGraphLayout";
import { buildLegend, mix, sizeScale, toSvg, type GraphTheme } from "./graphStyle";

const theme: GraphTheme = {
  palette: ["#111111", "#222222", "#333333", "#444444", "#555555", "#666666", "#777777", "#888888"],
  line: "#cccccc",
  text: "#000000",
  faint: "#999999",
  accent: "#0000ff",
  danger: "#ff0000",
  warning: "#ffaa00",
  success: "#00aa00",
  surface: "#ffffff",
};

function node(id: string, over: Partial<CodeGraphViewNode> = {}): CodeGraphViewNode {
  return {
    id,
    label: id,
    kind: "file",
    path: id,
    line: null,
    language: "python",
    directory: "app",
    community: 0,
    degree: 1,
    rank: 0,
    loc: 0,
    churn: 0,
    test: false,
    ...over,
  };
}

const chain: LayoutRequest = {
  nodes: ["a", "b", "c", "d"].map((id, index) => ({ id, group: index % 2, size: 1 })),
  edges: [
    { source: "a", target: "b", weight: 1 },
    { source: "b", target: "c", weight: 1 },
    { source: "c", target: "d", weight: 1 },
  ],
  mode: "force",
};

describe("layouts", () => {
  it("places every node at a finite position", () => {
    for (const mode of ["force", "hierarchy", "radial"] as const) {
      const positions = computeLayout({ ...chain, mode, center: "b" });
      expect(Object.keys(positions).sort()).toEqual(["a", "b", "c", "d"]);
      for (const point of Object.values(positions)) {
        expect(Number.isFinite(point.x) && Number.isFinite(point.y)).toBe(true);
      }
    }
  });

  it("is deterministic for the same input", () => {
    expect(computeLayout(chain)).toEqual(computeLayout(chain));
    expect(hashUnit("x")).toBe(hashUnit("x"));
  });

  it("keeps known positions when seeding a refresh", () => {
    const seeded = seedPositions(chain.nodes, { a: { x: 5, y: 7 } });
    expect(seeded.a).toEqual({ x: 5, y: 7 });
  });

  it("orders a hierarchy along the edges", () => {
    const positions = hierarchyLayout({ ...chain, mode: "hierarchy" });
    expect(positions.a.x).toBeLessThan(positions.b.x);
    expect(positions.b.x).toBeLessThan(positions.c.x);
  });

  it("rings a radial layout by hop distance", () => {
    const positions = radialLayout({ ...chain, mode: "radial", center: "b" });
    const distance = (id: string) => Math.hypot(positions[id].x, positions[id].y);
    expect(distance("b")).toBe(0);
    expect(distance("a")).toBeCloseTo(distance("c"));
    expect(distance("d")).toBeGreaterThan(distance("c"));
  });
});

describe("graph style", () => {
  it("gives the commonest groups their own colour and pools the rest", () => {
    const nodes = Array.from({ length: 12 }, (_, index) =>
      node(`n${index}`, { community: index < 4 ? 0 : index }),
    );
    const { entries, colorOf } = buildLegend(nodes, "community", theme);
    expect(entries).toHaveLength(8);
    expect(entries[0]).toMatchObject({ key: "c0", count: 4, label: "app" });
    expect(entries[7].label).toMatch(/^Other \(\d+\)$/);
    expect(colorOf(nodes[0])).toBe(theme.palette[0]);
  });

  it("colours external packages as faint", () => {
    const { colorOf } = buildLegend(
      [node("pkg:react", { kind: "package", directory: null, language: null })],
      "directory",
      theme,
    );
    expect(colorOf(node("pkg:react", { kind: "package" }))).toBe(theme.faint);
  });

  it("scales size with the chosen measure", () => {
    const small = node("s", { degree: 1 });
    const big = node("b", { degree: 100 });
    const size = sizeScale([small, big], "degree");
    expect(size(big)).toBeGreaterThan(size(small));
  });

  it("mixes colours for WebGL, which has no color-mix", () => {
    expect(mix("#000000", "#ffffff", 0.5)).toBe("rgb(128, 128, 128)");
    expect(mix("var(--x)", "#ffffff", 0.5)).toBe("var(--x)");
  });

  it("exports an escaped standalone SVG", () => {
    const svg = toSvg(
      [
        { id: "a", label: "<a & b>", x: 0, y: 0, size: 4, color: "#111111" },
        { id: "b", label: "b", x: 10, y: 10, size: 4, color: "#222222" },
      ],
      [{ source: "a", target: "b" }],
      theme,
    );
    expect(svg.startsWith("<svg")).toBe(true);
    expect(svg).toContain("&#60;a &#38; b&#62;");
    expect(svg).toContain("<line");
    expect(
      new DOMParser().parseFromString(svg, "image/svg+xml").querySelector("parsererror"),
    ).toBeNull();
  });
});
