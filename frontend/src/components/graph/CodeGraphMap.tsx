import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import Graph from "graphology";
// Type-only: the module itself is loaded on demand (see the renderer effect).
import type Sigma from "sigma";
import type { Attributes } from "graphology-types";
import {
  ChevronRight,
  CircleHelp,
  GitPullRequestDraft,
  Loader2,
  Maximize2,
  PanelBottomClose,
  PanelBottomOpen,
  Search,
  SlidersHorizontal,
  X,
  Zap,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { backend } from "../../api/client";
import type {
  CodeGraphDetails,
  CodeGraphHidden,
  CodeGraphLevel,
  CodeGraphView,
  CodeGraphViewNode,
  GraphNodeRef,
} from "../../api/types";
import { useMediaQuery } from "../../hooks/useMediaQuery";
import { TOUCH_HIGHLIGHT_MS, useCodeGraphLive } from "../../store/codeGraphLive";
import {
  computeLayout,
  type LayoutMode,
  type LayoutRequest,
  type Positions,
} from "./codeGraphLayout";
import { EdgeDetails } from "./EdgeDetails";
import {
  buildLegend,
  directionColor,
  EDGE_GROUPS,
  edgeDirection,
  edgeGroupOf,
  mix,
  readGraphTheme,
  sizeScale,
  themedHover,
  themedLabel,
  type ColorBy,
  type EdgeGroup,
  type GraphTheme,
} from "./graphStyle";
import { NodeDetails, nodeName } from "./NodeDetails";

/**
 * The code map: the workspace graph drawn with WebGL (Sigma + graphology).
 *
 * Semantic zoom is four levels -- areas (communities), folders, files,
 * symbols -- and a breadcrumb walks back out. Every edge can be opened to see
 * why two things connect: the names imported, the calls, the lines. Layouts
 * run in a Worker. Everything the canvas offers is also reachable from the
 * node list and details beside it, which is the accessible interface and the
 * one the tests drive; without WebGL (jsdom, a GPU-less session) that list is
 * the map.
 *
 * It keeps what helps a developer read a codebase: the levels, search, what a
 * node uses and what uses it, how two things connect, impact, this
 * conversation's changes, and asking about any of it. The layout, colour and
 * size switchers, the minimap, edge toggles, path finding and exports were
 * removed: each was one more control between the reader and the code.
 */

interface Step {
  level: CodeGraphLevel;
  focus: string | null;
  label: string;
}

export interface GraphHighlight {
  kind: "cycle" | "impact" | "changes";
  paths: string[];
  ids?: string[];
  label: string;
}

interface Overlay {
  kind: GraphHighlight["kind"];
  ids: Set<string>;
  paths: Set<string>;
  /** Changes: the files changed (the rest of the overlay depends on them). */
  primary?: Set<string>;
  label: string;
}

interface EdgeRef {
  source: string;
  target: string;
  kind?: string | null;
}

interface HoverCard {
  id: string;
  /** Where the node sits on the canvas, in pixels. */
  x: number;
  y: number;
  width: number;
  height: number;
}

const SYNC_ITERATIONS = 80;
const LIST_LIMIT = 300;
/** Below this width the list and details go under the map instead of beside it. */
const NARROW_MAP_PX = 720;
const KEY_CHOICE = "flow:code-map-key";

/** Whether the colour key was last left open; null until the reader chooses. */
function readKeyChoice(): boolean | null {
  try {
    const value = window.localStorage.getItem(KEY_CHOICE);
    return value === "open" ? true : value === "closed" ? false : null;
  } catch {
    // Storage can be blocked (private windows, hardened profiles).
    return null;
  }
}

function rememberKeyChoice(open: boolean): void {
  try {
    window.localStorage.setItem(KEY_CHOICE, open ? "open" : "closed");
  } catch {
    // Not remembered; the key still opens and closes for this session.
  }
}
/** Above this many edges, pointer picking of edges costs more than it gives. */
const MAX_EDGE_EVENTS = 5_000;
/** What the filters can hide. Vendored and generated code is always hidden. */
const HIDDEN_OPTIONS: { value: CodeGraphHidden; label: string; hint: string }[] = [
  { value: "tests", label: "Tests", hint: "Test files and what they test" },
  {
    value: "external",
    label: "External packages",
    hint: "Packages from outside the workspace (the standard library, dependencies)",
  },
];
const ROOT_STEPS: Record<"clusters" | "folders" | "files", Step> = {
  clusters: { level: "clusters", focus: null, label: "Areas" },
  folders: { level: "folders", focus: null, label: "Folders" },
  files: { level: "files", focus: null, label: "Files" },
};

export function webglAvailable(): boolean {
  if (typeof window === "undefined" || !("WebGLRenderingContext" in window)) return false;
  try {
    const canvas = document.createElement("canvas");
    return Boolean(canvas.getContext("webgl2") ?? canvas.getContext("webgl"));
  } catch {
    // A sandboxed renderer can throw rather than return null.
    return false;
  }
}

function errorText(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}

/** The camera that frames the whole graph (Sigma's own reset state). */
const FITTED = { x: 0.5, y: 0.5, ratio: 1, angle: 0 };

/**
 * How close to zoom when centring on a node: no further out than now, and at
 * most 0.4. A camera ratio that is not a finite positive number (Sigma's
 * zero-duration animation once left NaN there) falls back to 0.4 rather than
 * carrying NaN into the next animation.
 */
export function focusRatio(current: number): number {
  return Number.isFinite(current) && current > 0 ? Math.min(current, 0.4) : 0.4;
}

function edgeColor(kind: string | null, theme: GraphTheme): string {
  switch (kind) {
    case "calls":
      return mix(theme.accent, theme.surface, 0.55);
    case "extends":
    case "implements":
      return mix(theme.warning, theme.surface, 0.4);
    case "tests":
      return mix(theme.success, theme.surface, 0.45);
    case "contains":
      return mix(theme.line, theme.surface, 0.5);
    case "depends":
      return mix(theme.text, theme.surface, 0.7);
    default:
      return mix(theme.line, theme.surface, 0.15);
  }
}

function plural(count: number, singular: string, pluralForm = `${singular}s`): string {
  return `${count.toLocaleString()} ${count === 1 ? singular : pluralForm}`;
}

const VERB: Record<string, string> = {
  imports: "imports",
  calls: "calls",
  extends: "extends",
  implements: "implements",
  tests: "tests",
  depends: "depends on",
  contains: "contains",
};

/** The prompt "Ask in chat" puts in the composer for a node. */
export function askPrompt(node: {
  kind: string | null;
  label: string | null;
  qualname?: string | null;
  path: string | null;
  line: number | null;
}): string {
  const where = node.path ? `${node.path}${node.line ? `:${node.line}` : ""}` : "";
  switch (node.kind) {
    case "file":
      return `Explain ${node.path}: what it is for, its main parts, what imports it and what it depends on. Use the code graph (graph_query) for the connections.`;
    case "directory":
      return `Give an overview of the ${node.path || "root"} folder: what it is responsible for, its main files, and how it connects to the rest of the codebase.`;
    case "package":
      return `How does this codebase use the ${node.label} package? Which files import it, and for what?`;
    default:
      return `Explain \`${node.qualname ?? node.label}\`${where ? ` (${where})` : ""}: what it does, which code uses it and what it depends on. Use the code graph (graph_query) to trace its callers, callees and imports.`;
  }
}

export function CodeGraphMap({
  workspaceId,
  initialLevel = "files",
  onOpenFile,
  highlight,
  onHighlightShown,
  changedFiles = [],
  onAsk,
}: {
  workspaceId: string;
  initialLevel?: CodeGraphLevel;
  onOpenFile?: (path: string, line: number | null) => void;
  /** Something to show on the map (an import cycle from Insights, say). */
  highlight?: GraphHighlight | null;
  onHighlightShown?: () => void;
  /** Files this conversation changed, for the changes overlay. */
  changedFiles?: string[];
  /** Put a question about a node in the composer. */
  onAsk?: (text: string) => void;
}) {
  const reducedMotion = useMediaQuery("(prefers-reduced-motion: reduce)");
  // One millisecond, never zero: Sigma divides elapsed time by the duration
  // on the first frame, and 0 / 0 leaves the camera NaN.
  const duration = reducedMotion ? 1 : 350;
  const webgl = useMemo(() => webglAvailable(), []);

  const [trail, setTrail] = useState<Step[]>([
    initialLevel === "clusters" || initialLevel === "folders"
      ? ROOT_STEPS[initialLevel]
      : ROOT_STEPS.files,
  ]);
  const step = trail[trail.length - 1];
  // External packages (typing, react...) are imported by nearly everything and
  // would crowd out the workspace's own code; they stay one click away.
  const [hide, setHide] = useState<CodeGraphHidden[]>(["vendored", "generated", "external"]);
  // Areas are told apart by colour; below them, the top folder is what a
  // reader recognises. The folder tree reads as a hierarchy.
  const colorBy: ColorBy = step.level === "clusters" ? "community" : "directory";
  const layoutMode: LayoutMode = step.level === "folders" ? "hierarchy" : "force";
  const [view, setView] = useState<CodeGraphView | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [positions, setPositions] = useState<Positions>({});
  const [settling, setSettling] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [hovered, setHovered] = useState<string | null>(null);
  const [selectedEdge, setSelectedEdge] = useState<EdgeRef | null>(null);
  const [hoveredEdge, setHoveredEdge] = useState<EdgeRef | null>(null);
  const [details, setDetails] = useState<CodeGraphDetails | null>(null);
  const [detailsError, setDetailsError] = useState<string | null>(null);
  const [overlay, setOverlay] = useState<Overlay | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<GraphNodeRef[]>([]);
  const [activeResult, setActiveResult] = useState(0);
  const [pendingSelect, setPendingSelect] = useState<string | null>(null);
  const [theme, setTheme] = useState<GraphTheme>(() => readGraphTheme(document.documentElement));
  const [refreshKey, setRefreshKey] = useState(0);
  const [narrow, setNarrow] = useState(false);
  const [sideCollapsed, setSideCollapsed] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [hoverCard, setHoverCard] = useState<HoverCard | null>(null);

  const liveVersion = useCodeGraphLive((state) => state.version);
  // Over the whole window there is room for the key; in the side panel it
  // starts folded away, giving the map the space. The choice is remembered.
  const expanded = useCodeGraphLive((state) => state.expanded);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [keyChoice, setKeyChoice] = useState<boolean | null>(readKeyChoice);
  const keyOpen = keyChoice ?? expanded;
  const touched = useCodeGraphLive((state) => state.touched);
  const focusRequest = useCodeGraphLive((state) => state.focus);

  const mapRef = useRef<HTMLDivElement | null>(null);
  const filtersRef = useRef<HTMLDivElement | null>(null);
  const helpRef = useRef<HTMLDivElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const searchRef = useRef<HTMLInputElement | null>(null);
  const sigmaRef = useRef<Sigma | null>(null);
  const positionsRef = useRef<Positions>({});
  const workerRef = useRef<Worker | null | undefined>(undefined);
  const layoutIdRef = useRef(0);
  const fitPendingRef = useRef(true);

  // -- theme ----------------------------------------------------------------

  useEffect(() => {
    const observer = new MutationObserver(() => setTheme(readGraphTheme(document.documentElement)));
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["class", "data-theme-family", "data-accent"],
    });
    return () => observer.disconnect();
  }, []);

  // -- size -----------------------------------------------------------------

  // Measured rather than a CSS query: the layout decides what the side region
  // holds (and whether it can fold away), not only how it is drawn.
  useEffect(() => {
    const element = mapRef.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      const width = entry?.contentRect.width ?? 0;
      if (width > 0) setNarrow(width < NARROW_MAP_PX);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  // The floating cards close on Escape before anything else hears it (over the
  // whole window, an Escape nothing used closes the map), and hand focus back
  // to the button that opened them.
  useEffect(() => {
    const cards: [HTMLDivElement | null, () => void, string][] = [
      [filtersRef.current, () => setFiltersOpen(false), "[data-cg-filters]"],
      [helpRef.current, () => setHelpOpen(false), "[data-cg-help]"],
    ];
    const cleanups = cards.map(([element, close, opener]) => {
      if (!element) return () => undefined;
      const onKeyDown = (event: globalThis.KeyboardEvent) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        close();
        mapRef.current?.querySelector<HTMLElement>(opener)?.focus();
      };
      element.addEventListener("keydown", onKeyDown);
      return () => element.removeEventListener("keydown", onKeyDown);
    });
    return () => {
      for (const cleanup of cleanups) cleanup();
    };
  }, []);

  // -- data -----------------------------------------------------------------

  const hideKey = hide.join(",");
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    backend
      .codeGraphView(workspaceId, {
        level: step.level,
        focus: step.focus ?? undefined,
        depth: 1,
        hide: hideKey ? (hideKey.split(",") as CodeGraphHidden[]) : [],
      })
      .then((next) => {
        if (cancelled) return;
        const only = next.level === "folders" && next.nodes.length === 1 ? next.nodes[0] : null;
        if (only && only.kind === "directory" && !only.context) {
          // A folder holding nothing but one folder says nothing: open it in
          // place (the way a repository browser collapses ``src/``).
          setTrail((current) => {
            const last = current[current.length - 1];
            return [
              ...current.slice(0, -1),
              {
                level: "folders",
                focus: only.id,
                label: last.focus ? `${last.label}/${only.label ?? ""}` : (only.label ?? only.id),
              },
            ];
          });
          return;
        }
        setView(next);
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(errorText(cause));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId, step.level, step.focus, hideKey, refreshKey]);

  // The graph changed on disk: refresh in place, keeping positions and selection.
  const firstVersion = useRef(liveVersion);
  useEffect(() => {
    if (liveVersion === firstVersion.current) return;
    const timer = window.setTimeout(() => setRefreshKey((value) => value + 1), 800);
    return () => window.clearTimeout(timer);
  }, [liveVersion]);

  const forgetTouched = useCodeGraphLive((state) => state.forgetTouched);
  const touchedCount = Object.keys(touched).length;
  useEffect(() => {
    if (!touchedCount) return;
    const timer = window.setInterval(() => forgetTouched(Date.now() - TOUCH_HIGHLIGHT_MS), 2_000);
    return () => window.clearInterval(timer);
  }, [touchedCount, forgetTouched]);

  // -- layout ---------------------------------------------------------------

  const runLayout = useCallback((request: LayoutRequest): Promise<Positions> => {
    if (workerRef.current === undefined) {
      try {
        workerRef.current =
          typeof Worker === "undefined"
            ? null
            : new Worker(new URL("./codeGraphLayout.worker.ts", import.meta.url), {
                type: "module",
              });
      } catch {
        // A hardened renderer may refuse workers; lay out synchronously instead.
        workerRef.current = null;
      }
    }
    const worker = workerRef.current;
    const synchronous = () =>
      computeLayout({
        ...request,
        iterations: Math.min(request.iterations ?? SYNC_ITERATIONS, SYNC_ITERATIONS),
      });
    if (!worker) return Promise.resolve(synchronous());
    layoutIdRef.current += 1;
    const id = layoutIdRef.current;
    return new Promise((resolve) => {
      const onMessage = (
        event: MessageEvent<{ id: number; positions?: Positions; error?: string }>,
      ) => {
        if (event.data.id !== id) return;
        worker.removeEventListener("message", onMessage);
        worker.removeEventListener("error", onError);
        resolve(event.data.positions ?? synchronous());
      };
      const onError = () => {
        worker.removeEventListener("message", onMessage);
        worker.removeEventListener("error", onError);
        resolve(synchronous());
      };
      worker.addEventListener("message", onMessage);
      worker.addEventListener("error", onError);
      worker.postMessage({ id, request });
    });
  }, []);

  useEffect(
    () => () => {
      workerRef.current?.terminate();
      workerRef.current = undefined;
    },
    [],
  );

  useEffect(() => {
    if (!view || view.nodes.length === 0) {
      positionsRef.current = {};
      setPositions({});
      return;
    }
    let cancelled = false;
    setSettling(true);
    void runLayout({
      nodes: view.nodes.map((node) => ({
        id: node.id,
        group: node.community ?? null,
        size: node.degree,
      })),
      edges: view.edges.map((edge) => ({
        source: edge.source,
        target: edge.target,
        weight: edge.weight,
      })),
      mode: layoutMode,
      previous: layoutMode === "force" ? positionsRef.current : undefined,
    }).then((next) => {
      if (cancelled) return;
      positionsRef.current = next;
      setPositions(next);
      setSettling(false);
    });
    return () => {
      cancelled = true;
    };
  }, [view, layoutMode, runLayout]);

  // -- the drawn graph -------------------------------------------------------

  const legend = useMemo(
    () => (view ? buildLegend(view.nodes, colorBy, theme) : null),
    [view, colorBy, theme],
  );
  const nodesById = useMemo(
    () => new Map((view?.nodes ?? []).map((node) => [node.id, node])),
    [view],
  );
  const edgeGroupsInView = useMemo(() => {
    const present = new Set<EdgeGroup>();
    for (const edge of view?.edges ?? []) {
      const group = edgeGroupOf(edge.kind);
      if (group) present.add(group);
    }
    return EDGE_GROUPS.filter((item) => present.has(item.group));
  }, [view]);

  const graph = useMemo(() => {
    const drawn = new Graph({ type: "directed", multi: false, allowSelfLoops: false });
    if (!view || !legend) return drawn;
    const size = sizeScale(view.nodes);
    for (const node of view.nodes) {
      const point = positions[node.id];
      if (!point) continue;
      drawn.addNode(node.id, {
        x: point.x,
        y: point.y,
        size: size(node),
        color: node.context ? mix(legend.colorOf(node), theme.surface, 0.55) : legend.colorOf(node),
        label: node.label ?? node.id,
        kind: node.kind,
        path: node.path,
        // Areas and folders label themselves with how many files they hold.
        files: node.kind === "community" || node.kind === "directory" ? (node.size ?? 0) : 0,
      });
    }
    for (const edge of view.edges) {
      if (
        edge.source !== edge.target &&
        drawn.hasNode(edge.source) &&
        drawn.hasNode(edge.target) &&
        !drawn.hasEdge(edge.source, edge.target)
      ) {
        drawn.addEdge(edge.source, edge.target, {
          size: Math.min(4, 0.6 + Math.log2(1 + edge.weight) * 0.6),
          color: edgeColor(edge.kind, theme),
          kind: edge.kind ?? "",
        });
      }
    }
    return drawn;
  }, [view, positions, legend, theme]);

  // -- renderer -------------------------------------------------------------

  const selectRef = useRef<(node: string | null) => void>(() => undefined);
  const activateRef = useRef<(node: string) => void>(() => undefined);
  const edgeRef = useRef<(edge: string, mode: "enter" | "leave" | "click") => void>(
    () => undefined,
  );
  const hoverCardRef = useRef<(node: string | null) => void>(() => undefined);

  const [rendererReady, setRendererReady] = useState(false);
  useEffect(() => {
    if (!webgl) return;
    let cancelled = false;
    let created: Sigma | null = null;
    let resizeObserver: ResizeObserver | null = null;
    // Sigma touches WebGL2RenderingContext when its module evaluates, so it is
    // imported only once WebGL is known to exist.
    void import("sigma").then(({ default: SigmaRenderer }) => {
      const container = containerRef.current;
      if (cancelled || !container) return;
      const renderer = new SigmaRenderer(new Graph(), container, {
        // The map stays mounted behind the Insights and Overview tabs, where
        // its container has no size; Sigma would throw on any render there.
        allowInvalidContainer: true,
        defaultEdgeType: "arrow",
        renderEdgeLabels: false,
        enableEdgeEvents: true,
        labelRenderedSizeThreshold: 7,
        labelDensity: 0.6,
        labelFont: "system-ui, sans-serif",
        labelSize: 12,
        zIndex: true,
        minCameraRatio: 0.02,
        maxCameraRatio: 8,
        hideEdgesOnMove: true,
      });
      created = renderer;
      sigmaRef.current = renderer;
      renderer.on("enterNode", ({ node }) => {
        setHovered(node);
        hoverCardRef.current(node);
      });
      renderer.on("leaveNode", () => {
        setHovered(null);
        hoverCardRef.current(null);
      });
      renderer.on("clickNode", ({ node }) => selectRef.current(node));
      renderer.on("doubleClickNode", (event) => {
        event.preventSigmaDefault();
        activateRef.current(event.node);
      });
      renderer.on("enterEdge", ({ edge }) => edgeRef.current(edge, "enter"));
      renderer.on("leaveEdge", ({ edge }) => edgeRef.current(edge, "leave"));
      renderer.on("clickEdge", ({ edge }) => edgeRef.current(edge, "click"));
      renderer.on("clickStage", () => selectRef.current(null));
      // A card left behind while the map pans would point at nothing.
      renderer.getCamera().on("updated", () => hoverCardRef.current(null));
      // The panel can grow to the whole window and back; the canvas follows.
      if (typeof ResizeObserver !== "undefined") {
        resizeObserver = new ResizeObserver(([entry]) => {
          // Hidden behind another tab: nothing to draw until it is back.
          if (!entry || entry.contentRect.width === 0 || entry.contentRect.height === 0) return;
          renderer.resize();
          renderer.refresh();
        });
        resizeObserver.observe(container);
      }
      setRendererReady(true);
    });
    return () => {
      cancelled = true;
      resizeObserver?.disconnect();
      created?.kill();
      sigmaRef.current = null;
      setRendererReady(false);
    };
  }, [webgl]);

  useEffect(() => {
    const renderer = sigmaRef.current;
    if (!renderer) return;
    renderer.setSetting("labelColor", { color: theme.text });
    renderer.setSetting("defaultDrawNodeHover", themedHover(theme));
    renderer.setSetting("defaultDrawNodeLabel", themedLabel(theme));
    renderer.setSetting("enableEdgeEvents", graph.size <= MAX_EDGE_EVENTS);
    renderer.setGraph(graph);
    renderer.refresh();
    if (fitPendingRef.current && graph.order > 0) {
      fitPendingRef.current = false;
      // Set, not animated. Sigma runs an animation's first frame at once, and
      // a zero duration then divides 0 by 0 in the same millisecond: the
      // camera became NaN, and a search jump that read its ratio next left the
      // map blank until "Fit the whole map".
      renderer.getCamera().setState(FITTED);
    }
  }, [graph, theme, rendererReady]);

  const centerOn = useCallback(
    (node: string) => {
      const renderer = sigmaRef.current;
      const display = renderer?.getNodeDisplayData(node);
      if (!renderer || !display) return;
      const camera = renderer.getCamera();
      void camera.animate(
        { x: display.x, y: display.y, ratio: focusRatio(camera.ratio) },
        { duration },
      );
    },
    [duration],
  );

  // Hover and selection light a node's neighbours; overlays light a set.
  useEffect(() => {
    const renderer = sigmaRef.current;
    if (!renderer) return;
    const focusNode = hovered ?? selected;
    const neighbours =
      focusNode && graph.hasNode(focusNode)
        ? new Set([focusNode, ...graph.neighbors(focusNode)])
        : null;
    const live = new Set(Object.keys(touched));
    const inOverlay = (node: string, attributes: Attributes) =>
      overlay !== null &&
      (overlay.ids.has(node) ||
        (attributes.kind === "file" && overlay.paths.has(String(attributes.path ?? ""))));
    const fade = (color: unknown) => mix(String(color), theme.surface, 0.82);
    renderer.setSetting("nodeReducer", (node, data) => {
      const result = { ...data };
      const isLive = data.kind === "file" && live.has(String(data.path ?? ""));
      if (isLive) {
        result.highlighted = true;
        result.forceLabel = true;
        result.color = theme.accent;
        result.zIndex = 2;
      }
      if (overlay) {
        if (inOverlay(node, data)) {
          result.highlighted = true;
          result.forceLabel = overlay.ids.size + overlay.paths.size <= 60;
          result.zIndex = 2;
          if (overlay.kind === "cycle") result.color = theme.danger;
          else if (overlay.kind === "changes") {
            result.color = overlay.primary?.has(String(data.path ?? ""))
              ? theme.accent
              : theme.warning;
          }
        } else if (!isLive) {
          result.color = fade(data.color);
          result.label = "";
          result.zIndex = 0;
        }
      }
      if (neighbours) {
        if (neighbours.has(node)) {
          result.forceLabel = true;
          result.zIndex = 3;
        } else if (!isLive && !inOverlay(node, data)) {
          result.color = fade(data.color);
          result.label = "";
          result.zIndex = 0;
        }
      }
      if (node === selected) {
        result.highlighted = true;
        result.forceLabel = true;
      }
      return result;
    });
    renderer.setSetting("edgeReducer", (edge, data) => {
      const result = { ...data };
      // The graph the renderer is drawing, not the one this effect closed
      // over: a rebuilt graph is handed to the renderer (and refreshed) before
      // this effect runs again, and its generated edge keys are not in the old
      // one, so asking the old graph threw and took the panel down.
      const drawn = renderer.getGraph();
      if (!drawn.hasEdge(edge)) return result;
      const [source, target] = drawn.extremities(edge);
      const picked =
        selectedEdge && selectedEdge.source === source && selectedEdge.target === target;
      if (picked) {
        result.color = theme.accent;
        result.size = Number(data.size ?? 1) * 2.4;
        result.zIndex = 4;
        return result;
      }
      if (hoveredEdge && hoveredEdge.source === source && hoveredEdge.target === target) {
        result.color = mix(theme.accent, theme.surface, 0.25);
        result.size = Number(data.size ?? 1) * 2;
        result.zIndex = 3;
        return result;
      }
      if (neighbours && focusNode) {
        const direction = edgeDirection(source, target, focusNode);
        if (!direction) {
          result.hidden = true;
        } else {
          result.color = directionColor(direction, theme);
          result.size = Number(data.size ?? 1) * 1.6;
        }
      } else if (overlay) {
        const keep =
          inOverlay(source, drawn.getNodeAttributes(source)) &&
          inOverlay(target, drawn.getNodeAttributes(target));
        if (!keep) result.color = fade(data.color);
      }
      return result;
    });
  }, [graph, hovered, selected, selectedEdge, hoveredEdge, overlay, touched, theme, rendererReady]);

  hoverCardRef.current = (node) => {
    const renderer = sigmaRef.current;
    const display = node ? renderer?.getNodeDisplayData(node) : undefined;
    if (!node || !renderer || !display) {
      setHoverCard(null);
      return;
    }
    const point = renderer.framedGraphToViewport({ x: display.x, y: display.y });
    const { width, height } = renderer.getDimensions();
    setHoverCard({ id: node, x: point.x, y: point.y, width, height });
  };

  // -- selection, navigation ------------------------------------------------

  const resetSelection = useCallback(() => {
    setSelected(null);
    setSelectedEdge(null);
    setHoveredEdge(null);
    setOverlay(null);
    setStatus(null);
  }, []);

  const navigate = useCallback(
    (next: Step) => {
      fitPendingRef.current = true;
      setTrail((current) => [...current, next]);
      resetSelection();
    },
    [resetSelection],
  );

  const goBackTo = (index: number) => {
    fitPendingRef.current = true;
    setTrail((current) => current.slice(0, index + 1));
    resetSelection();
  };

  const startAt = (root: "clusters" | "folders" | "files") => {
    fitPendingRef.current = true;
    setTrail([ROOT_STEPS[root]]);
    resetSelection();
  };

  const select = useCallback((node: string | null) => {
    setSelected(node);
    setSelectedEdge(null);
    if (node) setSideCollapsed(false);
  }, []);
  selectRef.current = select;

  const activate = useCallback(
    (node: string) => {
      const data = nodesById.get(node);
      if (!data) return;
      if (data.kind === "directory") {
        navigate({ level: "folders", focus: node, label: data.label ?? node });
        return;
      }
      if (data.kind === "community" || data.kind === "file") {
        navigate({ level: "symbols", focus: node, label: data.label ?? node });
        return;
      }
      if (data.kind === "package") return;
      if (data.path && onOpenFile) onOpenFile(data.path, data.line ?? null);
    },
    [navigate, nodesById, onOpenFile],
  );
  activateRef.current = activate;

  edgeRef.current = (edge, mode) => {
    const renderer = sigmaRef.current;
    const drawn = renderer?.getGraph();
    if (!drawn || !drawn.hasEdge(edge)) return;
    const [source, target] = drawn.extremities(edge);
    const kind = String(drawn.getEdgeAttribute(edge, "kind") ?? "") || null;
    if (mode === "leave") {
      setHoveredEdge(null);
    } else if (mode === "enter") {
      setHoveredEdge({ source, target, kind });
    } else {
      setSelected(null);
      setSelectedEdge({ source, target, kind });
    }
  };

  useEffect(() => {
    if (!selected || selected.startsWith("community:")) {
      setDetails(null);
      setDetailsError(null);
      return;
    }
    let cancelled = false;
    setDetailsError(null);
    backend
      .codeGraphNode(workspaceId, selected)
      .then((next) => {
        if (!cancelled) setDetails(next);
      })
      .catch((cause: unknown) => {
        if (cancelled) return;
        setDetails(null);
        setDetailsError(errorText(cause));
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId, selected]);

  const jumpTo = useCallback(
    (target: GraphNodeRef) => {
      setQuery("");
      setResults([]);
      if (graph.hasNode(target.id)) {
        select(target.id);
        centerOn(target.id);
        return;
      }
      setPendingSelect(target.id);
      navigate({ level: "symbols", focus: target.id, label: nodeName(target) });
    },
    [centerOn, graph, navigate, select],
  );

  useEffect(() => {
    if (!pendingSelect || !graph.hasNode(pendingSelect)) return;
    setSelected(pendingSelect);
    centerOn(pendingSelect);
    setPendingSelect(null);
  }, [graph, pendingSelect, centerOn]);

  // "Show in graph" from the file tree or editor.
  useEffect(() => {
    if (!focusRequest) return;
    const target = focusRequest.target;
    const id = /^(file|sym|pkg|dir|community):/.test(target) ? target : `file:${target}`;
    fitPendingRef.current = true;
    setTrail((current) => [
      current[0],
      { level: "symbols", focus: id, label: target.split("/").pop() ?? target },
    ]);
    setOverlay(null);
    setSelectedEdge(null);
    setPendingSelect(id);
    useCodeGraphLive.setState({ focus: null });
  }, [focusRequest]);

  // A highlight handed over from Insights.
  useEffect(() => {
    if (!highlight) return;
    setOverlay({
      kind: highlight.kind,
      ids: new Set(highlight.ids ?? []),
      paths: new Set(highlight.paths),
      label: highlight.label,
    });
    setStatus(highlight.label);
    onHighlightShown?.();
  }, [highlight, onHighlightShown]);

  // -- search ---------------------------------------------------------------

  useEffect(() => {
    const text = query.trim();
    if (text.length < 2) {
      setResults([]);
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      backend
        .codeGraphSearch(workspaceId, text, 12)
        .then((found) => {
          if (cancelled) return;
          setResults(found);
          setActiveResult(0);
        })
        .catch(() => {
          if (!cancelled) setResults([]);
        });
    }, 200);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [workspaceId, query]);

  const onSearchKey = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown" && results.length) {
      event.preventDefault();
      setActiveResult((index) => (index + 1) % results.length);
    } else if (event.key === "ArrowUp" && results.length) {
      event.preventDefault();
      setActiveResult((index) => (index - 1 + results.length) % results.length);
    } else if (event.key === "Enter" && results[activeResult]) {
      event.preventDefault();
      jumpTo(results[activeResult]);
    } else if (event.key === "Escape" && (query || results.length)) {
      // Clearing the search is all Escape does here; a full-window map
      // closes only on an Escape nothing else used.
      event.preventDefault();
      setQuery("");
      setResults([]);
    }
  };

  // -- actions --------------------------------------------------------------

  const showImpact = async (node: string) => {
    setStatus("Working out what depends on it…");
    try {
      const result = await backend.codeGraphImpact(workspaceId, node);
      setOverlay({
        kind: "impact",
        ids: new Set([node, ...result.nodes.map((item) => item.id)]),
        paths: new Set(result.files),
        label: "Impact",
      });
      setStatus(
        `${plural(result.count, "dependent")} across ${plural(result.file_count, "file")}` +
          (result.tests.length ? ` · ${plural(result.tests.length, "test file")}` : ""),
      );
    } catch (cause) {
      setStatus(errorText(cause));
    }
  };

  const showChanges = async () => {
    if (overlay?.kind === "changes") {
      clearOverlay();
      return;
    }
    setStatus("Working out what the changes reach…");
    try {
      const result = await backend.codeGraphImpactOfFiles(workspaceId, changedFiles);
      if (!result.changed.length) {
        setStatus("None of this conversation's changed files are in the code graph yet.");
        return;
      }
      setOverlay({
        kind: "changes",
        ids: new Set([
          ...result.changed.map((path) => `file:${path}`),
          ...result.nodes.map((item) => item.id),
        ]),
        paths: new Set([...result.changed, ...result.files]),
        primary: new Set(result.changed),
        label: "Changes",
      });
      const tests = result.tests.slice(0, 4).join(", ");
      setStatus(
        `${plural(result.changed.length, "changed file")} · ${plural(result.file_count, "file")} ${result.file_count === 1 ? "depends" : "depend"} on them` +
          (result.tests.length
            ? ` · tests: ${tests}${result.tests.length > 4 ? ` and ${result.tests.length - 4} more` : ""}`
            : ""),
      );
    } catch (cause) {
      setStatus(errorText(cause));
    }
  };

  const clearOverlay = () => {
    setOverlay(null);
    setStatus(null);
  };

  // The workspace's own code first; external packages after it.
  const ranked = useMemo(
    () =>
      [...(view?.nodes ?? [])].sort(
        (a, b) =>
          Number(a.kind === "package") - Number(b.kind === "package") ||
          b.rank - a.rank ||
          b.degree - a.degree,
      ),
    [view],
  );

  /**
   * Keys on a node in the list: arrows walk the list (each focused node is lit
   * on the map), Enter opens it, + / - / 0 zoom and fit, / searches.
   */
  const onNodeKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    const camera = sigmaRef.current?.getCamera();
    if (event.key === "+" || event.key === "=") void camera?.animatedZoom({ duration });
    else if (event.key === "-") void camera?.animatedUnzoom({ duration });
    else if (event.key === "0") void camera?.animatedReset({ duration });
    else if (event.key === "/") searchRef.current?.focus();
    else if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
      const items = [
        ...(event.currentTarget.closest("ul")?.querySelectorAll<HTMLButtonElement>("button") ?? []),
      ];
      const index = items.indexOf(event.currentTarget);
      const next =
        event.key === "Home"
          ? items[0]
          : event.key === "End"
            ? items[items.length - 1]
            : items[index + (event.key === "ArrowDown" ? 1 : -1)];
      next?.focus();
    } else {
      return;
    }
    event.preventDefault();
  };

  // -- render ---------------------------------------------------------------

  const selectedNode = selected ? nodesById.get(selected) : undefined;
  const liveFiles = Object.keys(touched);
  const labelOf = (id: string) => {
    const node = nodesById.get(id);
    return node?.label ?? id.replace(/^(file|sym|dir|pkg|community):/, "");
  };
  const onlyRoot = trail.length === 1;
  const focusNode = hovered ?? selected;
  const hoverNode = hoverCard ? nodesById.get(hoverCard.id) : undefined;
  const showDetails = Boolean(selectedEdge || (selected && (selectedNode || details)));
  const sideFolded = narrow && sideCollapsed;
  const toggleKey = () => {
    setKeyChoice(!keyOpen);
    rememberKeyChoice(!keyOpen);
  };

  return (
    <div ref={mapRef} className={`cg-map${narrow ? " cg-map-narrow" : ""}`}>
      <div className="cg-toolbar">
        <div className="cg-levels" role="group" aria-label="Zoom level">
          {(["clusters", "folders", "files"] as const).map((root) => (
            <button
              key={root}
              type="button"
              aria-pressed={onlyRoot && step.level === root}
              onClick={() => startAt(root)}
              title={
                root === "clusters"
                  ? "Groups of files that work closely together"
                  : root === "folders"
                    ? "The folder tree as an architecture diagram"
                    : "Every file, with what it imports and calls"
              }
            >
              {ROOT_STEPS[root].label}
            </button>
          ))}
        </div>
        <div className="cg-search">
          <Search size={13} aria-hidden />
          <input
            ref={searchRef}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={onSearchKey}
            placeholder="Find a symbol or file…"
            aria-label="Find in the code graph"
            role="combobox"
            aria-expanded={results.length > 0}
            aria-controls="cg-search-results"
            aria-autocomplete="list"
            aria-activedescendant={results.length ? `cg-result-${activeResult}` : undefined}
          />
          {results.length > 0 && (
            <ul id="cg-search-results" role="listbox" className="cg-results" aria-label="Matches">
              {results.map((result, index) => (
                <li
                  key={result.id}
                  id={`cg-result-${index}`}
                  role="option"
                  aria-selected={index === activeResult}
                  className={index === activeResult ? "active" : undefined}
                  onMouseDown={(event) => {
                    event.preventDefault();
                    jumpTo(result);
                  }}
                >
                  <span className="cg-result-name">{nodeName(result)}</span>
                  <span className="cg-result-meta">
                    {result.kind}
                    {result.path ? ` · ${result.path}${result.line ? `:${result.line}` : ""}` : ""}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="cg-actions">
          <button
            type="button"
            className="cg-tool"
            data-cg-filters
            aria-expanded={filtersOpen}
            aria-controls="cg-filters"
            onClick={() => {
              setFiltersOpen(!filtersOpen);
              setHelpOpen(false);
            }}
          >
            <SlidersHorizontal size={13} aria-hidden /> Filters
          </button>
          {changedFiles.length > 0 && (
            <button
              type="button"
              className="cg-tool cg-changes"
              aria-pressed={overlay?.kind === "changes"}
              onClick={() => void showChanges()}
              title="Light up the files this conversation changed and everything that depends on them"
            >
              <GitPullRequestDraft size={13} aria-hidden /> Changes ({changedFiles.length})
            </button>
          )}
          <button
            type="button"
            className="cg-tool cg-icon-tool"
            data-cg-help
            aria-expanded={helpOpen}
            aria-controls="cg-help"
            aria-label="How to read and use the map"
            title="How to read and use the map"
            onClick={() => {
              setHelpOpen(!helpOpen);
              if (!helpOpen) setFiltersOpen(false);
            }}
          >
            <CircleHelp size={14} aria-hidden />
          </button>
        </div>
      </div>

      {trail.length > 1 && (
        <nav className="cg-breadcrumb" aria-label="Map level">
          {trail.map((item, index) => (
            <span key={`${item.level}:${item.focus ?? ""}:${index}`} className="cg-crumb">
              {index > 0 && <ChevronRight size={12} aria-hidden />}
              {index === trail.length - 1 ? (
                <span aria-current="page">{item.label}</span>
              ) : (
                <button type="button" onClick={() => goBackTo(index)}>
                  {item.label}
                </button>
              )}
            </span>
          ))}
        </nav>
      )}

      {(status || overlay) && (
        <div className="cg-status" role="status">
          <span>{status}</span>
          {overlay && (
            <button type="button" onClick={clearOverlay} aria-label="Clear the highlight">
              <X size={12} aria-hidden />
            </button>
          )}
        </div>
      )}
      {liveFiles.length > 0 && (
        <div className="cg-live" role="status">
          <Zap size={12} aria-hidden /> Updated just now: {liveFiles.slice(0, 3).join(", ")}
          {liveFiles.length > 3 ? ` and ${liveFiles.length - 3} more` : ""}
        </div>
      )}

      <div className={`cg-body${sideFolded ? " cg-body-folded" : ""}`}>
        <div className="cg-stage">
          {webgl ? (
            <div className="cg-canvas" ref={containerRef} aria-hidden />
          ) : (
            <p className="cg-fallback">
              WebGL is not available here, so the map is shown as the list beside it.
            </p>
          )}
          {loading && (
            // A sketch of a graph while the real one loads: it holds the space,
            // so the map does not jump when it arrives.
            <div className="cg-overlay cg-skeleton" role="status">
              <span className="sr-only">Loading the map…</span>
              <i aria-hidden />
              <i aria-hidden />
              <i aria-hidden />
              <i aria-hidden />
              <i aria-hidden />
            </div>
          )}
          {!loading && error && (
            <div className="cg-overlay cg-overlay-error">
              <p>{error}</p>
              <button type="button" onClick={() => setRefreshKey((value) => value + 1)}>
                Retry
              </button>
            </div>
          )}
          {!loading && !error && view && view.nodes.length === 0 && (
            <div className="cg-overlay">Nothing to draw here.</div>
          )}
          {settling && !loading && (
            <span className="cg-settling" role="status">
              <Loader2 className="spin" size={12} aria-hidden /> Arranging…
            </span>
          )}
          {hoveredEdge && (
            <span className="cg-edge-tip" aria-hidden>
              {labelOf(hoveredEdge.source)} {VERB[hoveredEdge.kind ?? ""] ?? "→"}{" "}
              {labelOf(hoveredEdge.target)} — click for how
            </span>
          )}
          {webgl && focusNode && graph.hasNode(focusNode) && !hoveredEdge && (
            <span className="cg-direction-key" aria-hidden>
              <span>
                <i style={{ background: directionColor("uses", theme) }} />
                Uses
              </span>
              <span>
                <i style={{ background: directionColor("used-by", theme) }} />
                Used by
              </span>
            </span>
          )}
          {hoverCard && hoverNode && graph.hasNode(hoverCard.id) && (
            <div
              className="cg-hover-card"
              aria-hidden
              style={{
                left: Math.min(hoverCard.x + 14, Math.max(8, hoverCard.width - 248)),
                top:
                  hoverCard.y + 120 > hoverCard.height
                    ? Math.max(8, hoverCard.y - 104)
                    : hoverCard.y + 14,
              }}
            >
              <strong>{nodeName(hoverNode)}</strong>
              <span className="cg-hover-meta">
                {hoverNode.kind}
                {hoverNode.path && hoverNode.kind !== "directory" ? ` · ${hoverNode.path}` : ""}
                {hoverNode.line ? `:${hoverNode.line}` : ""}
              </span>
              <span className="cg-hover-links">
                <span>
                  <i style={{ background: directionColor("uses", theme) }} />
                  Uses {graph.outDegree(hoverCard.id)}
                </span>
                <span>
                  <i style={{ background: directionColor("used-by", theme) }} />
                  Used by {graph.inDegree(hoverCard.id)}
                </span>
              </span>
              <span className="cg-hover-hint">
                {hoverNode.kind === "package"
                  ? "Click for details"
                  : "Click for details · Double-click to open"}
              </span>
            </div>
          )}
          {webgl && (
            <div className="cg-zoom" role="group" aria-label="Zoom">
              <button
                type="button"
                aria-label="Zoom in"
                title="Zoom in (+)"
                onClick={() => void sigmaRef.current?.getCamera().animatedZoom({ duration })}
              >
                <ZoomIn size={14} aria-hidden />
              </button>
              <button
                type="button"
                aria-label="Zoom out"
                title="Zoom out (−)"
                onClick={() => void sigmaRef.current?.getCamera().animatedUnzoom({ duration })}
              >
                <ZoomOut size={14} aria-hidden />
              </button>
              <button
                type="button"
                aria-label="Fit the whole map"
                title="Fit the whole map (0)"
                onClick={() => void sigmaRef.current?.getCamera().animatedReset({ duration })}
              >
                <Maximize2 size={14} aria-hidden />
              </button>
            </div>
          )}
          <div className="cg-legends">
            <button
              type="button"
              className="cg-key-toggle"
              aria-expanded={keyOpen}
              onClick={toggleKey}
            >
              {keyOpen ? "Hide key" : "Key"}
            </button>
            {keyOpen && legend && legend.entries.length > 0 && (
              <ul className="cg-legend" aria-label="Colour key">
                {legend.entries.map((entry) => (
                  <li key={entry.key}>
                    <span className="cg-swatch" style={{ background: entry.color }} aria-hidden />
                    {entry.label}
                  </li>
                ))}
              </ul>
            )}
            {keyOpen && edgeGroupsInView.length > 0 && (
              <ul className="cg-legend cg-edge-legend" aria-label="Connection kinds">
                {edgeGroupsInView.map((item) => (
                  <li key={item.group} title={item.hint}>
                    <span
                      className="cg-edge-swatch"
                      style={{
                        background: edgeColor(
                          item.group === "inherits" ? "extends" : item.group,
                          theme,
                        ),
                      }}
                      aria-hidden
                    />
                    {item.label}
                  </li>
                ))}
              </ul>
            )}
          </div>

          {/* The filters float over the map instead of pushing it down. */}
          <div
            id="cg-filters"
            className="cg-display cg-card"
            ref={filtersRef}
            role="dialog"
            aria-labelledby="cg-filters-title"
            hidden={!filtersOpen}
          >
            <div className="cg-card-head">
              <strong id="cg-filters-title">Filters</strong>
              <button
                type="button"
                aria-label="Close the filters"
                onClick={() => setFiltersOpen(false)}
              >
                <X size={12} aria-hidden />
              </button>
            </div>
            <fieldset className="cg-hide">
              <legend>Hide</legend>
              {HIDDEN_OPTIONS.map((option) => (
                <label key={option.value} title={option.hint}>
                  <input
                    type="checkbox"
                    checked={hide.includes(option.value)}
                    onChange={(event) =>
                      setHide((current) =>
                        event.target.checked
                          ? [...current, option.value]
                          : current.filter((value) => value !== option.value),
                      )
                    }
                  />
                  {option.label}
                </label>
              ))}
            </fieldset>
          </div>

          <div
            id="cg-help"
            className="cg-help cg-card"
            ref={helpRef}
            role="dialog"
            aria-labelledby="cg-help-title"
            hidden={!helpOpen}
          >
            <div className="cg-card-head">
              <strong id="cg-help-title">Reading the map</strong>
              <button type="button" aria-label="Close the help" onClick={() => setHelpOpen(false)}>
                <X size={12} aria-hidden />
              </button>
            </div>
            <ul>
              <li>
                A dot is a file, a symbol, a folder or an area; bigger means more connected. Areas
                are coloured by area, everything else by its top folder.
              </li>
              <li>
                Point at one to see what it <em>uses</em> and what <em>uses it</em>; click for its
                details, double-click to open it.
              </li>
              <li>Click a line between two dots to see exactly how they connect.</li>
              <li>Drag to move around, scroll or pinch to zoom.</li>
              <li>
                In the list: arrow keys walk it and light each node on the map, Enter opens it, +
                and − zoom, 0 fits, / searches.
              </li>
            </ul>
          </div>
        </div>

        <aside className="cg-side" aria-label="Graph details">
          {narrow && (
            <button
              type="button"
              className="cg-side-toggle"
              aria-expanded={!sideCollapsed}
              onClick={() => setSideCollapsed((value) => !value)}
            >
              {sideCollapsed ? (
                <PanelBottomOpen size={14} aria-hidden />
              ) : (
                <PanelBottomClose size={14} aria-hidden />
              )}
              {sideCollapsed
                ? showDetails
                  ? "Show details"
                  : "Show the list"
                : showDetails
                  ? "Hide details"
                  : "Hide the list"}
            </button>
          )}
          {!sideFolded && view?.truncated && (
            <p className="cg-note">
              Showing the {plural(view.nodes.length, "most connected node")}. Narrow it by opening
              an area, a folder or a file.
            </p>
          )}
          {sideFolded ? null : selectedEdge ? (
            <EdgeDetails
              workspaceId={workspaceId}
              source={selectedEdge.source}
              target={selectedEdge.target}
              sourceLabel={labelOf(selectedEdge.source)}
              targetLabel={labelOf(selectedEdge.target)}
              onClose={() => setSelectedEdge(null)}
              onOpen={onOpenFile}
              onJump={(item) => jumpTo(item)}
            />
          ) : selected && (selectedNode || details) ? (
            <NodeDetails
              workspaceId={workspaceId}
              node={selectedNode}
              details={details}
              error={detailsError}
              onClose={() => select(null)}
              onOpen={onOpenFile ? (path, line) => onOpenFile(path, line) : undefined}
              onExplore={() => selected && activate(selected)}
              onFocus={() =>
                selected &&
                navigate({
                  level: "symbols",
                  focus: selected,
                  label: nodeName(details ?? selectedNode ?? { id: selected }),
                })
              }
              onImpact={() => selected && void showImpact(selected)}
              onJump={(item) => jumpTo(item)}
              onConnection={(item, direction) =>
                selected &&
                setSelectedEdge(
                  direction === "out"
                    ? { source: selected, target: item.id, kind: item.edge }
                    : { source: item.id, target: selected, kind: item.edge },
                )
              }
              onAsk={
                onAsk
                  ? () => {
                      const subject = details ?? selectedNode;
                      if (subject) {
                        onAsk(
                          askPrompt({
                            kind: subject.kind,
                            label: subject.label,
                            qualname: "qualname" in subject ? subject.qualname : null,
                            path: subject.path,
                            line: subject.line,
                          }),
                        );
                      }
                    }
                  : undefined
              }
            />
          ) : (
            <>
              <h4 id="cg-node-list-label">
                {step.level === "clusters"
                  ? "Areas"
                  : step.level === "folders"
                    ? "Folders and files"
                    : "Nodes"}{" "}
                ({view?.nodes.length ?? 0})
              </h4>
              <ul className="cg-node-list" aria-labelledby="cg-node-list-label">
                {ranked.slice(0, LIST_LIMIT).map((node) => (
                  <li key={node.id}>
                    <button
                      type="button"
                      aria-pressed={node.id === selected}
                      onClick={() => {
                        select(node.id);
                        centerOn(node.id);
                      }}
                      onDoubleClick={() => activate(node.id)}
                      onKeyDown={onNodeKey}
                      onFocus={() => {
                        setHovered(node.id);
                        centerOn(node.id);
                      }}
                      onBlur={() => setHovered(null)}
                    >
                      <span
                        className="cg-swatch"
                        style={{ background: legend?.colorOf(node) }}
                        aria-hidden
                      />
                      <span className="cg-node-name">{node.label ?? node.id}</span>
                      <span className="cg-node-meta">{nodeMeta(node)}</span>
                    </button>
                  </li>
                ))}
              </ul>
              {ranked.length > LIST_LIMIT && (
                <p className="cg-note">
                  {plural(ranked.length - LIST_LIMIT, "more node")} — use search to reach them.
                </p>
              )}
            </>
          )}
        </aside>
      </div>
    </div>
  );
}

function nodeMeta(node: CodeGraphViewNode): string {
  if (node.kind === "community") return plural(node.size ?? 0, "file");
  if (node.kind === "directory") {
    return `${plural(node.size ?? 0, "file")}${node.context ? " · elsewhere" : ""}`;
  }
  if (node.kind === "package") return "external";
  return `${node.kind ?? ""} · ${plural(node.degree, "link")}`;
}
