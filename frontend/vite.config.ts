import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// The React app talks to the FastAPI backend over a WebSocket. In dev, point the
// client at ws://localhost:8000 via VITE_WS_URL (see .env.example); we also proxy
// /api and /health so a same-origin default works without any env at all.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    manifest: true,
    // Large syntax grammars are intentionally lazy. The post-build gate keeps
    // the entry and ordinary chunks below 500 KiB; only C++ may reach 700 KiB.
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
