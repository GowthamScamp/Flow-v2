import type { NodeHoverDrawingFunction, NodeLabelDrawingFunction } from "sigma/rendering";
import type { CodeGraphViewNode } from "../../api/types";

/**
 * Colour, size and export helpers for the code map. Pure, so they are tested
 * directly and shared by the WebGL renderer, the legend and the SVG export.
 */

export type ColorBy = "community" | "directory" | "language" | "churn" | "changed";
export type SizeBy = "degree" | "rank" | "loc";

/** Edge kinds as the legend groups them; each can be shown or hidden. */
export type EdgeGroup = "imports" | "calls" | "inherits" | "tests" | "depends";

export const EDGE_GROUPS: { group: EdgeGroup; label: string; hint: string }[] = [
  { group: "imports", label: "Imports", hint: "A file imports another (or a package)" },
  { group: "calls", label: "Calls", hint: "Code calls a function or method" },
  { group: "inherits", label: "Inherits", hint: "A class extends or implements another" },
  { group: "tests", label: "Tests", hint: "A test file imports the code it tests" },
  { group: "depends", label: "Depends on", hint: "Code in one area or folder uses another" },
];

export function edgeGroupOf(kind: string | null): EdgeGroup | null {
  switch (kind) {
    case "imports":
      return "imports";
    case "calls":
      return "calls";
    case "extends":
    case "implements":
      return "inherits";
    case "tests":
      return "tests";
    case "depends":
      return "depends";
    default:
      return null;
  }
}

export interface GraphTheme {
  palette: string[];
  line: string;
  text: string;
  faint: string;
  accent: string;
  danger: string;
  warning: string;
  success: string;
  surface: string;
}

const PALETTE_SIZE = 8;

function token(style: CSSStyleDeclaration | null, name: string, fallback: string): string {
  const value = style?.getPropertyValue(name).trim();
  return value || fallback;
}

/** The current theme's graph colours, read from the design tokens. */
export function readGraphTheme(element: Element | null): GraphTheme {
  const style = element ? getComputedStyle(element) : null;
  const fallbackPalette = [
    "#4e79a7",
    "#e15759",
    "#59a14f",
    "#b07aa1",
    "#e8862a",
    "#4f9d98",
    "#9c755f",
    "#b8961f",
  ];
  return {
    palette: fallbackPalette.map((fallback, index) =>
      token(style, `--graph-${index + 1}`, fallback),
    ),
    line: token(style, "--line-strong", "#c4c4bd"),
    text: token(style, "--text", "#202124"),
    faint: token(style, "--text-faint", "#85868d"),
    accent: token(style, "--accent", "#4f46e5"),
    danger: token(style, "--danger", "#b94c55"),
    warning: token(style, "--warning", "#a66b1f"),
    success: token(style, "--success", "#27815d"),
    surface: token(style, "--surface", "#fbfbfa"),
  };
}

function rgbOf(color: string): [number, number, number] | null {
  const value = color.trim();
  const hex = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(value);
  if (hex) {
    const digits = hex[1].length === 3 ? [...hex[1]].map((c) => c + c).join("") : hex[1];
    return [0, 2, 4].map((at) => parseInt(digits.slice(at, at + 2), 16)) as [
      number,
      number,
      number,
    ];
  }
  const rgb = /^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)/i.exec(value);
  return rgb ? [Number(rgb[1]), Number(rgb[2]), Number(rgb[3])] : null;
}

/** `color` pulled toward `background`; WebGL cannot resolve CSS `color-mix`. */
export function mix(color: string, background: string, amount: number): string {
  const a = rgbOf(color);
  const b = rgbOf(background);
  if (!a || !b) return color;
  const channel = (index: number) => Math.round(a[index] * (1 - amount) + b[index] * amount);
  return `rgb(${channel(0)}, ${channel(1)}, ${channel(2)})`;
}

/** Where a node's churn sits against the busiest node in view, in thirds. */
function churnBand(node: CodeGraphViewNode, most: number): string {
  if (!node.churn || most <= 0) return "churn-0";
  const ratio = node.churn / most;
  return ratio > 2 / 3 ? "churn-3" : ratio > 1 / 3 ? "churn-2" : "churn-1";
}

const CHURN_LABEL: Record<string, string> = {
  "churn-0": "No recent commits",
  "churn-1": "Changed sometimes",
  "churn-2": "Changed often",
  "churn-3": "Changed most",
};

export interface ColorContext {
  /** Workspace paths changed in this conversation ("changed" colouring). */
  changed?: ReadonlySet<string>;
  /** The most churn of any node in view ("churn" colouring). */
  mostChurn?: number;
}

export function categoryOf(
  node: CodeGraphViewNode,
  colorBy: ColorBy,
  context: ColorContext = {},
): string {
  if (colorBy === "churn") return churnBand(node, context.mostChurn ?? 0);
  if (colorBy === "changed") {
    return node.path && context.changed?.has(node.path) ? "changed" : "unchanged";
  }
  if (colorBy === "language") return node.language ?? (node.kind === "package" ? "external" : "—");
  if (colorBy === "directory") {
    if (node.kind === "package") return "external";
    const directory = node.directory ?? "";
    return directory.split("/")[0] || "(root)";
  }
  return node.community === null || node.community === undefined ? "—" : `c${node.community}`;
}

export interface LegendEntry {
  key: string;
  label: string;
  color: string;
  count: number;
}

/**
 * The most common categories get their own colour; the long tail shares the
 * last one, labelled "Other", so the map never cycles a colour onto two groups.
 */
export function buildLegend(
  nodes: CodeGraphViewNode[],
  colorBy: ColorBy,
  theme: GraphTheme,
  options: { changed?: ReadonlySet<string> } = {},
): { entries: LegendEntry[]; colorOf: (node: CodeGraphViewNode) => string } {
  const context: ColorContext = {
    changed: options.changed,
    mostChurn: Math.max(0, ...nodes.map((node) => node.churn ?? 0)),
  };
  if (colorBy === "churn" || colorBy === "changed")
    return scaleLegend(nodes, colorBy, theme, context);
  const counts = new Map<string, number>();
  const directories = new Map<string, Map<string, number>>();
  for (const node of nodes) {
    const key = categoryOf(node, colorBy);
    counts.set(key, (counts.get(key) ?? 0) + 1);
    if (colorBy === "community") {
      const perCommunity = directories.get(key) ?? new Map<string, number>();
      const label = node.kind === "community" ? (node.label ?? key) : (node.directory ?? "(root)");
      perCommunity.set(label, (perCommunity.get(label) ?? 0) + 1);
      directories.set(key, perCommunity);
    }
  }
  const ranked = [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const own = ranked.slice(0, PALETTE_SIZE - 1);
  const rest = ranked.slice(PALETTE_SIZE - 1);
  const colorByKey = new Map<string, string>();
  const entries: LegendEntry[] = own.map(([key, count], index) => {
    const color = key === "—" || key === "external" ? theme.faint : theme.palette[index];
    colorByKey.set(key, color);
    let label = key;
    if (colorBy === "community") {
      const names = [...(directories.get(key)?.entries() ?? [])].sort((a, b) => b[1] - a[1]);
      label = key === "—" ? "No community" : (names[0]?.[0] ?? key);
    }
    return { key, label, color, count };
  });
  if (rest.length) {
    const color = theme.palette[PALETTE_SIZE - 1];
    for (const [key] of rest) colorByKey.set(key, color);
    entries.push({
      key: "other",
      label: `Other (${rest.length})`,
      color,
      count: rest.reduce((sum, [, count]) => sum + count, 0),
    });
  }
  return {
    entries,
    colorOf: (node) => colorByKey.get(categoryOf(node, colorBy)) ?? theme.faint,
  };
}

/** Ordered categories (a heat scale, or changed versus not) with fixed colours. */
function scaleLegend(
  nodes: CodeGraphViewNode[],
  colorBy: "churn" | "changed",
  theme: GraphTheme,
  context: ColorContext,
): { entries: LegendEntry[]; colorOf: (node: CodeGraphViewNode) => string } {
  const order =
    colorBy === "churn"
      ? [
          ["churn-3", theme.danger],
          ["churn-2", theme.warning],
          ["churn-1", mix(theme.warning, theme.surface, 0.55)],
          ["churn-0", theme.faint],
        ]
      : [
          ["changed", theme.accent],
          ["unchanged", theme.faint],
        ];
  const colors = new Map(order.map(([key, color]) => [key, color]));
  const counts = new Map<string, number>();
  for (const node of nodes) {
    const key = categoryOf(node, colorBy, context);
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  const entries = order
    .filter(([key]) => counts.has(key))
    .map(([key, color]) => ({
      key,
      label:
        colorBy === "churn"
          ? CHURN_LABEL[key]
          : key === "changed"
            ? "Changed in this conversation"
            : "Not changed",
      color,
      count: counts.get(key) ?? 0,
    }));
  return {
    entries,
    colorOf: (node) => colors.get(categoryOf(node, colorBy, context)) ?? theme.faint,
  };
}

export function sizeScale(nodes: CodeGraphViewNode[], sizeBy: SizeBy) {
  const valueOf = (node: CodeGraphViewNode) =>
    sizeBy === "rank" ? node.rank : sizeBy === "loc" ? node.loc : node.degree;
  const max = Math.max(1, ...nodes.map(valueOf));
  return (node: CodeGraphViewNode) => {
    const base = node.kind === "community" ? 6 : node.kind === "package" ? 2.5 : 3;
    return base + Math.sqrt(Math.max(0, valueOf(node)) / max) * 13;
  };
}

/** How an edge relates to the node in focus: what it uses, or what uses it. */
export type EdgeDirection = "uses" | "used-by";

export function edgeDirection(
  source: string,
  target: string,
  focus: string | null,
): EdgeDirection | null {
  if (!focus) return null;
  if (source === focus) return "uses";
  if (target === focus) return "used-by";
  return null;
}

/**
 * The two directions get two hues that stay apart for the common colour-vision
 * deficiencies (the accent's blue-violet against amber), so "what this needs"
 * and "what needs this" read at a glance instead of from the arrowheads.
 */
export function directionColor(direction: EdgeDirection, theme: GraphTheme): string {
  return direction === "uses" ? theme.accent : theme.warning;
}

/** Areas and folders are groups: they draw in bold, with how many files they hold. */
function groupLabel(data: Record<string, unknown>): { text: string; strong: boolean } {
  const label = typeof data.label === "string" ? data.label : "";
  const strong = data.kind === "community" || data.kind === "directory";
  const files = typeof data.files === "number" && data.files > 0 ? data.files : null;
  return { text: strong && files ? `${label} · ${files}` : label, strong };
}

/**
 * Node labels with a halo in the surface colour, so a label stays readable
 * where it crosses edges and other nodes in both themes.
 */
export function themedLabel(theme: GraphTheme): NodeLabelDrawingFunction {
  return (context, data, settings) => {
    if (!data.label) return;
    const { text, strong } = groupLabel(data as Record<string, unknown>);
    const size = settings.labelSize + (strong ? 1 : 0);
    context.font = `${strong ? 650 : settings.labelWeight} ${size}px ${settings.labelFont}`;
    const x = data.x + data.size + 3;
    const y = data.y + size / 3;
    context.lineJoin = "round";
    context.lineWidth = 3;
    context.strokeStyle = theme.surface;
    context.strokeText(text, x, y);
    context.fillStyle = strong ? theme.text : mix(theme.text, theme.surface, 0.12);
    context.fillText(text, x, y);
  };
}

/**
 * Sigma's label box for a hovered or selected node, in the theme's colours.
 * Its default is a white box with the label in ``labelColor``, which in a dark
 * theme is light text on white: unreadable exactly where attention goes.
 */
export function themedHover(theme: GraphTheme): NodeHoverDrawingFunction {
  return (context, data, settings) => {
    const size = settings.labelSize;
    context.font = `${settings.labelWeight} ${size}px ${settings.labelFont}`;
    context.fillStyle = mix(theme.surface, theme.text, 0.08);
    context.shadowOffsetX = 0;
    context.shadowOffsetY = 0;
    context.shadowBlur = 8;
    context.shadowColor = mix(theme.text, theme.surface, 0.6);
    const padding = 2;
    const radius = Math.max(data.size, size / 2) + padding;
    if (typeof data.label === "string" && data.label) {
      const boxWidth = Math.round(context.measureText(data.label).width + 5);
      const boxHeight = Math.round(size + 2 * padding);
      const angle = Math.asin(Math.min(1, boxHeight / 2 / radius));
      const xDelta = Math.sqrt(Math.abs(radius ** 2 - (boxHeight / 2) ** 2));
      context.beginPath();
      context.moveTo(data.x + xDelta, data.y + boxHeight / 2);
      context.lineTo(data.x + radius + boxWidth, data.y + boxHeight / 2);
      context.lineTo(data.x + radius + boxWidth, data.y - boxHeight / 2);
      context.lineTo(data.x + xDelta, data.y - boxHeight / 2);
      context.arc(data.x, data.y, radius, angle, -angle);
      context.closePath();
      context.fill();
    } else {
      context.beginPath();
      context.arc(data.x, data.y, radius, 0, Math.PI * 2);
      context.closePath();
      context.fill();
    }
    context.shadowBlur = 0;
    if (typeof data.label === "string" && data.label) {
      context.fillStyle = theme.text;
      context.fillText(data.label, data.x + data.size + 3, data.y + size / 3);
    }
  };
}

export interface DrawnNode {
  id: string;
  label: string;
  x: number;
  y: number;
  size: number;
  color: string;
}

function escapeXml(text: string): string {
  return text.replace(/[<>&"']/g, (char) => `&#${char.charCodeAt(0)};`);
}

/** A standalone SVG of the map as currently drawn. */
export function toSvg(
  nodes: DrawnNode[],
  edges: { source: string; target: string }[],
  theme: GraphTheme,
  width = 1600,
  height = 1200,
): string {
  const padding = 40;
  const xs = nodes.map((node) => node.x);
  const ys = nodes.map((node) => node.y);
  const minX = Math.min(0, ...xs);
  const maxX = Math.max(1, ...xs);
  const minY = Math.min(0, ...ys);
  const maxY = Math.max(1, ...ys);
  const scale = Math.min(
    (width - padding * 2) / Math.max(1, maxX - minX),
    (height - padding * 2) / Math.max(1, maxY - minY),
  );
  const at = new Map(
    nodes.map((node) => [
      node.id,
      {
        x: padding + (node.x - minX) * scale,
        // SVG y grows downward; graph y grows upward.
        y: height - padding - (node.y - minY) * scale,
      },
    ]),
  );
  const lines = edges
    .map((edge) => {
      const a = at.get(edge.source);
      const b = at.get(edge.target);
      return a && b
        ? `<line x1="${a.x.toFixed(1)}" y1="${a.y.toFixed(1)}" x2="${b.x.toFixed(1)}" y2="${b.y.toFixed(1)}"/>`
        : "";
    })
    .join("");
  const labelled = new Set(
    [...nodes]
      .sort((a, b) => b.size - a.size)
      .slice(0, 200)
      .map((node) => node.id),
  );
  const circles = nodes
    .map((node) => {
      const point = at.get(node.id)!;
      const label = labelled.has(node.id)
        ? `<text x="${(point.x + node.size + 2).toFixed(1)}" y="${(point.y + 4).toFixed(1)}">${escapeXml(node.label)}</text>`
        : "";
      return `<circle cx="${point.x.toFixed(1)}" cy="${point.y.toFixed(1)}" r="${node.size.toFixed(1)}" fill="${escapeXml(node.color)}"/>${label}`;
    })
    .join("");
  return [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">`,
    `<rect width="100%" height="100%" fill="${escapeXml(theme.surface)}"/>`,
    `<g stroke="${escapeXml(theme.line)}" stroke-opacity="0.6" stroke-width="0.8">${lines}</g>`,
    `<g font-family="system-ui, sans-serif" font-size="11" fill="${escapeXml(theme.text)}">${circles}</g>`,
    "</svg>",
  ].join("");
}

/** Save a blob under a file name, through a temporary object URL. */
export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
}
