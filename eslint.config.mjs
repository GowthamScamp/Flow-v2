import { createRequire } from "node:module";

// One pinned toolchain checks all three JavaScript workspaces.
const require = createRequire(new URL("./frontend/package.json", import.meta.url));
const js = require("@eslint/js");
const ts = require("typescript-eslint");
const hooks = require("eslint-plugin-react-hooks");
const accessibility = require("eslint-plugin-jsx-a11y");
const { fixupPluginRules } = require("@eslint/compat");
const globals = require("globals");

export default [
  {
    ignores: [
      "**/node_modules/**",
      "**/dist/**",
      "frontend/dist-dev/**",
      "**/release/**",
      "**/.venv/**",
      "**/.release-venv/**",
      ".git/**",
      ".test-runtime/**",
      "qa-artifacts/**",
      "**/.runs/**",
      "**/test-results/**",
      "**/playwright-report/**",
      "frontend/src/api/generated.ts",
    ],
  },
  {
    files: [
      "frontend/**/*.{js,mjs,ts,tsx}",
      "desktop/**/*.{js,mjs,cjs}",
      "e2e/**/*.{js,mjs,ts}",
      "eslint.config.mjs",
      "scripts/**/*.mjs",
    ],
    languageOptions: { globals: { ...globals.browser, ...globals.node } },
    rules: js.configs.recommended.rules,
  },
  ...ts.configs.recommended.map((config) => ({
    ...config,
    files: ["frontend/**/*.{ts,tsx}", "e2e/**/*.ts"],
  })),
  {
    files: ["frontend/**/*.{ts,tsx}"],
    plugins: { "react-hooks": hooks, "jsx-a11y": fixupPluginRules(accessibility) },
    rules: {
      "react-hooks/rules-of-hooks": "error",
      "react-hooks/exhaustive-deps": "error",
      ...accessibility.flatConfigs.recommended.rules,
    },
  },
  { files: ["desktop/**/*.cjs"], languageOptions: { sourceType: "commonjs" } },
];
