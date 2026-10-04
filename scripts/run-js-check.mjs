/** Run the shared toolchain from the repository root on every platform. */
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import path from "node:path";

const root = fileURLToPath(new URL("../", import.meta.url));
const formatArguments = [
  "--ignore-path",
  ".prettierignore",
  "--config",
  ".prettierrc.json",
  ".pre-commit-config.yaml",
  ".github/workflows",
  "frontend",
  "desktop",
  "e2e",
  "eslint.config.mjs",
  ".prettierrc.json",
  "scripts/*.mjs",
];
const tasks = {
  lint: [
    "frontend/node_modules/eslint/bin/eslint.js",
    "--config",
    "eslint.config.mjs",
    "frontend",
    "desktop",
    "e2e",
    "eslint.config.mjs",
    "scripts/*.mjs",
    "--max-warnings",
    "0",
  ],
  "format:check": [
    "frontend/node_modules/prettier/bin/prettier.cjs",
    "--check",
    ...formatArguments,
  ],
  format: ["frontend/node_modules/prettier/bin/prettier.cjs", "--write", ...formatArguments],
};
const task = tasks[process.argv[2]];
if (!task) throw new Error("Expected lint, format:check or format");
const [entrypoint, ...arguments_] = task;
const result = spawnSync(
  process.execPath,
  [path.join(root, entrypoint), ...arguments_, ...process.argv.slice(3)],
  {
    cwd: root,
    stdio: "inherit",
  },
);
if (result.error) throw result.error;
process.exitCode = result.status ?? 1;
