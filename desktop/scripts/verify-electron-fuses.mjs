/** Verify that a packaged Electron executable contains the required fuse policy. */

import electronFuses from "@electron/fuses";
import { existsSync, lstatSync } from "node:fs";
import path from "node:path";

const { FuseV1Options, FuseVersion, getCurrentFuseWire } = electronFuses;
const executableArgument = process.argv[2];

if (!executableArgument || executableArgument.startsWith("--")) {
  console.error("usage: node scripts/verify-electron-fuses.mjs <electron-executable>");
  process.exit(2);
}

const executable = path.resolve(executableArgument);
if (!existsSync(executable)) {
  throw new Error(`Electron executable is missing: ${executable}`);
}
const metadata = lstatSync(executable);
if (!metadata.isFile() || metadata.isSymbolicLink() || metadata.size === 0) {
  throw new Error(`Electron executable must be a non-empty regular file: ${executable}`);
}

const wire = await getCurrentFuseWire(executable);
if (wire.version !== FuseVersion.V1) {
  throw new Error(`unsupported Electron fuse wire version: ${wire.version}`);
}

// FuseState uses the ASCII byte for 0/1. Keeping the values local avoids
// importing an internal, non-public @electron/fuses module.
const DISABLED = "0".charCodeAt(0);
const ENABLED = "1".charCodeAt(0);
const expected = new Map([
  ["RunAsNode", DISABLED],
  ["EnableCookieEncryption", ENABLED],
  ["EnableNodeOptionsEnvironmentVariable", DISABLED],
  ["EnableNodeCliInspectArguments", DISABLED],
  ["EnableEmbeddedAsarIntegrityValidation", ENABLED],
  ["OnlyLoadAppFromAsar", ENABLED],
  ["GrantFileProtocolExtraPrivileges", DISABLED],
]);

for (const [name, state] of expected) {
  const option = FuseV1Options[name];
  if (!Number.isInteger(option)) throw new Error(`installed @electron/fuses lacks ${name}`);
  if (wire[option] !== state) {
    const actual =
      wire[option] === ENABLED ? "enabled" : wire[option] === DISABLED ? "disabled" : wire[option];
    const wanted = state === ENABLED ? "enabled" : "disabled";
    throw new Error(`Electron fuse ${name} is ${actual}; expected ${wanted}`);
  }
}

console.log(`[electron-fuses] verified ${expected.size} production fuses in ${executable}`);
