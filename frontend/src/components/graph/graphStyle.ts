import type { CodeGraphViewNode } from "../../api/types";

/**
 * Colour, size and export helpers for the code map. Pure, so they are tested
 * directly and shared by the WebGL renderer, the legend and the SVG export.
 */

export type ColorBy = "community" | "directory" | "language";
export type SizeBy = "degree" | "rank" | "loc";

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

export function categoryOf(node: CodeGraphViewNode, colorBy: ColorBy): string {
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
): { entries: LegendEntry[]; colorOf: (node: CodeGraphViewNode) => string } {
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

export function sizeScale(nodes: CodeGraphViewNode[], sizeBy: SizeBy) {
  const valueOf = (node: CodeGraphViewNode) =>
    sizeBy === "rank" ? node.rank : sizeBy === "loc" ? node.loc : node.degree;
  const max = Math.max(1, ...nodes.map(valueOf));
  return (node: CodeGraphViewNode) => {
    const base = node.kind === "community" ? 6 : node.kind === "package" ? 2.5 : 3;
    return base + Math.sqrt(Math.max(0, valueOf(node)) / max) * 13;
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
