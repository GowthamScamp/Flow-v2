import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import type { Plugin } from "vite";

const ID = "virtual:flow-license";
const RESOLVED = `\0${ID}`;
const LICENSE = fileURLToPath(new URL("../LICENSE.txt", import.meta.url));

/**
 * `import text from "virtual:flow-license"` gives the repository's LICENSE.txt
 * as a string (Settings -> About, ADR-055).
 *
 * The file sits one folder above this project. Allowing that folder in
 * `server.fs.allow` would let the dev server hand out everything in it --
 * including local key files -- so the one file is read here instead.
 */
export function flowLicense(): Plugin {
  return {
    name: "flow-license",
    resolveId(source) {
      return source === ID ? RESOLVED : null;
    },
    load(id) {
      if (id !== RESOLVED) return null;
      this.addWatchFile(LICENSE);
      return `export default ${JSON.stringify(readFileSync(LICENSE, "utf8"))};`;
    },
  };
}
