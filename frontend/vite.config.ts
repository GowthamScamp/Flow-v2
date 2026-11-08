import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { flowLicense } from "./licensePlugin";

const ELK_STUB = "\0flow-mermaid-elk-stub";

/**
 * Mermaid ships its optional ELK layout engine (1.4 MiB) as a lazy chunk. This
 * app never asks for that layout, so the chunk is replaced with a stub that
 * fails the same way an unknown layout does; a diagram that requests ELK falls
 * back to showing its source. Every default layout is unaffected.
 */
function dropMermaidElk(): Plugin {
  return {
    name: "flow-drop-mermaid-elk",
    enforce: "pre",
    resolveId(source, importer) {
      if (!importer || !/[\\/]mermaid[\\/]/.test(importer)) return null;
      return /(^|\/)elk-[A-Z0-9]+\.mjs$/.test(source) ? ELK_STUB : null;
    },
    load(id) {
      if (id !== ELK_STUB) return null;
      return (
        "export const render = async () => {\n" +
        "  throw new Error('The ELK diagram layout is not included in this build.');\n" +
        "};\n"
      );
    },
  };
}

// The React app talks to the FastAPI backend over a WebSocket. In dev, point the
// client at ws://localhost:8000 via VITE_WS_URL (see .env.example); we also proxy
// /api and /health so a same-origin default works without any env at all.
export default defineConfig({
  plugins: [dropMermaidElk(), flowLicense(), react(), tailwindcss()],
  build: {
    manifest: true,
    // Large features are lazy. The post-build gate keeps the entry chunk below
    // 500 KiB and every lazy chunk below 700 KiB (PLAN.md bundle budget).
    chunkSizeWarningLimit: 700,
    rollupOptions: {
      output: {
        // The icon set is shared by onboarding, settings, and the workbench.
        // Keeping it in a stable cacheable chunk prevents a small UI change from
        // invalidating the entire application bundle.
        manualChunks(id) {
          if (id.includes("node_modules/lucide-react")) return "icons";
          return undefined;
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      // `/api` covers both halves of the surface: every REST call is
      // `/api/v1/*` and the chat socket is `/api/v2/ws`, which is why this rule
      // carries `ws: true`. `/health` is the only route outside that prefix.
      "/api": { target: "http://127.0.0.1:8000", ws: true },
      "/health": { target: "http://127.0.0.1:8000" },
    },
  },
});
