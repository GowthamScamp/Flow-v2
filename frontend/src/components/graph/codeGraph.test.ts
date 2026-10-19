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
import { fenced, fenceLanguage, sliceLines } from "./CodePreview";
import {
  buildLegend,
  directionColor,
  edgeDirection,
  edgeGroupOf,
  mix,
  sizeScale,
  themedHover,
  themedLabel,
  toSvg,
  type GraphTheme,
} from "./graphStyle";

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

describe("churn, changes and connection kinds", () => {
  it("colours churn as a heat scale relative to the busiest node", () => {
    const nodes = [
      node("quiet", { churn: 0 }),
      node("some", { churn: 2 }),
      node("often", { churn: 6 }),
      node("most", { churn: 9 }),
    ];
    const legend = buildLegend(nodes, "churn", theme);
    expect(legend.entries.map((entry) => entry.label)).toEqual([
      "Changed most",
      "Changed often",
      "Changed sometimes",
      "No recent commits",
    ]);
    expect(legend.colorOf(nodes[3])).toBe(theme.danger);
    expect(legend.colorOf(nodes[2])).toBe(theme.warning);
    expect(legend.colorOf(nodes[0])).toBe(theme.faint);
  });

  it("colours what this conversation changed", () => {
    const nodes = [node("a.py", { path: "a.py" }), node("b.py", { path: "b.py" })];
    const legend = buildLegend(nodes, "changed", theme, { changed: new Set(["a.py"]) });
    expect(legend.colorOf(nodes[0])).toBe(theme.accent);
    expect(legend.colorOf(nodes[1])).toBe(theme.faint);
    expect(legend.entries.map((entry) => entry.count)).toEqual([1, 1]);
  });

  it("groups edge kinds the way the legend toggles them", () => {
    expect(edgeGroupOf("extends")).toBe("inherits");
    expect(edgeGroupOf("implements")).toBe("inherits");
    expect(edgeGroupOf("depends")).toBe("depends");
    expect(edgeGroupOf("contains")).toBeNull();
  });
});

describe("code preview", () => {
  const source = Array.from({ length: 500 }, (_, index) => `line ${index + 1}`).join("\n");

  it("shows a symbol's own lines", () => {
    const slice = sliceLines(source, 10, 12);
    expect(slice.text).toBe("line 10\nline 11\nline 12");
    expect([slice.first, slice.last, slice.truncated]).toEqual([10, 12, false]);
  });

  it("cuts a very long symbol and says so", () => {
    const slice = sliceLines(source, 1, 500, 400);
    expect(slice.last).toBe(400);
    expect(slice.truncated).toBe(true);
  });

  it("shows the top of a whole file", () => {
    const slice = sliceLines(source, null, null);
    expect([slice.first, slice.last, slice.truncated, slice.total]).toEqual([1, 120, true, 500]);
    expect(sliceLines("a\r\nb\r\n", null, null)).toMatchObject({ text: "a\nb", truncated: false });
  });

  it("fences code that itself contains fences", () => {
    expect(fenced("x = '```'", "python")).toBe("````python\nx = '```'\n````");
    expect(fenceLanguage("src/app.tsx")).toBe("tsx");
    expect(fenceLanguage("README")).toBe("");
  });
});

describe("the hover label", () => {
  it("draws in the theme's colours, never a white box", () => {
    const dark: GraphTheme = { ...theme, surface: "#101010", text: "#eeeeee" };
    const fills: string[] = [];
    const context = {
      font: "",
      shadowOffsetX: 0,
      shadowOffsetY: 0,
      shadowBlur: 0,
      shadowColor: "",
      set fillStyle(value: string) {
        fills.push(value);
      },
      measureText: () => ({ width: 40 }),
      beginPath: () => undefined,
      moveTo: () => undefined,
      lineTo: () => undefined,
      arc: () => undefined,
      closePath: () => undefined,
      fill: () => undefined,
      fillText: () => undefined,
    } as unknown as CanvasRenderingContext2D;
    const settings = { labelSize: 12, labelWeight: "normal", labelFont: "sans-serif" };
    themedHover(dark)(
      context,
      { x: 0, y: 0, size: 4, label: "app.py", color: "#ff0000" },
      settings as unknown as Parameters<ReturnType<typeof themedHover>>[2],
    );
    expect(fills).not.toContain("#FFF");
    expect(fills[0]).toBe(mix("#101010", "#eeeeee", 0.08));
    expect(fills[fills.length - 1]).toBe("#eeeeee");
  });
});

describe("reading connections", () => {
  it("tells what the node in focus uses from what uses it", () => {
    expect(edgeDirection("a", "b", "a")).toBe("uses");
    expect(edgeDirection("b", "a", "a")).toBe("used-by");
    expect(edgeDirection("b", "c", "a")).toBeNull();
    expect(edgeDirection("a", "b", null)).toBeNull();
  });

  it("gives the two directions two different hues", () => {
    expect(directionColor("uses", theme)).toBe(theme.accent);
    expect(directionColor("used-by", theme)).toBe(theme.warning);
    expect(directionColor("uses", theme)).not.toBe(directionColor("used-by", theme));
  });
});

describe("node labels", () => {
  const settings = { labelSize: 12, labelWeight: "normal", labelFont: "sans-serif" };
  type LabelSettings = Parameters<ReturnType<typeof themedLabel>>[2];

  function draw(data: Record<string, unknown>) {
    const calls: { op: string; text: string; style: string; font: string }[] = [];
    const context = {
      font: "",
      fillStyle: "",
      strokeStyle: "",
      lineWidth: 0,
      lineJoin: "",
      strokeText(text: string) {
        calls.push({ op: "stroke", text, style: this.strokeStyle, font: this.font });
      },
      fillText(text: string) {
        calls.push({ op: "fill", text, style: this.fillStyle, font: this.font });
      },
    };
    themedLabel(theme)(
      context as unknown as CanvasRenderingContext2D,
      { x: 0, y: 0, size: 4, color: "#ff0000", label: null, ...data } as Parameters<
        ReturnType<typeof themedLabel>
      >[1],
      settings as unknown as LabelSettings,
    );
    return calls;
  }

  it("draws a halo in the surface colour under every label", () => {
    const calls = draw({ label: "core.py", kind: "file" });

    expect(calls.map((call) => call.op)).toEqual(["stroke", "fill"]);
    expect(calls[0].style).toBe(theme.surface);
    expect(calls[1].text).toBe("core.py");
  });

  it("sets folders and areas in bold with how many files they hold", () => {
    const calls = draw({ label: "backend", kind: "directory", files: 12 });

    expect(calls[1].text).toBe("backend · 12");
    expect(calls[1].font).toMatch(/^650 13px/);
  });

  it("draws nothing for a node without a label", () => {
    expect(draw({ label: null })).toEqual([]);
  });
});
