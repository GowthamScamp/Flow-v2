import { useEffect, useId, useState } from "react";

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
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    setFailed(false);
    void (async () => {
      const { default: mermaid } = await import("mermaid");
      const dark = document.documentElement.dataset.theme === "dark";
      mermaid.initialize({
        startOnLoad: false,
        securityLevel: "strict",
        theme: dark ? "dark" : "default",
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
      if (active) setUrl(`data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`);
    })().catch(() => {
      if (active) setFailed(true);
    });
    return () => {
      active = false;
    };
  }, [code, id]);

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
  if (!url) return <p className="mermaid-loading">Drawing diagram…</p>;
  return <img className="mermaid-diagram" src={url} alt="Diagram" />;
}
