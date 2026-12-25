/** Flow is MIT licensed, and says so everywhere it must. */
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import test from "node:test";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8").replace(/\r\n/g, "\n");

const config = read("../electron-builder.yml");
const main = read("../electron/main.cjs");
const preload = read("../electron/preload.cjs");
const pkg = JSON.parse(read("../package.json"));

/** The standard text, word for word: only the year and the holder are Flow's. */
const MIT = `MIT License

Copyright (c) 2026 Gowtham S

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
`;

test("LICENSE.txt is the standard MIT text, with nothing added", () => {
  assert.equal(read("../../LICENSE.txt"), MIT);
});

test("every package says MIT", () => {
  assert.equal(pkg.license, "MIT");
  for (const folder of ["desktop", "frontend", "e2e"]) {
    assert.equal(JSON.parse(read(`../../${folder}/package.json`)).license, "MIT", folder);
    const lock = JSON.parse(read(`../../${folder}/package-lock.json`));
    assert.equal(lock.packages[""].license, "MIT", `${folder} lock`);
  }
  assert.match(read("../../backend/pyproject.toml"), /^license = "MIT"$/m);
});

test("setup asks nobody to accept a license", () => {
  const nsis = config.slice(config.indexOf("\nnsis:"), config.indexOf("\nportable:"));
  assert.doesNotMatch(nsis, /^\s*license:/m);
  // electron-builder adds the page by itself for a file with one of these names.
  const found = readdirSync(new URL("../build", import.meta.url)).filter((name) =>
    /^(license|eula)/i.test(name),
  );
  assert.deepEqual(found, []);
});

test("the license and the third-party notices ship beside the app", () => {
  assert.ok(existsSync(new URL("../../THIRD_PARTY_NOTICES.txt", import.meta.url)));
  assert.match(config, /- from: \.\.\/LICENSE\.txt\n {4}to: LICENSE\.txt\n/);
  assert.match(
    config,
    /- from: \.\.\/THIRD_PARTY_NOTICES\.txt\n {4}to: THIRD_PARTY_NOTICES\.txt\n/,
  );
});

test("the copyright names its holder", () => {
  assert.match(config, /^copyright: Copyright © 2026 Gowtham S$/m);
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
