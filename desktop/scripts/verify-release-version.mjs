/** Verify that every release-facing version agrees with desktop/package.json. */

import { appendFileSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const desktopDir = path.resolve(here, "..");
const projectDir = path.resolve(desktopDir, "..");

function readJson(relativePath) {
  const absolutePath = path.join(projectDir, relativePath);
  try {
    return JSON.parse(readFileSync(absolutePath, "utf8"));
  } catch (error) {
    throw new Error(`could not read ${relativePath}: ${error.message}`, { cause: error });
  }
}

function readText(relativePath) {
  const absolutePath = path.join(projectDir, relativePath);
  try {
    return readFileSync(absolutePath, "utf8");
  } catch (error) {
    throw new Error(`could not read ${relativePath}: ${error.message}`, { cause: error });
  }
}

function requiredMatch(relativePath, pattern, label) {
  const match = readText(relativePath).match(pattern);
  if (!match) {
    throw new Error(`could not find ${label} in ${relativePath}`);
  }
  return match[1];
}

function requiredYamlScalar(relativePath, key, label) {
  const escapedKey = key.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const raw = requiredMatch(
    relativePath,
    new RegExp(`^${escapedKey}:\\s*([^#\\r\\n]+?)\\s*$`, "m"),
    label,
  ).trim();
  if (
    raw.length >= 2 &&
    ((raw.startsWith('"') && raw.endsWith('"')) || (raw.startsWith("'") && raw.endsWith("'")))
  ) {
    return raw.slice(1, -1);
  }
  return raw;
}

function assertVersion(label, actual, expected) {
  if (actual !== expected) {
    throw new Error(`${label} is ${JSON.stringify(actual)}; expected ${JSON.stringify(expected)}`);
  }
}

const desktopPackage = readJson("desktop/package.json");
const version = desktopPackage.version;
const productName = desktopPackage.productName;
if (typeof version !== "string" || !/^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$/.test(version)) {
  throw new Error("desktop/package.json must contain a valid release version");
}
if (
  typeof productName !== "string" ||
  productName !== productName.trim() ||
  !/^[A-Za-z0-9][A-Za-z0-9 ._-]{0,79}$/.test(productName)
) {
  throw new Error("desktop/package.json must contain a safe productName");
}

const desktopLock = readJson("desktop/package-lock.json");
const frontendPackage = readJson("frontend/package.json");
const frontendLock = readJson("frontend/package-lock.json");
const openApi = readJson("frontend/src/api/openapi.generated.json");
const builderProductName = requiredYamlScalar(
  "desktop/electron-builder.yml",
  "productName",
  "electron-builder product name",
);
const builderElectronVersion = requiredYamlScalar(
  "desktop/electron-builder.yml",
  "electronVersion",
  "electron-builder runtime version",
);

assertVersion("electron-builder productName", builderProductName, productName);
assertVersion("generated OpenAPI title", openApi.info?.title, productName);
assertVersion(
  "electron-builder Electron version",
  builderElectronVersion,
  desktopLock.packages?.["node_modules/electron"]?.version,
);
assertVersion("desktop package-lock name", desktopLock.name, desktopPackage.name);
assertVersion(
  "desktop package-lock root name",
  desktopLock.packages?.[""]?.name,
  desktopPackage.name,
);
assertVersion("frontend package-lock name", frontendLock.name, frontendPackage.name);
assertVersion(
  "frontend package-lock root name",
  frontendLock.packages?.[""]?.name,
  frontendPackage.name,
);

const releaseVersions = [
  ["desktop/package-lock.json version", desktopLock.version],
  ["desktop package-lock root version", desktopLock.packages?.[""]?.version],
  ["frontend/package.json version", frontendPackage.version],
  ["frontend/package-lock.json version", frontendLock.version],
  ["frontend package-lock root version", frontendLock.packages?.[""]?.version],
  [
    "backend/pyproject.toml project version",
    requiredMatch("backend/pyproject.toml", /^version\s*=\s*["']([^"']+)["']/m, "project version"),
  ],
  [
    "backend FastAPI version",
    requiredMatch("backend/app/main.py", /^\s*version\s*=\s*["']([^"']+)["']/m, "FastAPI version"),
  ],
  [
    "backend diagnostics application version",
    requiredMatch(
      "backend/app/diagnostics.py",
      /^\s*"application"\s*:\s*["']([^"']+)["']/m,
      "diagnostics application version",
    ),
  ],
  [
    "packaged smoke-test fallback version",
    requiredMatch(
      "desktop/scripts/boot-check.mjs",
      /npm_package_version\s*\?\?\s*["']([^"']+)["']/,
      "packaged smoke-test fallback version",
    ),
  ],
  ["generated OpenAPI version", openApi.info?.version],
];

for (const [label, actual] of releaseVersions) {
  assertVersion(label, actual, version);
}

const refType = process.env.GITHUB_REF_TYPE?.trim();
const refName = process.env.GITHUB_REF_NAME?.trim();
const fullRef = process.env.GITHUB_REF?.trim();
const tagName =
  refType === "tag"
    ? refName
    : fullRef?.startsWith("refs/tags/")
      ? fullRef.slice("refs/tags/".length)
      : undefined;
if (refType === "tag" && !tagName) {
  throw new Error("GitHub identified a tag build but did not provide the tag name");
}
if (tagName && tagName !== `v${version}`) {
  throw new Error(`release tag ${JSON.stringify(tagName)} must exactly equal v${version}`);
}

const outputs = {
  version,
  product_name: productName,
  windows_setup: `desktop/release/${productName} Setup ${version}.exe`,
  windows_portable: `desktop/release/${productName}-${version}-portable.exe`,
  windows_unpacked_app: `desktop/release/win-unpacked/${productName}.exe`,
  windows_unpacked_backend: "desktop/release/win-unpacked/resources/backend/flow-server.exe",
  windows_checksums: "desktop/release/SHA256SUMS-win32.txt",
  linux_appimage: `desktop/release/${productName}-${version}-ubuntu-x64.AppImage`,
  linux_deb: `desktop/release/${productName}-${version}-ubuntu-x64.deb`,
  linux_unpacked_app: "desktop/release/linux-unpacked/flow",
  linux_checksums: "desktop/release/SHA256SUMS-linux.txt",
};

if (process.argv.includes("--github-output")) {
  const outputPath = process.env.GITHUB_OUTPUT;
  if (!outputPath) {
    throw new Error("--github-output requires the GITHUB_OUTPUT environment variable");
  }
  appendFileSync(
    outputPath,
    Object.entries(outputs)
      .map(([key, value]) => `${key}=${value}`)
      .join("\n") + "\n",
    "utf8",
  );
}

console.log(
  `[release-version] ${productName} ${version}${tagName ? ` (${tagName})` : ""}; all metadata agrees`,
);
