import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent as ReactMouseEvent,
} from "react";
import Graph from "graphology";
// Type-only: the module itself is loaded on demand (see the renderer effect).
import type Sigma from "sigma";
import type { Attributes } from "graphology-types";
import {
  ChevronRight,
  Crosshair,
  Download,
  ExternalLink,
  Loader2,
  Maximize2,
  Route,
  Search,
  Target,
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
  GraphHop,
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
import {
  buildLegend,
  downloadBlob,
  mix,
  readGraphTheme,
  sizeScale,
  toSvg,
  type ColorBy,
  type GraphTheme,
  type SizeBy,
} from "./graphStyle";

/**
 * The code map: the workspace graph drawn with WebGL (Sigma + graphology).
 *
 * Semantic zoom is three levels -- areas (communities), files, symbols -- and
 * a breadcrumb walks back out. Layouts run in a Worker. Everything the canvas
 * offers is also reachable from the node list and details beside it, which is
 * the accessible interface and the one the tests drive; without WebGL (jsdom,
 * a GPU-less session) that list is the map.
 */

interface Step {
  level: CodeGraphLevel;
  focus: string | null;
  label: string;
}

export interface GraphHighlight {
  kind: "cycle" | "impact" | "path";
  paths: string[];
  ids?: string[];
  label: string;
}

interface Overlay {
  kind: GraphHighlight["kind"];
  ids: Set<string>;
  paths: Set<string>;
  label: string;
}

const SYNC_ITERATIONS = 80;
const LIST_LIMIT = 300;
const HIDDEN_OPTIONS: { value: CodeGraphHidden; label: string }[] = [
  { value: "tests", label: "Tests" },
  { value: "vendored", label: "Vendored" },
  { value: "generated", label: "Generated" },
];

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
    default:
      return mix(theme.line, theme.surface, 0.15);
  }
}

function plural(count: number, singular: string, pluralForm = `${singular}s`): string {
  return `${count.toLocaleString()} ${count === 1 ? singular : pluralForm}`;
}

function nodeName(node: { qualname?: string | null; label?: string | null; id: string }): string {
  return node.qualname ?? node.label ?? node.id;
}

export function CodeGraphMap({
  workspaceId,
  initialLevel = "files",
  onOpenFile,
  highlight,
  onHighlightShown,
}: {
  workspaceId: string;
  initialLevel?: CodeGraphLevel;
  onOpenFile?: (path: string, line: number | null) => void;
  /** Something to show on the map (an import cycle from Insights, say). */
  highlight?: GraphHighlight | null;
  onHighlightShown?: () => void;
}) {
  const reducedMotion = useMediaQuery("(prefers-reduced-motion: reduce)");
  const duration = reducedMotion ? 0 : 350;
  const webgl = useMemo(() => webglAvailable(), []);

  const [trail, setTrail] = useState<Step[]>([
    { level: initialLevel, focus: null, label: initialLevel === "clusters" ? "Areas" : "Files" },
  ]);
  const step = trail[trail.length - 1];
  const [depth, setDepth] = useState(1);
  const [hide, setHide] = useState<CodeGraphHidden[]>(["vendored", "generated"]);
  const [colorBy, setColorBy] = useState<ColorBy>("community");
  const [sizeBy, setSizeBy] = useState<SizeBy>("degree");
  const [layoutMode, setLayoutMode] = useState<LayoutMode>("force");
  const [view, setView] = useState<CodeGraphView | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [positions, setPositions] = useState<Positions>({});
  const [settling, setSettling] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [hovered, setHovered] = useState<string | null>(null);
  const [details, setDetails] = useState<CodeGraphDetails | null>(null);
  const [detailsError, setDetailsError] = useState<string | null>(null);
  const [overlay, setOverlay] = useState<Overlay | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [pathSource, setPathSource] = useState<string | null>(null);
  const [pathHops, setPathHops] = useState<GraphHop[] | null>(null);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<GraphNodeRef[]>([]);
  const [activeResult, setActiveResult] = useState(0);
  const [pendingSelect, setPendingSelect] = useState<string | null>(null);
  const [theme, setTheme] = useState<GraphTheme>(() => readGraphTheme(document.documentElement));
  const [refreshKey, setRefreshKey] = useState(0);

  const liveVersion = useCodeGraphLive((state) => state.version);
  const touched = useCodeGraphLive((state) => state.touched);
  const focusRequest = useCodeGraphLive((state) => state.focus);

  const containerRef = useRef<HTMLDivElement | null>(null);
  const minimapRef = useRef<HTMLCanvasElement | null>(null);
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
        depth,
        hide: hideKey ? (hideKey.split(",") as CodeGraphHidden[]) : [],
      })
      .then((next) => {
        if (!cancelled) setView(next);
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
  }, [workspaceId, step.level, step.focus, depth, hideKey, refreshKey]);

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

  const radialCenter = layoutMode === "radial" ? (selected ?? step.focus) : null;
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
      center: radialCenter,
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
  }, [view, layoutMode, radialCenter, runLayout]);

  // -- the drawn graph -------------------------------------------------------

  const legend = useMemo(
    () => (view ? buildLegend(view.nodes, colorBy, theme) : null),
    [view, colorBy, theme],
  );
  const nodesById = useMemo(
    () => new Map((view?.nodes ?? []).map((node) => [node.id, node])),
    [view],
  );

  const graph = useMemo(() => {
    const drawn = new Graph({ type: "directed", multi: false, allowSelfLoops: false });
    if (!view || !legend) return drawn;
    const size = sizeScale(view.nodes, sizeBy);
    for (const node of view.nodes) {
      const point = positions[node.id];
      if (!point) continue;
      drawn.addNode(node.id, {
        x: point.x,
        y: point.y,
        size: size(node),
        color: legend.colorOf(node),
        label: node.label ?? node.id,
        kind: node.kind,
        path: node.path,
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
  }, [view, positions, legend, sizeBy, theme]);

  // -- renderer -------------------------------------------------------------

  const selectRef = useRef<(node: string | null) => void>(() => undefined);
  const activateRef = useRef<(node: string) => void>(() => undefined);
  const minimapDrawRef = useRef<() => void>(() => undefined);

  const [rendererReady, setRendererReady] = useState(false);
  useEffect(() => {
    if (!webgl) return;
    let cancelled = false;
    let created: Sigma | null = null;
    // Sigma touches WebGL2RenderingContext when its module evaluates, so it is
    // imported only once WebGL is known to exist.
    void import("sigma").then(({ default: SigmaRenderer }) => {
      const container = containerRef.current;
      if (cancelled || !container) return;
      const renderer = new SigmaRenderer(new Graph(), container, {
        defaultEdgeType: "arrow",
        renderEdgeLabels: false,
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
      renderer.on("enterNode", ({ node }) => setHovered(node));
      renderer.on("leaveNode", () => setHovered(null));
      renderer.on("clickNode", ({ node }) => selectRef.current(node));
      renderer.on("doubleClickNode", (event) => {
        event.preventSigmaDefault();
        activateRef.current(event.node);
      });
      renderer.on("clickStage", () => selectRef.current(null));
      renderer.getCamera().on("updated", () => minimapDrawRef.current());
      setRendererReady(true);
    });
    return () => {
      cancelled = true;
      created?.kill();
      sigmaRef.current = null;
      setRendererReady(false);
    };
  }, [webgl]);

  useEffect(() => {
    const renderer = sigmaRef.current;
    if (!renderer) return;
    renderer.setSetting("labelColor", { color: theme.text });
    renderer.setGraph(graph);
    renderer.refresh();
    if (fitPendingRef.current && graph.order > 0) {
      fitPendingRef.current = false;
      void renderer.getCamera().animatedReset({ duration: 0 });
    }
    minimapDrawRef.current();
  }, [graph, theme, rendererReady]);

  const centerOn = useCallback(
    (node: string) => {
      const renderer = sigmaRef.current;
      const display = renderer?.getNodeDisplayData(node);
      if (!renderer || !display) return;
      const camera = renderer.getCamera();
      void camera.animate(
        { x: display.x, y: display.y, ratio: Math.min(camera.ratio, 0.4) },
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
          else if (overlay.kind === "path") result.color = theme.accent;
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
      if (neighbours && focusNode) {
        if (source !== focusNode && target !== focusNode) result.hidden = true;
        else result.size = Number(data.size ?? 1) * 1.6;
      } else if (overlay) {
        const keep =
          inOverlay(source, drawn.getNodeAttributes(source)) &&
          inOverlay(target, drawn.getNodeAttributes(target));
        if (!keep) result.color = fade(data.color);
      }
      return result;
    });
  }, [graph, hovered, selected, overlay, touched, theme, rendererReady]);

  // -- minimap --------------------------------------------------------------

  const bounds = useMemo(() => {
    const points = Object.values(positions);
    if (!points.length) return null;
    const xs = points.map((point) => point.x);
    const ys = points.map((point) => point.y);
    return {
      minX: Math.min(...xs),
      maxX: Math.max(...xs),
      minY: Math.min(...ys),
      maxY: Math.max(...ys),
    };
  }, [positions]);

  minimapDrawRef.current = () => {
    const canvas = minimapRef.current;
    const renderer = sigmaRef.current;
    if (!canvas || !renderer || !bounds) return;
    const context = canvas.getContext("2d");
    if (!context) return;
    const { width, height } = canvas;
    const pad = 6;
    const spanX = Math.max(1, bounds.maxX - bounds.minX);
    const spanY = Math.max(1, bounds.maxY - bounds.minY);
    const scale = Math.min((width - pad * 2) / spanX, (height - pad * 2) / spanY);
    const toMini = (x: number, y: number) => ({
      x: pad + (x - bounds.minX) * scale,
      y: height - pad - (y - bounds.minY) * scale,
    });
    context.clearRect(0, 0, width, height);
    context.fillStyle = theme.faint;
    for (const point of Object.values(positions)) {
      const at = toMini(point.x, point.y);
      context.fillRect(at.x, at.y, 1.5, 1.5);
    }
    const dimensions = renderer.getDimensions();
    const topLeft = renderer.viewportToGraph({ x: 0, y: 0 });
    const bottomRight = renderer.viewportToGraph({ x: dimensions.width, y: dimensions.height });
    const a = toMini(topLeft.x, topLeft.y);
    const b = toMini(bottomRight.x, bottomRight.y);
    context.strokeStyle = theme.accent;
    context.lineWidth = 1.5;
    context.strokeRect(
      Math.min(a.x, b.x),
      Math.min(a.y, b.y),
      Math.abs(b.x - a.x),
      Math.abs(b.y - a.y),
    );
  };

  const onMinimapClick = (event: ReactMouseEvent<HTMLCanvasElement>) => {
    const canvas = minimapRef.current;
    const renderer = sigmaRef.current;
    if (!canvas || !renderer || !bounds) return;
    const rect = canvas.getBoundingClientRect();
    const pad = 6;
    const spanX = Math.max(1, bounds.maxX - bounds.minX);
    const spanY = Math.max(1, bounds.maxY - bounds.minY);
    const scale = Math.min((canvas.width - pad * 2) / spanX, (canvas.height - pad * 2) / spanY);
    const x = ((event.clientX - rect.left) * canvas.width) / rect.width;
    const y = ((event.clientY - rect.top) * canvas.height) / rect.height;
    const graphPoint = {
      x: bounds.minX + (x - pad) / scale,
      y: bounds.minY + (canvas.height - pad - y) / scale,
    };
    const framed = renderer.viewportToFramedGraph(renderer.graphToViewport(graphPoint));
    void renderer.getCamera().animate({ x: framed.x, y: framed.y }, { duration });
  };

  // -- selection, navigation ------------------------------------------------

  const navigate = useCallback((next: Step) => {
    fitPendingRef.current = true;
    setTrail((current) => [...current, next]);
    setSelected(null);
    setOverlay(null);
    setStatus(null);
    setPathHops(null);
  }, []);

  const goBackTo = (index: number) => {
    fitPendingRef.current = true;
    setTrail((current) => current.slice(0, index + 1));
    setSelected(null);
    setOverlay(null);
    setStatus(null);
    setPathHops(null);
  };

  const showPath = useCallback(
    async (source: string, target: string) => {
      setStatus("Finding a path…");
      try {
        const hops = await backend.codeGraphPath(workspaceId, source, target);
        if (!hops.length) {
          setStatus("No connection found between them.");
          setPathHops(null);
          return;
        }
        setPathHops(hops);
        setOverlay({
          kind: "path",
          ids: new Set(hops.map((hop) => hop.id)),
          paths: new Set(hops.map((hop) => hop.path).filter((path): path is string => !!path)),
          label: `Path: ${plural(hops.length - 1, "hop")}`,
        });
        setStatus(
          `${nodeName(hops[0])} → ${nodeName(hops[hops.length - 1])}: ${plural(hops.length - 1, "hop")}`,
        );
      } catch (cause) {
        setStatus(errorText(cause));
      }
    },
    [workspaceId],
  );

  const select = useCallback(
    (node: string | null) => {
      setSelected(node);
      if (node && pathSource && node !== pathSource) {
        const source = pathSource;
        setPathSource(null);
        void showPath(source, node);
      }
    },
    [pathSource, showPath],
  );
  selectRef.current = select;

  const activate = useCallback(
    (node: string) => {
      const data = nodesById.get(node);
      if (!data) return;
      if (data.kind === "community" || data.kind === "file") {
        navigate({ level: "symbols", focus: node, label: data.label ?? node });
        return;
      }
      if (data.kind === "package" || data.kind === "directory") return;
      if (data.path && onOpenFile) onOpenFile(data.path, data.line ?? null);
    },
    [navigate, nodesById, onOpenFile],
  );
  activateRef.current = activate;

  useEffect(() => {
    if (!selected || selected.startsWith("community:") || selected.startsWith("dir:")) {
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
    } else if (event.key === "Escape") {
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

  const clearOverlay = () => {
    setOverlay(null);
    setStatus(null);
    setPathHops(null);
    setPathSource(null);
  };

  const exportAs = async (format: string) => {
    try {
      if (format === "json") {
        const data = await backend.codeGraphExport(workspaceId);
        downloadBlob(
          new Blob([JSON.stringify(data, null, 1)], { type: "application/json" }),
          "code-graph.json",
        );
      } else if (format === "graphml") {
        downloadBlob(await backend.codeGraphGraphml(workspaceId), "code-graph.graphml");
      } else if (format === "svg") {
        const nodes = graph.mapNodes((id, attributes) => ({
          id,
          label: String(attributes.label ?? id),
          x: Number(attributes.x),
          y: Number(attributes.y),
          size: Number(attributes.size),
          color: String(attributes.color),
        }));
        const edges = graph.mapEdges((_edge, _attributes, source, target) => ({ source, target }));
        downloadBlob(
          new Blob([toSvg(nodes, edges, theme)], { type: "image/svg+xml" }),
          "code-graph.svg",
        );
      } else if (format === "png") {
        const renderer = sigmaRef.current;
        if (!renderer) return;
        // Composite the layers right after a render, before the WebGL buffers
        // are presented and cleared.
        renderer.refresh();
        const { width, height } = renderer.getDimensions();
        const ratio = window.devicePixelRatio || 1;
        const canvas = document.createElement("canvas");
        canvas.width = Math.round(width * ratio);
        canvas.height = Math.round(height * ratio);
        const context = canvas.getContext("2d");
        if (!context) return;
        context.fillStyle = theme.surface;
        context.fillRect(0, 0, canvas.width, canvas.height);
        for (const layer of Object.values(renderer.getCanvases())) {
          context.drawImage(layer, 0, 0, canvas.width, canvas.height);
        }
        canvas.toBlob((blob) => {
          if (blob) downloadBlob(blob, "code-graph.png");
        });
      }
    } catch (cause) {
      setStatus(`Export failed: ${errorText(cause)}`);
    }
  };

  const ranked = useMemo(
    () => [...(view?.nodes ?? [])].sort((a, b) => b.rank - a.rank || b.degree - a.degree),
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
  const focusIsNode =
    step.level === "symbols" &&
    step.focus &&
    !step.focus.startsWith("community:") &&
    !step.focus.startsWith("file:");

  return (
    <div className="cg-map">
      <div className="cg-toolbar">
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
        <div className="cg-levels" role="group" aria-label="Zoom level">
          <button
            type="button"
            aria-pressed={trail.length === 1 && step.level === "clusters"}
            onClick={() => {
              fitPendingRef.current = true;
              setTrail([{ level: "clusters", focus: null, label: "Areas" }]);
              setSelected(null);
              setOverlay(null);
            }}
          >
            Areas
          </button>
          <button
            type="button"
            aria-pressed={trail.length === 1 && step.level === "files"}
            onClick={() => {
              fitPendingRef.current = true;
              setTrail([{ level: "files", focus: null, label: "Files" }]);
              setSelected(null);
              setOverlay(null);
            }}
          >
            Files
          </button>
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
      </div>

      <div className="cg-controls">
        <label>
          Layout
          <select
            value={layoutMode}
            onChange={(event) => setLayoutMode(event.target.value as LayoutMode)}
          >
            <option value="force">Force</option>
            <option value="hierarchy">Hierarchy</option>
            <option value="radial">Radial</option>
          </select>
        </label>
        <label>
          Colour
          <select value={colorBy} onChange={(event) => setColorBy(event.target.value as ColorBy)}>
            <option value="community">Community</option>
            <option value="directory">Folder</option>
            <option value="language">Language</option>
          </select>
        </label>
        <label>
          Size
          <select value={sizeBy} onChange={(event) => setSizeBy(event.target.value as SizeBy)}>
            <option value="degree">Links</option>
            <option value="rank">Importance</option>
            <option value="loc">Lines of code</option>
          </select>
        </label>
        {focusIsNode && (
          <label>
            Hops
            <select value={depth} onChange={(event) => setDepth(Number(event.target.value))}>
              {[1, 2, 3].map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
        )}
        <fieldset className="cg-hide">
          <legend>Hide</legend>
          {HIDDEN_OPTIONS.map((option) => (
            <label key={option.value}>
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
        <div className="cg-zoom" role="group" aria-label="Zoom">
          <button
            type="button"
            aria-label="Zoom in"
            onClick={() => void sigmaRef.current?.getCamera().animatedZoom({ duration })}
          >
            <ZoomIn size={13} aria-hidden />
          </button>
          <button
            type="button"
            aria-label="Zoom out"
            onClick={() => void sigmaRef.current?.getCamera().animatedUnzoom({ duration })}
          >
            <ZoomOut size={13} aria-hidden />
          </button>
          <button
            type="button"
            aria-label="Fit the whole map"
            onClick={() => void sigmaRef.current?.getCamera().animatedReset({ duration })}
          >
            <Maximize2 size={13} aria-hidden />
          </button>
        </div>
        <label className="cg-export">
          <Download size={13} aria-hidden />
          <select
            aria-label="Export the graph"
            value=""
            onChange={(event) => {
              const format = event.target.value;
              event.target.value = "";
              if (format) void exportAs(format);
            }}
          >
            <option value="">Export…</option>
            {webgl && <option value="png">PNG image</option>}
            <option value="svg">SVG image</option>
            <option value="json">JSON</option>
            <option value="graphml">GraphML</option>
          </select>
        </label>
      </div>

      {(status || overlay || pathSource) && (
        <div className="cg-status" role="status">
          <span>
            {pathSource
              ? `Path from ${nodeName(nodesById.get(pathSource) ?? { id: pathSource })}: select where it should end.`
              : status}
          </span>
          {(overlay || pathSource) && (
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

      <div className="cg-body">
        <div className="cg-stage">
          {webgl ? (
            <div className="cg-canvas" ref={containerRef} aria-hidden />
          ) : (
            <p className="cg-fallback">
              WebGL is not available here, so the map is shown as the list beside it.
            </p>
          )}
          {loading && (
            <div className="cg-overlay">
              <Loader2 className="spin" size={16} aria-hidden /> Loading the map…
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
          {webgl && (
            <canvas
              ref={minimapRef}
              className="cg-minimap"
              width={160}
              height={110}
              onClick={onMinimapClick}
              aria-hidden
            />
          )}
          {legend && legend.entries.length > 0 && (
            <ul className="cg-legend" aria-label="Colour key">
              {legend.entries.map((entry) => (
                <li key={entry.key}>
                  <span className="cg-swatch" style={{ background: entry.color }} aria-hidden />
                  {entry.label}
                </li>
              ))}
            </ul>
          )}
        </div>

        <aside className="cg-side" aria-label="Graph details">
          {view?.truncated && (
            <p className="cg-note">
              Showing the {plural(view.nodes.length, "most connected node")}. Narrow it by opening
              an area or a file.
            </p>
          )}
          {selected && (selectedNode || details) ? (
            <NodeDetails
              node={selectedNode}
              details={details}
              error={detailsError}
              pathHops={pathHops}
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
              onPathFrom={() => {
                setPathSource(selected);
                setStatus(null);
              }}
              onJump={(item) => jumpTo(item)}
            />
          ) : (
            <>
              <p className="cg-note">
                Arrow keys walk the list and light each node on the map; Enter opens it; + and −
                zoom, 0 fits, / searches.
              </p>
              <h4 id="cg-node-list-label">
                {step.level === "clusters" ? "Areas" : "Nodes"} ({view?.nodes.length ?? 0})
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
  if (node.kind === "package") return "external";
  return `${node.kind ?? ""} · ${plural(node.degree, "link")}`;
}

function RefList({
  title,
  items,
  onJump,
}: {
  title: string;
  items: GraphNodeRef[];
  onJump: (item: GraphNodeRef) => void;
}) {
  if (!items.length) return null;
  return (
    <section className="cg-refs">
      <h5>
        {title} <span>({items.length})</span>
      </h5>
      <ul>
        {items.slice(0, 25).map((item) => (
          <li key={`${title}:${item.id}`}>
            <button type="button" onClick={() => onJump(item)} title={item.path ?? item.id}>
              {nodeName(item)}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function NodeDetails({
  node,
  details,
  error,
  pathHops,
  onClose,
  onOpen,
  onExplore,
  onFocus,
  onImpact,
  onPathFrom,
  onJump,
}: {
  node: CodeGraphViewNode | undefined;
  details: CodeGraphDetails | null;
  error: string | null;
  pathHops: GraphHop[] | null;
  onClose: () => void;
  onOpen?: (path: string, line: number | null) => void;
  onExplore: () => void;
  onFocus: () => void;
  onImpact: () => void;
  onPathFrom: () => void;
  onJump: (item: GraphNodeRef) => void;
}) {
  const kind = details?.kind ?? node?.kind;
  const path = details?.path ?? node?.path ?? null;
  const line = details?.line ?? node?.line ?? null;
  const name = details ? nodeName(details) : (node?.label ?? node?.id ?? "");
  const signature =
    typeof details?.attributes.signature === "string" ? details.attributes.signature : "";
  const doc = typeof details?.attributes.doc === "string" ? details.attributes.doc : "";
  return (
    <div className="cg-details" role="region" aria-label={`Details for ${name}`}>
      <div className="cg-details-head">
        <strong>{name}</strong>
        <button type="button" onClick={onClose} aria-label="Close details">
          <X size={12} aria-hidden />
        </button>
      </div>
      <p className="cg-details-meta">
        {kind}
        {path ? ` · ${path}${line ? `:${line}` : ""}` : ""}
      </p>
      {signature && <pre className="cg-signature">{signature}</pre>}
      {doc && <p className="cg-doc">{doc}</p>}
      <div className="cg-details-actions">
        {onOpen && path && kind !== "package" && (
          <button type="button" onClick={() => onOpen(path, line)}>
            <ExternalLink size={12} aria-hidden /> Open
          </button>
        )}
        {(kind === "file" || kind === "community") && (
          <button type="button" onClick={onExplore}>
            <Crosshair size={12} aria-hidden /> Explore
          </button>
        )}
        {kind !== "community" && (
          <>
            <button type="button" onClick={onFocus}>
              <Target size={12} aria-hidden /> Neighbours
            </button>
            <button type="button" onClick={onImpact}>
              <Zap size={12} aria-hidden /> Impact
            </button>
            <button type="button" onClick={onPathFrom}>
              <Route size={12} aria-hidden /> Path from here
            </button>
          </>
        )}
      </div>
      {error && <p className="graph-panel-error">{error}</p>}
      {pathHops && (
        <ol className="cg-path" aria-label="Path">
          {pathHops.map((hop, index) => (
            <li key={`${hop.id}:${index}`}>
              {hop.via && (
                <span className="cg-path-via">
                  {hop.via.direction === "forward" ? "→" : "←"} {hop.via.kind}
                </span>
              )}
              <button type="button" onClick={() => onJump(hop)}>
                {nodeName(hop)}
              </button>
            </li>
          ))}
        </ol>
      )}
      {details && (
        <>
          <RefList title="Called by" items={details.callers} onJump={onJump} />
          <RefList title="Calls" items={details.callees} onJump={onJump} />
          <RefList title="Imports" items={details.imports} onJump={onJump} />
          <RefList title="Imported by" items={details.imported_by} onJump={onJump} />
          <RefList title="Extends" items={details.extends} onJump={onJump} />
          <RefList title="Subclasses" items={details.subclasses} onJump={onJump} />
          <RefList title="Tested by" items={details.tested_by} onJump={onJump} />
          <RefList title="Contains" items={details.contains} onJump={onJump} />
        </>
      )}
    </div>
  );
}
