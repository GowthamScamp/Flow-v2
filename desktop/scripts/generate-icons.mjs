import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const backendDir = path.resolve(here, "..", "..", "backend");
const isWindows = process.platform === "win32";
const releasePython = path.join(
  backendDir,
  ".release-venv",
  isWindows ? "Scripts" : "bin",
  isWindows ? "python.exe" : "python",
);
const script = path.join(here, "generate-icons.py");

if (!existsSync(releasePython)) {
  console.error(`[icons] verified release environment missing: ${releasePython}`);
  process.exit(1);
}

const result = spawnSync(releasePython, [script], {
  cwd: path.resolve(here, ".."),
  stdio: "inherit",
});
if (result.status !== 0) {
  console.error(
    "[icons] generation failed; ensure Pillow is installed in the backend environment.",
  );
  process.exit(result.status ?? 1);
}
