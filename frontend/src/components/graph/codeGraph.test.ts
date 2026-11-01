import { createNormalizationFunction, graphExtent } from "sigma/utils";
import Graph from "graphology";
import { describe, expect, it } from "vitest";
import type { CodeGraphImpact, CodeGraphViewNode } from "../../api/types";
import {
  computeLayout,
  hashUnit,
  hierarchyLayout,
  seedPositions,
  separateLabels,
  type LayoutRequest,
} from "./codeGraphLayout";
import { fenced, fenceLanguage, sliceLines } from "./CodePreview";
import {
  buildLegend,
  directionColor,
  edgeDirection,
  edgeFade,
  edgeGroupOf,
  framedPosition,
  inView,
  mix,
  shortLabel,
  sizeScale,
  themedHover,
  themedLabel,
  type GraphTheme,
} from "./graphStyle";
import { dependentsByFolder, impactPrompt, pathsFromGitStatus } from "./impact";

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
    for (const mode of ["force", "hierarchy"] as const) {
      const positions = computeLayout({ ...chain, mode });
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

  it("sizes a node by how connected it is", () => {
    const small = node("s", { degree: 1 });
    const big = node("b", { degree: 100 });
    const size = sizeScale([small, big]);
    expect(size(big)).toBeGreaterThan(size(small));
  });

  it("mixes colours for WebGL, which has no color-mix", () => {
    expect(mix("#000000", "#ffffff", 0.5)).toBe("rgb(128, 128, 128)");
    expect(mix("var(--x)", "#ffffff", 0.5)).toBe("var(--x)");
  });
});

describe("connection kinds", () => {
  it("colours the top folder at every level below areas", () => {
    const { entries, colorOf } = buildLegend(
      [node("a", { directory: "app/core" }), node("b", { directory: "tests" })],
      "directory",
      theme,
    );
    expect(entries.map((entry) => entry.label).sort()).toEqual(["app", "tests"]);
    expect(colorOf(node("c", { directory: "app/ui" }))).toBe(
      colorOf(node("a", { directory: "app" })),
    );
  });

  it("groups edge kinds the way the legend names them", () => {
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

describe("centring on a node", () => {
  const points = [
    { x: -500, y: 20 },
    { x: 300, y: -614 },
    { x: -42, y: 100 },
  ];

  it("finds the node where Sigma draws it", () => {
    const graph = new Graph();
    points.forEach((point, index) => graph.addNode(String(index), point));
    const sigmas = createNormalizationFunction(graphExtent(graph));
    for (const point of points) {
      const expected = sigmas({ ...point });
      const found = framedPosition(point, points);
      expect(found?.x).toBeCloseTo(expected.x, 10);
      expect(found?.y).toBeCloseTo(expected.y, 10);
    }
  });

  it("never sends the camera outside the map", () => {
    // B-146: the raw coordinates (-42, -614) took the whole map off screen.
    for (const point of points) {
      const found = framedPosition(point, points);
      expect(found?.x).toBeGreaterThanOrEqual(0);
      expect(found?.x).toBeLessThanOrEqual(1);
      expect(found?.y).toBeGreaterThanOrEqual(0);
      expect(found?.y).toBeLessThanOrEqual(1);
    }
  });

  it("knows when a node has been dragged off the canvas", () => {
    const size = { width: 400, height: 300 };
    expect(inView({ x: 200, y: 150 }, size)).toBe(true);
    expect(inView({ x: 0, y: 300 }, size)).toBe(true);
    expect(inView({ x: -1, y: 150 }, size)).toBe(false);
    expect(inView({ x: 200, y: 301 }, size)).toBe(false);
  });

  it("handles one node, and refuses what is not a number", () => {
    expect(framedPosition({ x: 7, y: 7 }, [{ x: 7, y: 7 }])).toEqual({ x: 0.5, y: 0.5 });
    expect(framedPosition({ x: Number.NaN, y: 0 }, [{ x: 0, y: 0 }])).toBeNull();
  });
});

describe("drawing a large map so it can be read", () => {
  it("sizes a folder by the files it holds, not its links", () => {
    const folder = (id: string, size: number): CodeGraphViewNode =>
      ({ id, kind: "directory", degree: 0, size, rank: 0 }) as unknown as CodeGraphViewNode;
    const big = folder("dir:frontend", 221);
    const small = folder("dir:scripts", 9);
    const scale = sizeScale([big, small]);
    expect(scale(big)).toBeGreaterThan(scale(small) * 1.5);
  });

  it("shortens a long area name and keeps what tells it apart", () => {
    expect(shortLabel("backend/app/tools")).toBe("backend/app/tools");
    expect(shortLabel("backend/evals/coding/tasks/ts-feature/repo/src")).toBe("backend/…/src");
    expect(shortLabel("backend/a/very/long/way/down/here (fetch_page)")).toBe(
      "backend/…/here (fetch_page)",
    );
    expect(shortLabel("x".repeat(60)).length).toBeLessThanOrEqual(30);
  });

  it("fades edges at rest as they multiply, and never to nothing", () => {
    expect(edgeFade(10)).toBe(0);
    expect(edgeFade(1_000)).toBeGreaterThan(edgeFade(300));
    expect(edgeFade(100_000)).toBeLessThan(1);
  });

  it("lays out folders with no links in a grid, not one column", () => {
    const nodes = ["a", "b", "c", "d", "e", "f"].map((id) => ({ id, group: null, size: 3 }));
    const placed = hierarchyLayout({
      nodes,
      edges: [{ source: "a", target: "b", weight: 1 }],
      mode: "hierarchy",
    });
    const loose = ["c", "d", "e", "f"].map((id) => placed[id]);
    expect(new Set(loose.map((point) => point.x)).size).toBeGreaterThan(1);
    // Under what is linked, so they never collide with it.
    const linkedLowest = Math.min(placed.a.y, placed.b.y);
    for (const point of loose) expect(point.y).toBeLessThan(linkedLowest);
  });

  it("gives each node a place when nothing is linked", () => {
    const nodes = ["a", "b", "c"].map((id) => ({ id, group: null, size: 3 }));
    const placed = hierarchyLayout({ nodes, edges: [], mode: "hierarchy" });
    expect(Object.keys(placed).sort()).toEqual(["a", "b", "c"]);
  });
});

describe("what a change reaches", () => {
  const impact: CodeGraphImpact = {
    count: 5,
    files: ["web/a.py", "web/b.py", "core.py", "tests/test_a.py", "app/changed.py"],
    file_count: 5,
    tests: ["tests/test_a.py"],
    nodes: [],
    changed: ["app/changed.py"],
  };

  it("groups dependents by folder, largest first, without the tests or the changes", () => {
    expect(dependentsByFolder(impact)).toEqual([
      { folder: "web", files: ["web/a.py", "web/b.py"] },
      { folder: "(root)", files: ["core.py"] },
    ]);
  });

  it("asks a different question before a change and after one", () => {
    const before = impactPrompt({ kind: "impact", title: "", subject: "helper", data: impact });
    expect(before).toContain("I am about to change helper");
    expect(before).toContain("tests/test_a.py");
    const after = impactPrompt({
      kind: "changes",
      title: "",
      subject: "app/changed.py",
      data: { ...impact, tests: [] },
    });
    expect(after).toContain("These files have changed: app/changed.py");
    expect(after).toContain("No test files cover it");
  });

  it("reads git's short status", () => {
    expect(
      pathsFromGitStatus([
        " M app/a.py",
        "M  app/b.py",
        "?? new.py",
        "?? folder/",
        "R  old.py -> moved.py",
        'A  "with space.py"',
        "!! [status truncated at 500 lines]",
        "",
      ]),
    ).toEqual(["app/a.py", "app/b.py", "new.py", "moved.py", "with space.py"]);
  });
});

describe("keeping area names readable", () => {
  it("moves apart nodes whose labels would overlap", () => {
    const label = "backend/app/tools/code";
    const nodes = ["a", "b", "c", "far"].map((id) => ({ id, group: null, size: 3, label }));
    const placed = separateLabels(
      { a: { x: 0, y: 0 }, b: { x: 1, y: 1 }, c: { x: 2, y: 0 }, far: { x: 800, y: 800 } },
      nodes,
      800,
    );
    const ys = [placed.a.y, placed.b.y, placed.c.y].sort((first, second) => first - second);
    // The map spans about 800 units over 800 pixels here, so a unit is about a pixel.
    expect(ys[1] - ys[0]).toBeGreaterThanOrEqual(25);
    expect(ys[2] - ys[1]).toBeGreaterThanOrEqual(25);
  });

  it("leaves alone what already has room, and always ends", () => {
    const nodes = [
      { id: "a", group: null, size: 3, label: "a" },
      { id: "b", group: null, size: 3, label: "b" },
    ];
    const positions = { a: { x: 0, y: 0 }, b: { x: 1_000, y: 1_000 } };
    expect(separateLabels(positions, nodes)).toEqual(positions);
    // All in one spot: nothing to tell them apart by but their names.
    const piled = separateLabels({ a: { x: 5, y: 5 }, b: { x: 5, y: 5 } }, nodes);
    expect(piled.a.y).not.toBe(piled.b.y);
  });

  it("gives colours to the largest areas", () => {
    const area = (id: number, size: number) =>
      ({
        id: `community:${id}`,
        kind: "community",
        community: id,
        label: `a${id}`,
        size,
        degree: size,
        rank: size,
      }) as unknown as CodeGraphViewNode;
    const nodes = [...Array(12).keys()].map((id) => area(id, id === 11 ? 500 : 2));
    const legend = buildLegend(nodes, "community", theme);
    expect(legend.entries[0]?.label).toBe("a11");
    expect(legend.colorOf(nodes[11])).toBe(theme.palette[0]);
  });
});
