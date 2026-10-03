/** Package native Linux artifacts with explicit Debian release metadata. */

import electronBuilder from "electron-builder";
import path from "node:path";
import { fileURLToPath } from "node:url";

const { Arch, Platform, build } = electronBuilder;
const here = path.dirname(fileURLToPath(import.meta.url));
const desktopDir = path.resolve(here, "..");
const homepage = process.env.OPEN_FRIDAY_PROJECT_HOMEPAGE?.trim();
const maintainer = process.env.OPEN_FRIDAY_LINUX_MAINTAINER?.trim();

let homepageUrl;
try {
  homepageUrl = new URL(homepage || "");
} catch {
  homepageUrl = null;
}
if (!homepageUrl || homepageUrl.protocol !== "https:") {
  console.error("[linux-package] OPEN_FRIDAY_PROJECT_HOMEPAGE must be a valid HTTPS project URL");
  process.exit(1);
}
if (!maintainer || !/^.+\s<[^<>\s]+@[^<>\s]+>$/.test(maintainer)) {
  console.error(
    '[linux-package] OPEN_FRIDAY_LINUX_MAINTAINER must use "Name <email@example.com>" format',
  );
  process.exit(1);
}

if (process.argv.includes("--validate-only")) {
  console.log(`[linux-package] metadata valid (${homepageUrl.href}, ${maintainer})`);
  process.exit(0);
}

await build({
  projectDir: desktopDir,
  targets: Platform.LINUX.createTarget(["AppImage", "deb"], Arch.x64),
  config: {
    extends: path.join(desktopDir, "electron-builder.yml"),
    extraMetadata: { homepage: homepageUrl.href },
    linux: { maintainer },
  },
});
