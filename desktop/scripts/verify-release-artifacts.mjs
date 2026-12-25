/** Verify exact artifact names and every entry in the generated SHA-256 manifest. */

import { createHash } from "node:crypto";
import { createReadStream, existsSync, lstatSync, readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const desktopDir = path.resolve(here, "..");
const releaseDir = path.join(desktopDir, "release");
const target = process.argv[2];
const packageMetadata = JSON.parse(readFileSync(path.join(desktopDir, "package.json"), "utf8"));
const productName = packageMetadata.productName;
const version = packageMetadata.version;

if (!new Set(["win32", "linux"]).has(target)) {
  console.error("usage: node scripts/verify-release-artifacts.mjs <win32|linux>");
  process.exit(2);
}
if (
  typeof productName !== "string" ||
  productName !== productName.trim() ||
  !/^[A-Za-z0-9][A-Za-z0-9 ._-]{0,79}$/.test(productName) ||
  typeof version !== "string" ||
  !/^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$/.test(version)
) {
  throw new Error("desktop package metadata is not safe release metadata");
}

const artifacts =
  target === "win32"
    ? [`${productName} Setup ${version}.exe`, `${productName}-${version}-portable.exe`]
    : [`${productName}-${version}-ubuntu-x64.AppImage`, `${productName}-${version}-ubuntu-x64.deb`];
const manifestName = `SHA256SUMS-${target}.txt`;
const manifestPath = path.join(releaseDir, manifestName);

// A checksum manifest can be internally valid while an old installer from a
// previous version is still sitting beside it. Production uploads use an
// allow-list, but rejecting stale distributables here makes local verification
// and future workflow edits fail closed too. Builder diagnostics and unpacked
// directories remain allowed.
const expectedTopLevelFiles = new Set([...artifacts, manifestName]);
const distributableName =
  /(?:\.(?:exe|msi|msix|AppImage|deb|rpm|snap|dmg|pkg|zip|7z)|\.tar\.(?:gz|xz))$/i;
const checksumName = /^SHA256SUMS-[^/\\]+\.txt$/;
const unexpectedReleaseFiles = existsSync(releaseDir)
  ? readdirSync(releaseDir).filter(
      (entry) =>
        !expectedTopLevelFiles.has(entry) &&
        (distributableName.test(entry) || checksumName.test(entry)),
    )
  : [];
if (unexpectedReleaseFiles.length) {
  throw new Error(
    `release directory contains unexpected distributables: ${unexpectedReleaseFiles.join(", ")}`,
  );
}

function assertRegularFile(filename) {
  const candidate = path.join(releaseDir, filename);
  if (!existsSync(candidate)) {
    throw new Error(`expected release file is missing: ${filename}`);
  }
  const metadata = lstatSync(candidate);
  if (!metadata.isFile() || metadata.isSymbolicLink()) {
    throw new Error(`release path is not a regular file: ${filename}`);
  }
  if (metadata.size === 0) {
    throw new Error(`release file is empty: ${filename}`);
  }
  return candidate;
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

for (const artifact of artifacts) {
  assertRegularFile(artifact);
}
assertRegularFile(manifestName);

const manifest = readFileSync(manifestPath, "utf8");
if (manifest.includes("\r") || !manifest.endsWith("\n") || manifest.includes("\n\n")) {
  throw new Error(`${manifestName} must use canonical LF-delimited checksum syntax`);
}
const lines = manifest.slice(0, -1).split("\n");
if (lines.length !== artifacts.length) {
  throw new Error(
    `${manifestName} must contain exactly ${artifacts.length} entries; found ${lines.length}`,
  );
}

const entries = new Map();
for (const line of lines) {
  const match = line.match(/^([0-9a-f]{64}) {2}([^/\\\r\n]+)$/);
  if (!match) {
    throw new Error(`malformed checksum line: ${JSON.stringify(line)}`);
  }
  if (entries.has(match[2])) {
    throw new Error(`duplicate checksum entry: ${match[2]}`);
  }
  entries.set(match[2], match[1]);
}

for (const artifact of artifacts) {
  const expected = entries.get(artifact);
  if (!expected) {
    throw new Error(`${manifestName} is missing the exact artifact ${artifact}`);
  }
  const actual = await sha256(path.join(releaseDir, artifact));
  if (actual !== expected) {
    throw new Error(`checksum mismatch: ${artifact}`);
  }
}

const unexpected = [...entries.keys()].filter((artifact) => !artifacts.includes(artifact));
if (unexpected.length) {
  throw new Error(`${manifestName} contains unexpected artifacts: ${unexpected.join(", ")}`);
}
if ([...entries.keys()].some((artifact, index) => artifact !== artifacts[index])) {
  throw new Error(`${manifestName} entries are not in deterministic artifact order`);
}

// The license ships beside the app, word for word: MIT asks for that. Line endings
// may differ: Git checks the file out with LF, Windows tools may write CRLF.
const unpacked = path.join(releaseDir, target === "win32" ? "win-unpacked" : "linux-unpacked");
if (existsSync(unpacked)) {
  const normalise = (text) => text.replace(/\r\n/g, "\n");
  const shipped = path.join(unpacked, "resources", "LICENSE.txt");
  if (!existsSync(shipped)) {
    throw new Error("the packaged app is missing resources/LICENSE.txt");
  }
  const source = readFileSync(path.join(desktopDir, "..", "LICENSE.txt"), "utf8");
  if (normalise(readFileSync(shipped, "utf8")) !== normalise(source)) {
    throw new Error("resources/LICENSE.txt differs from the repository's LICENSE.txt");
  }
}

console.log(`[release-artifacts] verified ${artifacts.length} ${target} artifacts and checksums`);
