/**
 * Bundle a pinned ripgrep beside the frozen backend.
 *
 * The code tools search with ripgrep when it is available
 * (backend/app/tools/code/workspace_files.py looks for `bin/rg[.exe]` next to
 * the server executable) and fall back to a slower Python walk otherwise. A
 * user's machine rarely has ripgrep on PATH, so the packaged app carries its
 * own: one reviewed release, downloaded once into a cache and accepted only if
 * its SHA-256 matches the value pinned here.
 *
 * To move to a new release, update VERSION and both checksums from the
 * `.sha256` files published beside the release assets, then rebuild.
 */

import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const VERSION = "15.2.0";

/** Release assets by platform, with their published SHA-256. */
export const ASSETS = {
  win32: {
    archive: `ripgrep-${VERSION}-x86_64-pc-windows-msvc.zip`,
    sha256: "71b2fef860abe467217a538ff31de02f5258807c0129f771846f87bd029aafc5",
    executable: "rg.exe",
  },
  linux: {
    archive: `ripgrep-${VERSION}-x86_64-unknown-linux-musl.tar.gz`,
    sha256: "33e15bcf1624b25cdd2a55813a47a2f95dbe126268203e76aa6a585d1e7b149c",
    executable: "rg",
  },
};

const LICENSE_FILES = ["LICENSE-MIT", "UNLICENSE", "COPYING"];
const MAX_ARCHIVE_BYTES = 16 * 1024 * 1024;

export function sha256(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

/** Throws unless `bytes` is exactly the reviewed archive. */
export function verifyArchive(bytes, expected) {
  if (bytes.length > MAX_ARCHIVE_BYTES) {
    throw new Error(`archive is ${bytes.length} bytes, over the reviewed bound`);
  }
  const actual = sha256(bytes);
  if (actual !== expected) {
    throw new Error(`checksum mismatch: expected ${expected}, got ${actual}`);
  }
}

async function download(url) {
  const response = await fetch(url, { redirect: "follow" });
  if (!response.ok) throw new Error(`${url} answered ${response.status}`);
  return Buffer.from(await response.arrayBuffer());
}

function tar() {
  // Windows' own bsdtar reads zip archives; a Git-for-Windows tar on PATH does not.
  return process.platform === "win32"
    ? path.join(process.env.SystemRoot ?? "C:\\Windows", "System32", "tar.exe")
    : "tar";
}

async function main() {
  const asset = ASSETS[process.platform];
  if (!asset) {
    console.error(`[bundle-ripgrep] no pinned ripgrep for ${process.platform}`);
    process.exit(1);
  }
  const here = path.dirname(fileURLToPath(import.meta.url));
  const cache = path.resolve(here, "..", ".cache", "ripgrep");
  const target = path.resolve(
    here,
    "..",
    "..",
    "backend",
    "dist-server",
    "open-friday-server",
    "bin",
  );
  if (!existsSync(path.dirname(target))) {
    console.error("[bundle-ripgrep] build the backend first (backend/dist-server is missing).");
    process.exit(1);
  }

  mkdirSync(cache, { recursive: true });
  const archivePath = path.join(cache, asset.archive);
  let bytes = existsSync(archivePath) ? readFileSync(archivePath) : null;
  if (bytes === null || sha256(bytes) !== asset.sha256) {
    const url = `https://github.com/BurntSushi/ripgrep/releases/download/${VERSION}/${asset.archive}`;
    console.log(`[bundle-ripgrep] downloading ${url}`);
    bytes = await download(url);
  }
  verifyArchive(bytes, asset.sha256);
  writeFileSync(archivePath, bytes);

  const unpacked = path.join(cache, `unpacked-${VERSION}`);
  rmSync(unpacked, { recursive: true, force: true });
  mkdirSync(unpacked, { recursive: true });
  const extracted = spawnSync(tar(), ["-xf", archivePath, "-C", unpacked], { stdio: "inherit" });
  if (extracted.status !== 0) throw new Error("could not unpack the ripgrep archive");
  const source = path.join(unpacked, asset.archive.replace(/\.(zip|tar\.gz)$/, ""));

  mkdirSync(target, { recursive: true });
  copyFileSync(path.join(source, asset.executable), path.join(target, asset.executable));
  for (const name of LICENSE_FILES) {
    copyFileSync(path.join(source, name), path.join(target, `ripgrep-${name}`));
  }
  rmSync(unpacked, { recursive: true, force: true });

  const version = spawnSync(path.join(target, asset.executable), ["--version"], {
    encoding: "utf8",
  });
  if (version.status !== 0 || !version.stdout.startsWith(`ripgrep ${VERSION}`)) {
    throw new Error(`bundled ripgrep did not run: ${version.stderr || version.stdout}`);
  }
  console.log(`[bundle-ripgrep] ok -> ${path.join(target, asset.executable)} (${VERSION})`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((error) => {
    console.error(`[bundle-ripgrep] ${error instanceof Error ? error.message : String(error)}`);
    process.exit(1);
  });
}
