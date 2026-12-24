/** The license reaches every place it must (ADR-055). */
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import test from "node:test";

const config = readFileSync(new URL("../electron-builder.yml", import.meta.url), "utf8");
const main = readFileSync(new URL("../electron/main.cjs", import.meta.url), "utf8");
const preload = readFileSync(new URL("../electron/preload.cjs", import.meta.url), "utf8");
const pkg = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));

test("the repository has the agreement the installer points at", () => {
  assert.ok(existsSync(new URL("../../LICENSE.txt", import.meta.url)));
});

test("the agreement names the version it comes with", () => {
  const text = readFileSync(new URL("../../LICENSE.txt", import.meta.url), "utf8");
  assert.equal(text.match(/^Version (\S+)$/m)?.[1], pkg.version);
});

test("setup shows the agreement before installing", () => {
  const nsis = config.slice(config.indexOf("\nnsis:"), config.indexOf("\nportable:"));
  assert.match(nsis, /\n {2}license: \.\.\/LICENSE\.txt\n/);
});

test("the agreement ships beside the app", () => {
  assert.match(config, /- from: \.\.\/LICENSE\.txt\n {4}to: LICENSE\.txt\n/);
  assert.match(
    config,
    /- from: \.\.\/THIRD_PARTY_NOTICES\.txt\n {4}to: THIRD_PARTY_NOTICES\.txt\n/,
  );
});

test("the copyright names its holder", () => {
  assert.match(config, /^copyright: Copyright © 2026 Gowtham S$/m);
});

test("package metadata points at the agreement", () => {
  assert.equal(pkg.license, "SEE LICENSE IN LICENSE.txt");
});

test("the About page can open only the two legal files", () => {
  assert.match(
    main,
    /const LEGAL_FILES = \{ license: "LICENSE\.txt", notices: "THIRD_PARTY_NOTICES\.txt" \};/,
  );
  assert.match(
    main,
    /ipcMain\.handle\("flow:open-legal"[\s\S]*?trustedRenderer\(event\)[\s\S]*?hasOwnProperty\.call\(LEGAL_FILES, which\)/,
  );
  assert.match(preload, /openLegal: \(which\) => ipcRenderer\.invoke\("flow:open-legal", which\)/);
});

test("a Windows release fails if the third-party notices are out of date", () => {
  for (const script of ["dist:win", "dist:win:signed"]) {
    assert.match(pkg.scripts[script], /npm run build && npm run verify:notices/, script);
  }
});
