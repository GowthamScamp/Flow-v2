/** Build the renderer before a source checkout opens its first window. */
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";

function buildFrontend(directory) {
  const npmCli = process.env.npm_execpath;
  if (!npmCli || !existsSync(npmCli)) {
    throw new Error(
      "Run npm start from desktop, or build first with npm --prefix frontend run build.",
    );
  }
  console.log("[dev] renderer missing; building frontend…");
  // Invoke npm's JS entrypoint directly, without shell interpolation of paths.
  const result = spawnSync(process.execPath, [npmCli, "--prefix", directory, "run", "build"], {
    stdio: "inherit",
  });
  if (result.error) throw result.error;
  if (result.status !== 0) {
    throw new Error(
      `Frontend build failed (${result.status ?? result.signal}). Fix the build before starting.`,
    );
  }
}

export function ensureFrontend(directory, build = buildFrontend) {
  const entrypoint = path.join(directory, "dist", "index.html");
  if (existsSync(entrypoint)) return;
  build(directory);
  if (!existsSync(entrypoint)) {
    throw new Error(
      `Frontend build did not produce ${entrypoint}. Run npm --prefix frontend run build.`,
    );
  }
}
