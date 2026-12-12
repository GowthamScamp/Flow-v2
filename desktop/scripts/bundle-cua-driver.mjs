/**
 * Bundle a pinned Cua Driver beside the frozen backend (Windows only).
 *
 * Work's computer use (backend/app/computer/driver.py) runs `bin/cua-driver.exe`
 * next to the server executable; it never looks on PATH. The packaged app
 * carries one reviewed release, downloaded once into a cache and accepted only
 * if its SHA-256 matches the value pinned here and each executable is signed by
 * Cua AI, Inc. Flow never runs Cua's own installer: no PATH change, no
 * scheduled task, no telemetry (the driver is started with it off).
 *
 * To move to a new release, update VERSION and every checksum from the
 * release's SHA256SUMS and the licence files at the release tag, then rebuild.
 */

import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const VERSION = "0.68.1";
export const TAG = `cua-driver-rs-v${VERSION}`;
export const SIGNER = "Cua AI, Inc.";

/** The Windows release asset, with its published SHA-256. */
export const ASSET = {
  archive: `cua-driver-rs-${VERSION}-windows-x86_64-binary.zip`,
  sha256: "e821b1445672be5c66b2bc26842b3e090c728104b3095c47d6e718130afea674",
  /** The driver and its UIAccess worker; not the SDK or the cursor-theme installer. */
  executables: ["cua-driver.exe", "cua-driver-uia.exe"],
};

/** Licence texts at the release tag, bundled as `cua-driver-<name>`. */
export const LICENSES = [
  {
    name: "LICENSE.md",
    source: "LICENSE.md",
    sha256: "c0779290c1d4783169aa3dbfb55feb505e563ef8a004bbf55298ceffcfbda8d9",
  },
  {
    name: "THIRD_PARTY_NOTICES.md",
    source: "libs/cua-driver/rust/THIRD_PARTY_NOTICES.md",
    sha256: "5860ee54b73d3d84f8af8a3c3fc996739755297d91e259314416378548ee8f6d",
  },
];

const MAX_ARCHIVE_BYTES = 64 * 1024 * 1024;
const MAX_LICENSE_BYTES = 256 * 1024;

export function sha256(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

/** Throws unless `bytes` is exactly the reviewed file. */
export function verifyBytes(bytes, expected, limit = MAX_ARCHIVE_BYTES) {
  if (bytes.length > limit) {
    throw new Error(`file is ${bytes.length} bytes, over the reviewed bound`);
  }
  const actual = sha256(bytes);
  if (actual !== expected) {
    throw new Error(`checksum mismatch: expected ${expected}, got ${actual}`);
  }
}

/** Throws unless Windows says `file` carries a valid signature from SIGNER. */
export function checkSigned(file, read = authenticode) {
  const { status, subject } = read(file);
  if (status !== "Valid") throw new Error(`${path.basename(file)} signature is ${status}`);
  if (!subject.includes(`O="${SIGNER}"`) && !subject.includes(`O=${SIGNER},`)) {
    throw new Error(`${path.basename(file)} is signed by ${subject}, not ${SIGNER}`);
  }
}

function authenticode(file) {
  const script =
    "$s = Get-AuthenticodeSignature -LiteralPath $env:FLOW_SIGNED_FILE; " +
    "Write-Output $s.Status; Write-Output $s.SignerCertificate.Subject";
  const result = spawnSync(
    "powershell.exe",
    ["-NoProfile", "-NonInteractive", "-Command", script],
    { encoding: "utf8", env: { ...process.env, FLOW_SIGNED_FILE: file }, timeout: 60_000 },
  );
  if (result.status !== 0) throw new Error(`could not read the signature of ${file}`);
  const [status = "", subject = ""] = result.stdout.trim().split(/\r?\n/);
  return { status: status.trim(), subject: subject.trim() };
}

async function download(url) {
  const response = await fetch(url, { redirect: "follow" });
  if (!response.ok) throw new Error(`${url} answered ${response.status}`);
  return Buffer.from(await response.arrayBuffer());
}

async function cached(cache, name, url, expected, limit) {
  const file = path.join(cache, name);
  let bytes = existsSync(file) ? readFileSync(file) : null;
  if (bytes === null || sha256(bytes) !== expected) {
    console.log(`[bundle-cua-driver] downloading ${url}`);
    bytes = await download(url);
  }
  verifyBytes(bytes, expected, limit);
  writeFileSync(file, bytes);
  return file;
}

async function main() {
  if (process.platform !== "win32") {
    console.log("[bundle-cua-driver] computer use is Windows only; nothing to bundle here.");
    return;
  }
  const here = path.dirname(fileURLToPath(import.meta.url));
  const cache = path.resolve(here, "..", ".cache", "cua-driver");
  const target = path.resolve(here, "..", "..", "backend", "dist-server", "flow-server", "bin");
  if (!existsSync(path.dirname(target))) {
    console.error("[bundle-cua-driver] build the backend first (backend/dist-server is missing).");
    process.exit(1);
  }

  mkdirSync(cache, { recursive: true });
  const release = `https://github.com/trycua/cua/releases/download/${TAG}`;
  const archive = await cached(
    cache,
    ASSET.archive,
    `${release}/${ASSET.archive}`,
    ASSET.sha256,
    MAX_ARCHIVE_BYTES,
  );
  const licenses = [];
  for (const license of LICENSES) {
    const url = `https://raw.githubusercontent.com/trycua/cua/${TAG}/${license.source}`;
    const file = await cached(
      cache,
      `${VERSION}-${license.name}`,
      url,
      license.sha256,
      MAX_LICENSE_BYTES,
    );
    licenses.push({ file, name: license.name });
  }

  const unpacked = path.join(cache, `unpacked-${VERSION}`);
  rmSync(unpacked, { recursive: true, force: true });
  mkdirSync(unpacked, { recursive: true });
  const tar = path.join(process.env.SystemRoot ?? "C:\\Windows", "System32", "tar.exe");
  const extracted = spawnSync(tar, ["-xf", archive, "-C", unpacked], { stdio: "inherit" });
  if (extracted.status !== 0) throw new Error("could not unpack the Cua Driver archive");

  mkdirSync(target, { recursive: true });
  for (const name of ASSET.executables) {
    const source = path.join(unpacked, name);
    checkSigned(source);
    copyFileSync(source, path.join(target, name));
  }
  for (const { file, name } of licenses) {
    copyFileSync(file, path.join(target, `cua-driver-${name}`));
  }
  rmSync(unpacked, { recursive: true, force: true });

  const driver = path.join(target, ASSET.executables[0]);
  const version = spawnSync(driver, ["--version"], {
    encoding: "utf8",
    timeout: 30_000,
    env: { ...process.env, CUA_TELEMETRY_ENABLED: "0", CUA_DRIVER_RS_TELEMETRY_ENABLED: "0" },
  });
  if (version.status !== 0 || !version.stdout.startsWith(`cua-driver ${VERSION}`)) {
    throw new Error(`bundled Cua Driver did not run: ${version.stderr || version.stdout}`);
  }
  console.log(`[bundle-cua-driver] ok -> ${driver} (${VERSION})`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((error) => {
    console.error(`[bundle-cua-driver] ${error instanceof Error ? error.message : String(error)}`);
    process.exit(1);
  });
}
