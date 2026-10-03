/** Remove prior generated package output before producing a release. */

import { existsSync, lstatSync, mkdirSync, readdirSync, rmSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const desktopDir = path.resolve(here, "..");
const releaseDir = path.resolve(desktopDir, "release");
const unknownArguments = process.argv.slice(2).filter((argument) => argument !== "--dry-run");
if (unknownArguments.length) {
  throw new Error(`unknown release-clean argument: ${unknownArguments.join(", ")}`);
}
const dryRun = process.argv.includes("--dry-run");

if (releaseDir === desktopDir || path.dirname(releaseDir) !== desktopDir) {
  throw new Error(`refusing to clean unexpected release path: ${releaseDir}`);
}
if (existsSync(releaseDir) && lstatSync(releaseDir).isSymbolicLink()) {
  throw new Error(`refusing to clean a symbolic-link release directory: ${releaseDir}`);
}

const entries = existsSync(releaseDir) ? readdirSync(releaseDir) : [];
for (const entry of entries) {
  const target = path.resolve(releaseDir, entry);
  if (path.dirname(target) !== releaseDir) {
    throw new Error(`refusing to clean unexpected path: ${target}`);
  }
  if (!dryRun) {
    rmSync(target, { force: true, maxRetries: 3, recursive: true, retryDelay: 100 });
  }
}
if (!dryRun) {
  mkdirSync(releaseDir, { recursive: true });
}

console.log(
  `[release-clean] ${dryRun ? "would remove" : "removed"} ${entries.length} generated entr${
    entries.length === 1 ? "y" : "ies"
  } from ${releaseDir}`,
);
