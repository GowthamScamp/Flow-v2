/** Write deterministic SHA-256 manifests for distributable release artifacts. */

import { createHash } from "node:crypto";
import {
  createReadStream,
  existsSync,
  lstatSync,
  readFileSync,
  renameSync,
  writeFileSync,
} from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const desktopDir = path.resolve(here, "..");
const releaseDir = path.join(desktopDir, "release");
const target = process.argv[2];
const packageMetadata = JSON.parse(
  readFileSync(path.join(desktopDir, "package.json"), "utf8")
);
const productName = packageMetadata.productName;
const version = packageMetadata.version;

if (!["win32", "linux"].includes(target)) {
  console.error("usage: node scripts/write-checksums.mjs <win32|linux>");
  process.exit(2);
}

if (
  typeof productName !== "string" ||
  productName !== productName.trim() ||
  !/^[A-Za-z0-9][A-Za-z0-9 ._-]{0,79}$/.test(productName) ||
  typeof version !== "string" ||
  !/^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$/.test(version)
) {
  console.error("[checksums] desktop package metadata is not safe release metadata");
  process.exit(1);
}

const artifacts =
  target === "win32"
    ? [`${productName} Setup ${version}.exe`, `${productName}-${version}-portable.exe`]
    : [
        `${productName}-${version}-ubuntu-x64.AppImage`,
        `${productName}-${version}-ubuntu-x64.deb`,
      ];

const missing = artifacts.filter((artifact) => {
  const candidate = path.join(releaseDir, artifact);
  if (!existsSync(candidate)) return true;
  const metadata = lstatSync(candidate);
  return !metadata.isFile() || metadata.isSymbolicLink() || metadata.size === 0;
});
if (missing.length) {
  console.error(`[checksums] expected ${target} artifacts missing: ${missing.join(", ")}`);
  process.exit(1);
}

function sha256(file) {
  return new Promise((resolve, reject) => {
    const hash = createHash("sha256");
    const stream = createReadStream(file);
    stream.on("error", reject);
    stream.on("data", (chunk) => hash.update(chunk));
    stream.on("end", () => resolve(hash.digest("hex")));
  });
}

const lines = [];
for (const artifact of artifacts) {
  lines.push(`${await sha256(path.join(releaseDir, artifact))}  ${artifact}`);
}

const output = path.join(releaseDir, `SHA256SUMS-${target}.txt`);
const temporary = `${output}.tmp`;
writeFileSync(temporary, `${lines.join("\n")}\n`, "utf8");
renameSync(temporary, output);
console.log(`[checksums] ${output}`);
