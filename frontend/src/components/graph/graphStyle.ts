import type { NodeHoverDrawingFunction, NodeLabelDrawingFunction } from "sigma/rendering";
import type { CodeGraphViewNode } from "../../api/types";

/**
 * Colour and size helpers for the code map. Pure, so they are tested directly
 * and shared by the WebGL renderer and the legend.
 *
 * The map colours by area at the Areas level and by top folder elsewhere, and
 * sizes by links: the choices that say how code is organised and what it
 * leans on. Language, churn and size-by-lines colourings, the layout switcher
 * and the exports were removed as noise for reading a codebase.
 */

export type ColorBy = "community" | "directory";

/** Edge kinds as the legend names them. */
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

export function categoryOf(node: CodeGraphViewNode, colorBy: ColorBy): string {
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
    // Colours go to the largest: an area counts the files it holds, not as one dot.
    counts.set(key, (counts.get(key) ?? 0) + (isGroup(node) ? (node.size ?? 1) : 1));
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

/** Areas and folders are measured by what they hold. */
export function isGroup(node: { kind: string | null }): boolean {
  return node.kind === "community" || node.kind === "directory";
}

function weightOf(node: CodeGraphViewNode): number {
  return isGroup(node) ? (node.size ?? node.degree) : node.degree;
}

/**
 * A node's size: an area or folder by how many files it holds, anything else
 * by its links. By links, a 221-file folder with no links drew as a speck.
 */
export function sizeScale(nodes: CodeGraphViewNode[]) {
  const max = Math.max(1, ...nodes.map(weightOf));
  return (node: CodeGraphViewNode) => {
    const base = isGroup(node) ? 6 : node.kind === "package" ? 2.5 : 3;
    return base + Math.sqrt(Math.max(0, weightOf(node)) / max) * 13;
  };
}

/**
 * A long area or folder name, kept readable on the map: its first and last
 * folders, and what tells it from its neighbours. The full name is in the list.
 */
export function shortLabel(label: string, longest = 30): string {
  if (label.length <= longest) return label;
  const opening = label.indexOf(" (");
  const path = opening === -1 ? label : label.slice(0, opening);
  const suffix = opening === -1 ? "" : label.slice(opening);
  const parts = path.split("/");
  const shortened = parts.length > 2 ? `${parts[0]}/…/${parts[parts.length - 1]}` : path;
  const text = `${shortened}${suffix}`;
  return text.length <= longest ? text : `${text.slice(0, longest - 1)}…`;
}

/**
 * How far an edge at rest fades toward the background. A few edges can be read
 * one by one; thousands only say that things connect, and drawn at full
 * strength they hide the nodes. Focusing a node draws its own edges strongly.
 */
export function edgeFade(count: number): number {
  if (count <= 150) return 0;
  return Math.min(0.82, 0.25 + 0.12 * Math.log2(count / 150));
}

export interface Point {
  x: number;
  y: number;
}

/**
 * Where the camera must look to centre a node, computed from the graph.
 *
 * Sigma's own `getNodeDisplayData` looks like the answer and usually is, but a
 * refresh re-indexes at once and rescales on the next frame, and any highlight
 * schedules one. Read in that gap it returns raw layout coordinates: the camera
 * flew off to (-42, -614) and the map stayed blank until "Fit", every time on a
 * graph large enough for frames to take a while. This is Sigma's normalization
 * (its `createNormalizationFunction`), with no gap to fall into.
 */
export function framedPosition(point: Point, all: Iterable<Point>): Point | null {
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (const item of all) {
    if (item.x < minX) minX = item.x;
    if (item.x > maxX) maxX = item.x;
    if (item.y < minY) minY = item.y;
    if (item.y > maxY) maxY = item.y;
  }
  const span = Math.max(maxX - minX, maxY - minY);
  const ratio = span === 0 || !Number.isFinite(span) ? 1 : span;
  const x = 0.5 + (point.x - (minX + maxX) / 2) / ratio;
  const y = 0.5 + (point.y - (minY + maxY) / 2) / ratio;
  return Number.isFinite(x) && Number.isFinite(y) ? { x, y } : null;
}

/** Whether a point in viewport pixels falls on a canvas of this size. */
export function inView(point: Point, size: { width: number; height: number }): boolean {
  return point.x >= 0 && point.x <= size.width && point.y >= 0 && point.y <= size.height;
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
