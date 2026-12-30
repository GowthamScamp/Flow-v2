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
 *
 * GHSA-c859-jr93-m5j4, minimatch 7.4.0 – 11.0.7 (AUDIT B-211): the output of
 * `minimatch.escape()` can match more or less than the literal input. None of
 * the tools above calls `escape()` (checked 2026-12-13); fixed only in 11.0.8.
 *
 * GHSA-c6wh-w8c3-cv3g, glob <= 14.0.5 (AUDIT B-211): glob 7 comes only through
 * electron-builder's @electron/asar and electron-winstaller's rimraf, with this
 * repository's own patterns; Flow does not build a Squirrel target. Drop this
 * when electron-builder moves off glob 7.
 *
 * node-tar < 8 (AUDIT B-211, the IDs in TAR_BEFORE_8): extracting a crafted
 * archive can escape the target folder or use up memory. tar comes only through
 * electron-builder (app-builder-lib, node-gyp), which unpacks its own pinned
 * tool downloads with it, in `.tar.gz` and `.tar.xz` form, for the Linux
 * targets; the Windows targets use none, and node-gyp never runs
 * (`npmRebuild: false`). All but one are fixed only in tar 8, which no
 * electron-builder accepts yet (26.18.0 wants ^7.5.7). 7.5.24 fixes that one,
 * GHSA-ph3c-p786-j4rp, but brings four new ones (19 advisories at 7.5.21, 22 at
 * 7.5.24, checked 2026-12-14), so 7.5.21 stays. Drop this when electron-builder
 * moves to 8.
 *
 * Seven more came out on 2026-12-29 (AUDIT B-340, the IDs in TAR_DECEMBER), all
 * moderate and fixed only in 8.0.0 to 8.1.4; electron-builder 26.18.1 still
 * wants 7. With five of them a crafted archive shows other files to node-tar
 * than to GNU tar or Python; with two a crafted path uses up the CPU, on
 * extracting or on writing an archive. Neither reaches Flow: each archive that
 * electron-builder downloads for Flow's targets has its SHA-256 written in
 * electron-builder, and none of the targets writes a tar with it (checked
 * 2026-12-30).
 */
const TAR_BEFORE_8 = [
  "GHSA-343g-5v7x-x325",
  "GHSA-3wwj-8j6r-q339",
  "GHSA-4pf9-5fpx-xmr6",
  "GHSA-5qxq-cgm8-6j7r",
  "GHSA-7c32-79xj-j3jp",
  "GHSA-9239-v992-p74f",
  "GHSA-9hmx-4f52-v64x",
  "GHSA-ffhw-4r4q-5cwv",
  "GHSA-gvrf-jx37-rjv5",
  "GHSA-hqgx-p3r3-2cfg",
  "GHSA-jmj2-9c5q-vw73",
  "GHSA-mhqm-9wj8-w7r4",
  "GHSA-mpg7-vg3p-wc3m",
  "GHSA-p96f-8xj2-g85p",
  "GHSA-ph3c-p786-j4rp",
  "GHSA-qv2w-fc3h-pm27",
  "GHSA-rgjp-p5j7-w36x",
  "GHSA-wpwg-r92p-fjjh",
  "GHSA-xm6h-2993-3ch9",
];
const TAR_DECEMBER = [
  "GHSA-5mp5-f8vr-fwgg",
  "GHSA-5vw7-xqq4-x9hg",
  "GHSA-8282-h5g3-523j",
  "GHSA-844h-fxvq-x544",
  "GHSA-fv35-hr65-fh5c",
  "GHSA-p4w4-63wp-74wq",
  "GHSA-qm2x-gh7j-rqqf",
];
const ACCEPTED = new Set([
  "GHSA-g3hv-75wg-m249",
  "GHSA-c859-jr93-m5j4",
  "GHSA-c6wh-w8c3-cv3g",
  ...TAR_BEFORE_8,
  ...TAR_DECEMBER,
]);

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
