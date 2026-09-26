import { readFileSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const frontendDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const distDir = path.join(frontendDir, "dist");
const manifest = JSON.parse(
  readFileSync(path.join(distDir, ".vite", "manifest.json"), "utf8")
);
const assets = Object.entries(manifest).filter(
  ([, asset]) => typeof asset === "object" && asset && asset.file?.endsWith(".js")
);
const entries = assets.filter(([, asset]) => asset.isEntry);

if (entries.length !== 1) {
  throw new Error(`Expected one JavaScript entry chunk, found ${entries.length}.`);
}

const limits = { standard: 500 * 1024, cppGrammar: 700 * 1024 };
const sizes = assets.map(([manifestKey, asset]) => {
  const isEntry = Boolean(asset.isEntry);
  // Shiki exposes a small dynamic-entry wrapper plus a large generated C++
  // grammar chunk. Both carry the Rollup name `cpp`; no other lazy surface gets
  // the exceptional 700 KiB allowance.
  const isCppGrammar =
    !isEntry &&
    asset.name === "cpp" &&
    (manifestKey.startsWith("_cpp-") || asset.src === "node_modules/shiki/dist/langs/cpp.mjs");
  return {
    file: asset.file,
    isEntry,
    isCppGrammar,
    manifestKey,
    limit: isCppGrammar ? limits.cppGrammar : limits.standard,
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
