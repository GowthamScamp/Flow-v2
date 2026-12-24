/** What the packager will write is what the release checks look for. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const { Arch, getArtifactArchName } = require("builder-util/out/arch");
const { AppInfo } = require("app-builder-lib/out/appInfo");
const { LinuxTargetHelper } = require("app-builder-lib/out/targets/LinuxTargetHelper");
const { expandMacro } = require("app-builder-lib/out/util/macroExpander");

const read = (file) => readFileSync(new URL(file, import.meta.url), "utf8");
const { version, productName } = JSON.parse(read("../package.json"));
const config = read("../electron-builder.yml");
/** A beta and the release after it, whatever package.json says today. */
const VERSIONS = [version, "3.0.0-beta.1", "3.0.0"];

test("the Linux packages get the names the checks and the checksums use", () => {
  const section = (name) => config.slice(config.indexOf(`\n${name}:`));
  for (const [name, ext] of [
    ["linux", "deb"],
    ["appImage", "AppImage"],
  ]) {
    const pattern = /\n {2}artifactName: (.+)\n/.exec(section(name))[1];
    const arch = getArtifactArchName(Arch.x64, ext);
    const written = expandMacro(
      pattern,
      arch,
      { version, sanitizedProductName: productName },
      { ext },
    );
    assert.equal(written, `${productName}-${version}-ubuntu-x64.${ext}`);
    // The scripts build the same name from the same two values.
    for (const script of ["./write-checksums.mjs", "./verify-release-artifacts.mjs"]) {
      assert.ok(read(script).includes(`\${productName}-\${version}-ubuntu-x64.${ext}`), script);
    }
    assert.ok(read("./build-ubuntu.sh").includes(`-\${VERSION}-ubuntu-x64.${ext}`));
  }
});

test("the Debian version check expects what the packager writes for a beta", () => {
  assert.match(
    read("./build-ubuntu.sh"),
    /EXPECTED_DEB_VERSION="\$\(tr - '~' <<<"\$\{VERSION\}"\)"/,
  );
  for (const each of VERSIONS) {
    const helper = { packager: { appInfo: { version: each } } };
    const written = LinuxTargetHelper.prototype.getSanitizedVersion.call(helper, "deb");
    assert.equal(written, each.replaceAll("-", "~"));
  }
});

test("the Windows workflow accepts the version the packager writes into the app", () => {
  const workflow = read("../../.github/workflows/build-windows.yml");
  assert.match(workflow, /\$fourNumbers = "\$\(\$expectedVersion -replace '-\.\*\$', ''\)\.0"/);
  assert.match(
    workflow,
    /\$allowedVersions = @\(\$expectedVersion, "\$expectedVersion\.0", \$fourNumbers\)/,
  );
  for (const each of VERSIONS) {
    const written = AppInfo.prototype.getVersionInWeirdWindowsForm.call({ version: each });
    assert.equal(written, `${each.replace(/-.*$/, "")}.0`);
  }
});
