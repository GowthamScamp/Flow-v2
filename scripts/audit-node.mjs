/**
 * Audit the npm locks the way scripts/audit-python.py audits the Python ones:
 * an advisory of moderate severity or above fails, unless it is reviewed here
 * by ID, and a reviewed one fails too once it reaches a production dependency.
 */
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import path from "node:path";

const root = fileURLToPath(new URL("../", import.meta.url));
const PACKAGES = ["frontend", "desktop", "e2e"];
const SEVERITIES = new Set(["moderate", "high", "critical"]);

/**
 * Reviewed exceptions (AUDIT B-145), development tooling only.
 *
 * GHSA-g3hv-75wg-m249, minimatch < 11.0.1: a crafted glob pattern can use up
 * CPU and memory when `optimizationLevel` is 2 or more. Here minimatch comes
 * only through the lint and API-type tools (ESLint, typescript-eslint,
 * eslint-plugin-jsx-a11y, openapi-typescript) and the desktop build chain
 * (electron-builder, @electron/asar), whose patterns are this repository's
 * own configuration. The level defaults to 1 and none of them sets it
 * (checked 2026-10-31). Only 11.0.1 and later are fixed, and those tools need
 * the 3, 5, 9 and 10 lines; drop this when they move to 11.
 */
const ACCEPTED = new Set(["GHSA-g3hv-75wg-m249"]);

/** The advisories `npm audit` reports for one package, by ID. */
function advisories(directory, extra) {
  // One fixed command line through the shell: npm is a .cmd script on Windows.
  const result = spawnSync(["npm audit --json", ...extra].join(" "), {
    cwd: path.join(root, directory),
    encoding: "utf8",
    maxBuffer: 64 * 1024 * 1024,
    shell: true,
  });
  if (result.error) throw result.error;
  const report = JSON.parse(result.stdout);
  if (report.error) {
    throw new Error(`${directory}: ${report.error.summary ?? "npm audit failed"}`);
  }
  const found = new Map();
  for (const entry of Object.values(report.vulnerabilities ?? {})) {
    for (const via of entry.via) {
      if (typeof via === "object" && SEVERITIES.has(via.severity)) {
        const id = via.url ? via.url.split("/").pop() : String(via.source);
        found.set(id, `${via.severity}: ${via.name} ${via.range}, ${via.title}`);
      }
    }
  }
  return found;
}

let failed = false;
for (const directory of PACKAGES) {
  const all = advisories(directory, []);
  const shipped = advisories(directory, ["--omit=dev"]);
  for (const [id, summary] of all) {
    const reviewed = ACCEPTED.has(id) && !shipped.has(id);
    console.log(`${directory}: ${reviewed ? "reviewed" : "FAIL"} ${id} (${summary})`);
    failed ||= !reviewed;
  }
  if (all.size === 0) console.log(`${directory}: no advisories`);
}
process.exitCode = failed ? 1 : 0;
