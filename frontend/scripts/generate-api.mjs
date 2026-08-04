/**
 * Generate TypeScript REST contracts from FastAPI's in-process OpenAPI schema.
 *
 * No server or fixed port is required. The generated schema and types are
 * checked in so normal frontend builds remain deterministic and offline.
 */
import { spawnSync } from "node:child_process";
import { existsSync, renameSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendDir = path.resolve(here, "..");
const backendDir = path.resolve(frontendDir, "..", "backend");
const windows = process.platform === "win32";
const environmentPython = (name) =>
  path.join(
    backendDir,
    name,
    windows ? "Scripts" : "bin",
    windows ? "python.exe" : "python"
  );
// Release/CI verification has already prepared this isolated environment. Use
// it before a developer venv so contract generation exercises the exact locked
// backend that will be packaged and does not depend on global Python packages.
const pythonCandidates = [
  environmentPython(".release-venv"),
  environmentPython(".venv"),
];
const python =
  pythonCandidates.find((candidate) => existsSync(candidate)) ??
  (windows ? "python" : "python3");
const schemaPath = path.join(frontendDir, "src", "api", "openapi.generated.json");
const outputPath = path.join(frontendDir, "src", "api", "generated.ts");
const temporaryOutput = `${outputPath}.tmp`;

const exported = spawnSync(
  python,
  [
    "-c",
    "import json; from app.main import app; print(json.dumps(app.openapi(), separators=(',', ':')))",
  ],
  { cwd: backendDir, encoding: "utf8", maxBuffer: 32 * 1024 * 1024 }
);

if (exported.status !== 0 || !exported.stdout.trim()) {
  process.stderr.write(exported.stderr || "FastAPI OpenAPI export failed.\n");
  process.exit(exported.status ?? 1);
}

writeFileSync(schemaPath, `${exported.stdout.trim()}\n`, "utf8");

const generator = path.join(
  frontendDir,
  "node_modules",
  ".bin",
  windows ? "openapi-typescript.cmd" : "openapi-typescript"
);
const generated = spawnSync(generator, [schemaPath, "--output", temporaryOutput], {
  cwd: frontendDir,
  encoding: "utf8",
  shell: windows,
});

if (generated.status !== 0) {
  process.stderr.write(generated.stderr || "openapi-typescript failed.\n");
  process.exit(generated.status ?? 1);
}

renameSync(temporaryOutput, outputPath);
process.stdout.write(`[generate:api] ${outputPath}\n`);
