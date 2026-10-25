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

/** A node's size: bigger means more connected. */
export function sizeScale(nodes: CodeGraphViewNode[]) {
  const max = Math.max(1, ...nodes.map((node) => node.degree));
  return (node: CodeGraphViewNode) => {
    const base = node.kind === "community" ? 6 : node.kind === "package" ? 2.5 : 3;
    return base + Math.sqrt(Math.max(0, node.degree) / max) * 13;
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
