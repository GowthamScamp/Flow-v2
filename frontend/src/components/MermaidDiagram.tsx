import { useEffect, useId, useState } from "react";
import { useDarkTheme } from "../hooks/useDarkTheme";

/** The width Mermaid drew it at. Its SVG only says "100%" and the shape. */
function drawnWidth(svg: string): number | null {
  const box = /^<svg[^>]*\sviewBox="[-\d.]+[ ,]+[-\d.]+[ ,]+([\d.]+)[ ,]+[\d.]+"/.exec(svg);
  return box ? Math.ceil(Number(box[1])) : null;
}

/** Quiet boxes for a dark page; the diagram is an image, so no page colours reach it. */
const DARK_DIAGRAM = {
  dropShadow: "none",
  useGradient: false,
  mainBkg: "#343431",
  nodeBorder: "#7a7972",
  lineColor: "#c2c0b6",
  textColor: "#faf9f5",
  nodeTextColor: "#faf9f5",
  edgeLabelBackground: "#30302e",
  clusterBkg: "#2b2b29",
  clusterBorder: "#54534e",
};

/**
 * A Mermaid diagram from model output, shown as an image.
 *
 * Mermaid renders with `securityLevel: "strict"` (no click handlers, no HTML
 * labels), and the SVG it returns is displayed through an `<img>` data URL, so
 * nothing in it can run script or touch the page. Anything that fails to parse
 * falls back to the source, which is what the reader needs to fix it.
 */
export default function MermaidDiagram({ code }: { code: string }) {
  const id = useId().replace(/[^a-zA-Z0-9]/g, "");
  const [drawn, setDrawn] = useState<{ url: string; width: number | null } | null>(null);
  const [failed, setFailed] = useState(false);
  const dark = useDarkTheme();

  useEffect(() => {
    let active = true;
    setFailed(false);
    void (async () => {
      const { default: mermaid } = await import("mermaid");
      mermaid.initialize({
        startOnLoad: false,
        securityLevel: "strict",
        theme: dark ? "dark" : "default",
        // Its own dark theme puts a white glow around every box and lets the border fade.
        ...(dark && { themeVariables: DARK_DIAGRAM }),
        htmlLabels: false,
        flowchart: { htmlLabels: false },
        // Mermaid's default is ELK, a separate 1.4 MiB engine this build leaves
        // out (vite.config.ts): no flowchart, state or class diagram was drawn.
        layout: "dagre",
        // Its own list, and the layout: a diagram that asks for ELK is drawn too.
        secure: [
          "secure",
          "securityLevel",
          "startOnLoad",
          "maxTextSize",
          "suppressErrorRendering",
          "maxEdges",
          "layout",
        ],
        maxTextSize: 50_000,
        // Its own error picture is drawn into the page body, outside the reply.
        suppressErrorRendering: true,
      });
      const { svg } = await mermaid.render(`mermaid-${id}`, code);
      if (!active) return;
      setDrawn({
        url: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`,
        width: drawnWidth(svg),
      });
    })().catch(() => {
      if (active) setFailed(true);
    });
    return () => {
      active = false;
    };
  }, [code, dark, id]);

  if (failed) {
    return (
      <>
        <p className="mermaid-error">This diagram could not be drawn; its source is below.</p>
        <pre>
          <code>{code}</code>
        </pre>
      </>
    );
  }
  if (!drawn) return <p className="mermaid-loading">Drawing diagram…</p>;
  return (
    <div className="mermaid-figure">
      <img
        className="mermaid-diagram"
        src={drawn.url}
        alt="Diagram"
        // At its own size: without one, two boxes were stretched over the whole
        // answer, and a chart from top to bottom was several screens tall.
        style={drawn.width === null ? undefined : { width: drawn.width }}
      />
    </div>
  );
}
