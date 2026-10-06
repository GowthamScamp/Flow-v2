import { readFileSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const frontendDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const distDir = path.join(frontendDir, "dist");
const manifest = JSON.parse(readFileSync(path.join(distDir, ".vite", "manifest.json"), "utf8"));
const assets = Object.entries(manifest).filter(
  ([, asset]) => typeof asset === "object" && asset && asset.file?.endsWith(".js"),
);
const entries = assets.filter(([, asset]) => asset.isEntry);

if (entries.length !== 1) {
  throw new Error(`Expected one JavaScript entry chunk, found ${entries.length}.`);
}

// PLAN.md bundle budget: the entry (everything the first paint needs) stays
// under 500 KiB; every lazily loaded chunk (syntax grammars, the diagram
// renderer, the graph view) stays under 700 KiB.
const limits = { entry: 500 * 1024, lazy: 700 * 1024 };
const sizes = assets.map(([manifestKey, asset]) => {
  const isEntry = Boolean(asset.isEntry);
  return {
    file: asset.file,
    isEntry,
    manifestKey,
    limit: isEntry ? limits.entry : limits.lazy,
    bytes: statSync(path.join(distDir, asset.file)).size,
  };
});
const oversized = sizes.filter((asset) => asset.bytes > asset.limit);

for (const asset of sizes.filter((item) => item.isEntry || item.bytes > 400 * 1024)) {
  console.log(`[bundle-size] ${asset.file}: ${(asset.bytes / 1024).toFixed(1)} KiB`);
}
if (oversized.length) {
  const detail = oversized
    .map((asset) => `${asset.file} (${(asset.bytes / 1024).toFixed(1)} KiB)`)
    .join(", ");
  throw new Error(`JavaScript bundle limit exceeded: ${detail}`);
}
