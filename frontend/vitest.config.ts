import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    restoreMocks: true,
    clearMocks: true,
    // Bound jsdom/coverage memory on developer laptops and CI runners.
    maxWorkers: 2,
    coverage: {
      provider: "v8",
      reportsDirectory: "../qa-artifacts/coverage/frontend",
      reporter: ["text", "html", "json-summary", "lcov"],
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/**/*.test.{ts,tsx}", "src/test/**", "src/api/generated.ts"],
    },
  },
});
